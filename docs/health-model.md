# Monitoring and the explicitly deferred health model

## Delivery gate

Deploy basic monitoring with the initial application. **Do not include the health
model in the initial/full deployment.** Review Milestone A (authenticated
end-to-end requests, traces, database access, failure recovery) before explicitly
opting into the separate health-model deployment. The public entry point is
`infra/health-model/main.bicep`; its `enableHealthModel` defaults to `false`, which
creates no resources and returns empty model IDs. `model.bicep` is its internal
implementation, not a deployment target. Setting the gate back to false during
an incremental deployment does **not** delete an existing model.

No Azure resources were created to validate this implementation. Compilation is
not proof of regional availability, successful ingestion, permissions, or live
query results. No internal control catalog or compliance certification is claimed.

## Basic monitoring

`infra/monitoring/main.bicep` creates a pay-as-you-go Log Analytics workspace and
workspace-based Application Insights. Workspace retention defaults to 30 days
(configurable 30–730); table-specific retention and Application Insights included
retention/billing can differ. There is no Prometheus workspace or unused scrape
pipeline. Resource modules own their diagnostic settings and AKS owns Container
Insights collection. Health-model pod queries require `KubePodInventory`.

Application Insights and the workspace disable local/key authentication. For each
API workload identity, use `infra/monitoring/publisher.bicep` after creating that
identity. It grants **Monitoring Metrics Publisher** on Application Insights only.
For Python explicitly pass `DefaultAzureCredential()` (which supports AKS workload
identity) into `configure_azure_monitor(credential=...)`. A connection string routes
telemetry but does not authenticate it. Do not substitute
`ManagedIdentityCredential` for federated AKS workload identity. APIM's
Application Insights logger also needs its managed identity configured and the
same resource-scoped publisher assignment if that logger is enabled.

Set `OTEL_SERVICE_NAME=inventory-api` and `catalog-api`, respectively. Use 100%
trace sampling for these small workshop experiments; keep `/readyz` instrumented.
Preserve W3C trace context from APIM through both APIs and SQL. Verify
`AppRequests.OperationId` and `AppDependencies.OperationId` agree on a real
adjustment trace. Expected business/client 4xx responses are not service failures.
Never enable request/response body or Authorization header capture; do not log
tokens or database connection credentials. Application Insights IP masking stays
enabled. The model uses aggregate telemetry, not bodies or identities.

Monitoring ingestion/query endpoints remain **public but authenticated over TLS**.
No AMPLS, private-monitoring DNS, private endpoint, or developer-IP query allowlist
is claimed. Permit the documented Azure Monitor/Entra outbound paths from AKS and
APIM. Public ingestion does not expose the private application gateway. A stricter
private-only monitoring requirement needs a separately designed AMPLS/DNS change.
Health-model service access to private-only workspaces must be verified before
making that change. SRE Agent platform logging is separate from this app exporter;
do not weaken this AppInsights resource to accommodate a key-only integration.

### Primitive module contracts

All modules target the current resource group. Wrappers map shared configuration
and dependency outputs into these inputs; modules do not read a shared config.

| Module | Inputs | Outputs |
| --- | --- | --- |
| `monitoring/main.bicep` | Required strings `location`, `workspaceName`, `applicationInsightsName`; `tags` object = `{}`; `retentionInDays` int = `30` | Strings `workspaceResourceId`, `workspaceCustomerId`, `applicationInsightsResourceId`, `applicationInsightsName`, `applicationInsightsAppId`, `applicationInsightsConnectionString` |
| `monitoring/publisher.bicep` | Required strings `applicationInsightsName`, `principalId` (managed identity object/principal ID, **not client ID**) | String `roleAssignmentResourceId` |
| `health-model/main.bicep` | Required strings `location`, `healthModelName`, `workspaceName`, `applicationInsightsName`, `frontDoorName`, `apimName`, `aksName`, `sqlServerName`, `inventoryDatabaseName`, `catalogDatabaseName`; `enableHealthModel` bool = `false`; `kubernetesNamespace` = `inventory`; `inventoryServiceName` = `inventory-api`; `catalogServiceName` = `catalog-api`; `inventoryRoleName` = `inventory-api`; `catalogRoleName` = `catalog-api`; `tags` object = `{}` | Bool `enabled`; strings `healthModelResourceId`, `healthModelPrincipalId` (empty when disabled) |

The connection string is non-secret routing metadata only because local auth is
disabled. Do not apply that assumption to a separate key-authenticated resource.
Deploy monitoring first; assign publishers after SQL/APIM create their identities
to avoid cyclic dependencies. All resources represented by this model must exist
in the **same subscription/resource group** as its deployment. Health-model
location is independently selectable; check service support before opting in.
Choose a model name distinct from the entity names in `model.json`.

## Supported API and permissions

Public ARM resource types support the complete model:

- `Microsoft.CloudHealth/healthmodels@2026-11-01`
- `.../authenticationsettings@2026-11-01`
- `.../entities@2026-11-01` (signals and dependency aggregation are entity properties)
- `.../relationships@2026-11-01`

There is no invented standalone `signals` or `rollups` resource. The root entity
has the model's name, as in Microsoft's Bicep quickstart. The module configures
the auto-created root and creates nine additional entities, thirteen
relationships, and a system-assigned identity. No discovery, notifications,
action groups, automation, or health alerts are enabled.

Before deployment, confirm `Microsoft.CloudHealth` registration, supported region
and subscription availability, quotas, and current signal pricing. These are
live checks intentionally not performed here. The deployer needs model/resource
deployment permissions plus role-assignment permissions (for example Contributor
and Role Based Access Control Administrator on the isolated resource group).
The model receives **Reader only** on Front Door, APIM, AKS and the two SQL
databases, and **Monitoring Reader only** on the workspace. It receives no
subscription-wide or workload-write roles. Role propagation can temporarily
produce Unknown/error signals even after deployment succeeds.

## Operation-aware graph and rollup

```text
Inventory workload root (MaxNotHealthy: degraded >=1, unhealthy >=2)
├── Read stock (WorstOf)
│   ├── Front Door
│   ├── APIM
│   └── Inventory API readiness/pods
│       ├── Inventory SQL
│       └── AKS
└── Adjust stock (WorstOf)
    ├── Front Door                  [shared entity]
    ├── APIM                        [shared entity]
    ├── Inventory API readiness/pods [shared entity]
    └── Catalog API requests/readiness/pods
        ├── Catalog SQL
        └── AKS                    [shared entity]
```

All impacts are Standard. A Catalog failure makes adjustments Unhealthy and
the root Degraded, while stock reads and Inventory readiness can stay Healthy.
Inventory SQL or shared ingress failure affects both operations. There is
deliberately **no Inventory API -> Catalog edge**, no global Inventory request-error
signal, and no APIM global 5xx signal: adjustment errors must not poison reads.
The root expresses operation coverage, not “every component must be perfect”:
one non-healthy operation is Degraded; two are Unhealthy. This includes two
Degraded operations, not just two complete outages.

`ignoreUnknown=false` is explicit. Do not mistake this for a fail-closed switch:
WorstOf does not elevate Unknown above a known Healthy value. At the root the
threshold-bearing MaxNotHealthy strategy counts non-healthy children without
silently excluding Unknown. Coverage signals on both operations address silent
request streams; monitoring errors still require investigation.

## Signals, windows, missing data, and recovery

All paid signals refresh every minute. Platform metrics aggregate over five
minutes. KQL retrieves a five-minute window **ending two minutes ago**
(`ago(7m)..ago(2m)`) to allow ingestion latency; the enclosing query time grain is
ten minutes. Every query emits one numeric `value` column (possibly null for
insufficient request evidence).

| Entity/signal | Degraded | Unhealthy | Evidence |
| --- | --- | --- | --- |
| Each operation: server errors | >=5% | >=20% | Inventory AppRequests; GET `/stock*` versus POST `/stock/*/adjustments`, excluding business 4xx |
| Each operation: p95 | >=1000 ms | >=3000 ms | Same operation-specific request set |
| Each operation: sample coverage | fewer than 5 observed requests | never from this 0/1 signal | Insufficient traffic is explicitly Degraded, not success |
| Each API: readiness errors/p95/coverage | same thresholds | same thresholds | Only GET `/readyz`; Inventory readiness intentionally excludes Catalog |
| Each API: observed running pods | — | <1 | Latest KubePodInventory record per PodUid, matching cluster, namespace and service |
| Catalog: business request failures | >=5% | >=20% | Catalog requests excluding probes and client 4xx |
| Each SQL database: client failures | >=5% | >=20% | SQL AppDependencies from its owning role |
| Each SQL database: platform availability | <100% | <90% | `Microsoft.Sql/servers/databases`, `availability`, Average |
| Front Door: origin reachability | <100% | <90% | `Microsoft.Cdn/profiles`, `OriginHealthPercentage`, Average |
| APIM, AKS, both SQL databases | platform-defined | platform-defined | Azure Resource Health |

`KubePodInventory.PodStatus=Running` is **not** the Kubernetes Ready condition;
the model does not claim otherwise. Database-aware readiness comes from actual
`/readyz` responses. Running pod observations are an additional availability
guard. No observations yields zero and therefore Unhealthy, which may mean
either no pods **or a collector outage**. Check ingestion before diagnosing pods.
It can retain a deleted pod observation until the window expires.

Error/latency signals require five observed samples, otherwise return null (no
healthy value is fabricated). Coverage returns 1 for insufficient samples and 0
otherwise, so stopping traffic does not produce a green operation. Keep at least
five valid read and adjustment requests per five-minute window during exercises.
The SQL dependency signal may be Unknown without sufficient SQL spans; database
readiness and platform availability provide independent evidence. Missing tables,
unsupported Resource Health, query failures and revoked RBAC are monitoring gaps,
not proof of application health. A pure threshold API cannot implement a custom
“missing after N periods” state machine; no such property is invented.

Weighted counts use `ItemCount`, but p95 uses observed spans; therefore retain
100% sampling during the workshop. Five samples is a lab floor, not a meaningful
production percentile/SLO. These fixed thresholds are illustrative, not learned
baselines. An injected 503 can appear after the next refresh once eligible data
arrives. Recovery requires enough successful samples and bad data aging out of
the window, normally **up to eight minutes plus ingestion/service propagation**.
There is no custom hysteresis or guarantee of an exact deadline. Wait through a
complete window, inspect source queries, and verify both operation and root states.

Platform Resource Health is not a probe of APIM policies, AKS pods, Entra login,
or SQL permissions. Front Door origin probes must exercise the configured APIM
probe path without depending on Catalog; they are not full authenticated client
transactions. Run authenticated end-to-end smoke/traffic as well. If failed
requests never reach Inventory, operation coverage degrades while ingress and
platform evidence aid diagnosis; do not claim comprehensive synthetic monitoring.

## Verification and exercises after explicit deployment

1. Confirm model and authentication provisioning, role scopes, both APIs' role
   names, namespace/service selectors, and populated source tables.
2. Run the query templates in workspace Logs using the deployed identifiers;
   replace `__...__` tokens with the same values the compiled template supplies.
   Arrays inserted into `dynamic(...)` are JSON-encoded to avoid KQL injection.
   The portal query uses **your** identity; the model uses **its own** identity.
3. Sustain both operation streams. Observe Healthy baseline after a full window.
4. Fail Catalog: adjustment requests return 503, reads still succeed, Inventory
   readiness remains healthy; adjustment Unhealthy/root Degraded.
5. Inject Inventory latency/errors: assess operation-specific latency/error
   signals. Probes intentionally bypass fault injection.
6. Stop Catalog pods or deny Catalog SQL access: observe the Catalog branch
   without contaminating reads. Stop traffic separately to observe coverage,
   not to simulate healthy recovery.
7. Reset faults/access/replicas, resume both traffic streams, and inspect
   recovery after the complete observation window. Do not create alert actions
   or destructive SQL/network experiments without separate approval.

Offline checks:

```bash
az bicep build --file infra/monitoring/main.bicep --stdout >/dev/null
az bicep build --file infra/monitoring/publisher.bicep --stdout >/dev/null
az bicep build --file infra/health-model/main.bicep --stdout >/dev/null
python3 -m unittest discover -s tests -p 'test_health_model*.py'
```

Bicep validates ARM properties/types. Tests check the opt-in boundary and graph
isolation. KQL was checked against published table schemas but **not executed
against a live workspace**; source ingestion and actual exporter naming remain
mandatory live acceptance checks. The templates contain no health-model API
blocker; live availability and Milestone B demonstration remain unverified.

Costs: 20 metric/log signals plus four free Resource Health signals, subject to
current service billing; Log Analytics ingestion/retention and Application Insights
usage are additional. Log signals run each minute even in an idle lab. Delete the
health model after the exercise to stop its signal charges; deleting it removes
entities but not represented resources. Also remove its six role assignments
(one workspace plus five represented resources) by exact assignment ID/scope
before deleting the model identity to avoid orphaned role assignments. Do not
delete shared monitored resources or pre-existing resources referenced by AGENTS.

## Official sources

Verified against public documentation on 2026-12-31:

- [Health model ARM/Bicep reference](https://learn.microsoft.com/azure/templates/microsoft.cloudhealth/healthmodels)
- [Entities/signals/aggregation schema](https://learn.microsoft.com/azure/templates/microsoft.cloudhealth/healthmodels/entities)
- [Relationships](https://learn.microsoft.com/azure/templates/microsoft.cloudhealth/healthmodels/relationships)
- [Authentication settings](https://learn.microsoft.com/azure/templates/microsoft.cloudhealth/healthmodels/authenticationsettings)
- [Official Bicep quickstart, including root entity naming](https://learn.microsoft.com/azure/azure-monitor/health-models/tutorial-bicep)
- [Permissions and identity](https://learn.microsoft.com/azure/azure-monitor/health-models/create)
- [Signal/query semantics](https://learn.microsoft.com/azure/azure-monitor/health-models/signals)
- [Health state and propagation concepts](https://learn.microsoft.com/azure/azure-monitor/health-models/concepts)
- [Entra authentication for Application Insights](https://learn.microsoft.com/azure/azure-monitor/app/azure-ad-authentication)
- [AppRequests schema](https://learn.microsoft.com/azure/azure-monitor/reference/tables/apprequests)
- [AppDependencies schema](https://learn.microsoft.com/azure/azure-monitor/reference/tables/appdependencies)
- [KubePodInventory schema](https://learn.microsoft.com/azure/azure-monitor/reference/tables/kubepodinventory)
- [Front Door metrics](https://learn.microsoft.com/azure/azure-monitor/reference/supported-metrics/microsoft-cdn-profiles-metrics)
- [SQL database metrics](https://learn.microsoft.com/azure/azure-monitor/reference/supported-metrics/microsoft-sql-servers-databases-metrics)

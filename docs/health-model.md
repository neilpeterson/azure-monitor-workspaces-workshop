# Monitoring and the health model

## Delivery sequence

`make deploy` deploys basic monitoring and the application, runs public API smoke
checks, then deploys the health model and its two live tests. A failed
application stage prevents that run's health-model deployment. Full preflight
checks health-model configuration and provider availability before creating
resources. `make what-if` includes the model in its composed resource preview,
but cannot run application readiness or smoke checks.

The entry point is `infra/health-model/main.bicep`, which maps the shared lab
configuration onto `model.bicep`, the implementation. Opt-in is enforced by the
launcher: component-only deployment requires the explicit `ENABLE_HEALTH_MODEL=1`
flag. Compiling or deploying the template directly has no such gate. Leaving the
model out of a later incremental deployment does **not** delete an existing
model or web test.

## Configuration and commands

Use the same inherited parameter file as the application. The model is included
in ordinary `make deploy`; the commands below update it independently without an
image rebuild or AKS rollout.

```powershell
make what-if PARAMS=infra/parameters/local.bicepparam COMPONENT=health-model ENABLE_HEALTH_MODEL=1
make deploy-health-model PARAMS=infra/parameters/local.bicepparam ENABLE_HEALTH_MODEL=1
make traffic PARAMS=infra/parameters/local.bicepparam DURATION=900 INTERVAL=5
```

Run `make health-check` in another terminal after a complete observation window.
It checks all expected entities, signal count, paid-signal evaluation freshness,
known signal states, and the root state using the service's
evaluated results (and therefore the model's data-access identity). A green root
alone is insufficient. For a partial-failure exercise use
`make health-check EXPECTED_STATE=Degraded`; evidence and freshness checks still
apply, so keep traffic running.

Deployment checks provider registration, advertised model region/API, and prints
an initial evaluation report. Initial Unknown/missing telemetry is reported as
pending, not proof of health; `make health-check` exits nonzero until its criteria
are met. It neither generates traffic nor retries indefinitely. Unsupported
Resource Health and missing telemetry must be investigated, not bypassed.

`config.healthModel.location` selects the model region independently. The live tests
use the application's monitoring region. Optional overrides under
`config.healthModel.settings` merge with `infra/health-model/settings.json`:

| Setting | Default | Allowed values / meaning |
| --- | --- | --- |
| `errorDegradedPercent`, `errorUnhealthyPercent` | 5, 20 | Integer percentages; 0 < degraded < unhealthy <= 100. |
| `latencyDegradedMs`, `latencyUnhealthyMs` | 1000, 3000 | Integer milliseconds; 0 < degraded < unhealthy <= 60000. |
| `capacityDegradedPercent` | 40 | 1..99; APIM gateway load above this is Degraded, never Unhealthy. |
| `dtuDegradedPercent` | 70 | 1..99; SQL DTU use above this is Degraded, never Unhealthy. |
| `minimumRunningPods` | 2 | 2..100; fewer running pods for an API is Degraded, and none is Unhealthy. |
| `windowMinutes` | 5 | 5, 15, 30, or 60; metric and KQL observation window. |
| `ingestionDelayMinutes` | 2 | 0..15; KQL window ends this many minutes ago. |
| `refreshMinutes` | 1 | 1, 5, 10, 15, 30, or 60. |
| `minimumSamples` | 5 | 1..1000 observed application spans before evaluating request rates. |
| `syntheticTestsEnabled` | true | Runs both live tests and attaches one signal to each user action. |
| `syntheticLocations` | Three Azure test-location IDs | 1..16 unique IDs; use supported Application Insights availability locations, not Azure region names. |

For example, inside the local file's `config` object:

```bicep
healthModel: {
  ...base.config.healthModel
  location: '<HEALTH_MODEL_REGION>'
  settings: {
    windowMinutes: 5
    minimumSamples: 5
    syntheticTestsEnabled: true
  }
}
```

Make traffic options are `COUNT` (1..1000, default 30), `INTERVAL` (seconds, default
5), and `DURATION` (0..3600 seconds, default 0). A nonzero duration replaces the
iteration count and requires an interval of at least five seconds, keeping a
single runner's three-request cycle below the shared 60/minute API limit.
Other callers can still exhaust that limit. A cycle already started finishes its
compensating write even after the duration expires; failed restoration stops the
runner. Inspect stock/history before retrying non-idempotent adjustments.

Successful application rollouts, health-model deployment, fault configuration,
and resets add annotations if this lab's model exists. Annotation failures emit
warnings without turning a successful recovery into a failed operation.
The operator needs annotation write access on the model. These use the ARM REST
API through the existing Azure CLI; no extra CLI extension is required.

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

### Module contracts

All modules target the current resource group. Each component's `main.bicep` takes
the shared typed `config`, plus a `dependencies` object holding the `result`
outputs of earlier components when it needs any, and returns one `result` object.

| Module | Reads from `dependencies` | `result` |
| --- | --- | --- |
| `monitoring/main.bicep` | None | `workspaceName`, `location`, `workspaceResourceId`, `applicationInsightsName`, `applicationInsightsAppId`, `applicationInsightsConnectionString` |
| `health-model/main.bicep` | `monitoring`, `aks`, `sql`, `afd`, `apim` | `name`, `resourceId`, `principalId`, `syntheticTestNames` |

`monitoring/publisher.bicep` is a helper, not a component. It takes
`applicationInsightsName` and `principalId` (managed identity object/principal
ID, **not client ID**) and has no outputs.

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
the auto-created root and creates ten additional entities, thirteen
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
Inventory workload (worst of)
├─ Look up stock (live test, logs)
│  ├─ Public entry
│  │  ├─ Front Door (origin health)
│  │  └─ APIM (status, load)
│  └─ Inventory API (pods)
│     ├─ AKS (cluster status)
│     └─ Inventory DB (status, load)
└─ Adjust stock (live test, logs)   [Limited impact]
   ├─ Public entry   [same as above]
   ├─ Inventory API   [same as above]
   └─ Catalog API (pods, logs)
      ├─ AKS   [same as above]
      └─ Catalog DB (status, load)
```

The model starts from what users need to do, then follows what each action needs:
user actions, app parts, and Azure resources. An entity is linked below another only
if the one above cannot do its job without it, so nothing but the two actions sits
directly under the workload. Public entry groups Front Door and APIM and has no
signals of its own. The text in brackets names the main evidence each entity uses.

Looking up stock is the workload's main job, so losing it makes the workload
Unhealthy. Losing adjustments is a partial outage: Adjust stock has Limited impact,
so an Unhealthy Adjust stock makes the workload Degraded. A merely Degraded Adjust
stock does not change the workload, so inspect it directly as well. Every other
impact is Standard.

Do not add an overall 5XX signal to Front Door, APIM or Inventory API: it would count
failed adjustments and bypass the Limited impact. Front Door's origin probe reaches
Inventory DB through `/readyz`, so a database failure also turns Front Door
Unhealthy; check the database first when both are red.

Redeploying does not delete entities or relationships removed from `model.json`.
Delete them from an existing model separately; `make health-check` reports any
unexpected entity.

`ignoreUnknown=false` is explicit. Do not mistake this for a fail-closed switch:
WorstOf does not elevate Unknown above a known Healthy value, including at the
root. The live tests give both user actions evidence when nobody is using the API;
monitoring errors still require investigation.

## Signals, windows, missing data, and recovery

By default, paid signals refresh every minute. Platform metrics aggregate over five
minutes. KQL retrieves a five-minute window **ending two minutes ago**
(`ago(7m)..ago(2m)`) to allow ingestion latency; the enclosing query time grain is
eight minutes (window + delay + one minute). Every query emits one numeric `value` column (possibly null for
insufficient request evidence).

| Entity/signal | Degraded | Unhealthy | Evidence |
| --- | --- | --- | --- |
| Look up stock, Adjust stock: live test errors | >=5% | >=20% | `AppAvailabilityResults`, scoped to this Application Insights resource and exact test name |
| Inventory API: running pods | <2 | <1 | Latest KubePodInventory snapshot for the cluster and namespace, counting the service's pods |
| Look up stock: errors | >=5% | >=20% | Inventory AppRequests for GET `/stock*`, excluding business 4xx |
| Look up stock: p95 | >=1000 ms | >=3000 ms | Same requests |
| Adjust stock: errors and p95 | same as lookups | same as lookups | Inventory AppRequests for POST `/stock/*/adjustments`, excluding business 4xx |
| Catalog API: running pods | <2 | <1 | Same pod query for Catalog |
| Catalog API: request errors | >=5% | >=20% | Catalog requests excluding probes and client 4xx |
| Each SQL database: platform availability | <100% | <90% | `Microsoft.Sql/servers/databases`, `availability`, Average |
| Each SQL database: DTU use | >70% | never | `Microsoft.Sql/servers/databases`, `dtu_consumption_percent`, Average |
| APIM: gateway capacity | >40% | never | `Microsoft.ApiManagement/service`, 30-minute Average; `Capacity` on Developer, `CpuPercent_Gateway` on PremiumV2 |
| Front Door: origin reachability | <100% | <90% | `Microsoft.Cdn/profiles`, `OriginHealthPercentage`, Average |
| APIM, AKS, both SQL databases | platform-defined | platform-defined | Azure Resource Health |

`KubePodInventory.PodStatus=Running` is **not** the Kubernetes Ready condition;
the model does not claim otherwise. Front Door's origin probe exercises the
Inventory API's database-aware `/readyz`. Running pod observations are an additional
availability guard. The query counts only the latest snapshot, so a deleted pod drops out at
the next collection. No pods for a service yields zero and therefore Unhealthy.
No rows for the whole namespace yields no result, so a collector outage is a
monitoring gap rather than a reported pod outage.

High load is a warning, not an outage, so capacity and DTU never report Unhealthy. The
API requires an Unhealthy rule, so the model uses one above 100%, which a percentage
cannot reach. APIM capacity uses a 30-minute average because Microsoft advises acting on
sustained load, and 40% for a single unit. On the Developer tier, `Maximum`
always reports 0. Capacity does not reflect the lab's request rate limit. The
DTU thresholds are starting points and apply only to DTU-based database tiers.

Error/latency signals require five observed samples, otherwise return null (no
healthy value is fabricated). Without traffic they are Unknown, and the live tests are
the remaining evidence for each user action. Keep at least five valid read and
adjustment requests per five-minute window during exercises. Missing tables,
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

Two Standard availability tests run through the public Front Door URL every five
minutes from each configured location. Both check certificate validity and remaining
lifetime; redirects, retries and dependent-resource downloads are disabled.

| Live test | Request | Passes when |
| --- | --- | --- |
| Look up stock | `GET /stock/SKU-1001` | HTTP 200 and `SKU-1001` in the response |
| Adjust stock | `POST /stock/SKU-1001/adjustments`, removing 1,000,000 units | HTTP 409 and `Insufficient stock` in the response |

The adjustment test goes through Front Door, APIM, Inventory API, Catalog API and both
databases, and is then refused because there is not enough stock. It changes no stock
and records no adjustment, so it does not prove that a write is saved. Keep SKU-1001
below 1,000,000 units.

With the default window a live test usually has about three results, one per location,
so a single failed result is enough to report Unhealthy. WAF/rate limits still apply;
no bypass rule or caller credential is added. Verify the platform tests can publish to
the Entra-only Application Insights resource without weakening its authentication.

Setting `syntheticTestsEnabled=false` disables both web tests on redeployment and omits
their signals; the resources are not conditionally omitted and accidentally left
running. An entirely disabled health-model deployment does not update or disable
already-deployed web tests.

Platform Resource Health is not a probe of APIM policies, AKS pods, Entra login,
or SQL permissions. Front Door origin probes must exercise the configured APIM
probe path without depending on Catalog; they are not full business transactions.
Run anonymous end-to-end lab smoke/traffic as well. If failed requests never reach
Inventory, the live tests and Front Door origin health show it.

## Verification and exercises after explicit deployment

1. Confirm model and authentication provisioning, role scopes, both APIs' role
   names, namespace/service selectors, and populated source tables.
2. Run the query templates in workspace Logs using the deployed identifiers;
   replace `__...__` tokens with the same values the compiled template supplies.
   Arrays inserted into `dynamic(...)` are JSON-encoded to avoid KQL injection.
   The portal query uses **your** identity; the model uses **its own** identity.
3. Sustain both operation streams. Observe Healthy baseline after a full window.
4. Fail Catalog: adjustment requests return 503 and reads still succeed. Catalog
   API and Adjust stock become Unhealthy, the root Degraded, and Look up stock stays Healthy.
5. Inject Inventory latency/errors: Look up stock, Adjust stock and the root become Unhealthy. Probes intentionally bypass fault injection.
6. Stop Catalog pods or deny Catalog SQL access: observe the Catalog branch
   without contaminating reads. Stopping traffic leaves only the live tests as
   evidence; it does not simulate recovery.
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

Bicep validates ARM properties/types. Tests check the launcher's opt-in boundary and
graph isolation. KQL was checked against published table schemas but **not executed
against a live workspace**; source ingestion and actual exporter naming remain
mandatory live acceptance checks. The templates contain no health-model API
blocker; live availability and Milestone B demonstration remain unverified.

Costs: 15 metric/log signals with live tests enabled (13 when disabled),
plus four free Resource Health signals, subject to current service billing.
Standard availability test executions are charged separately per location/run;
Log Analytics ingestion/retention and Application Insights
usage are additional. Log signals run each minute even in an idle lab. Delete the
health model after the exercise to stop its signal charges; deleting it removes
entities but not represented resources. Separately disable/delete its two named
`Microsoft.Insights/webtests` resources, which are not children of the model and
otherwise keep running and billing. Also remove its six role assignments
(one workspace plus five represented resources) by exact assignment ID/scope
before deleting the model identity to avoid orphaned role assignments. Do not
delete shared monitored resources or pre-existing resources referenced by AGENTS.

Follow-ups remain explicit: per-operation health objectives, approved action
groups/entity alerts, and a scheduled write-test runner with a dedicated SKU and
safe compensation. Discovery, dynamic thresholds, external health reports,
Prometheus, nested models, and SRE remediation are not part of this increment.
The model's own Metrics blade provides resource-level telemetry independently of
entity health; no model-level alerts are enabled.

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

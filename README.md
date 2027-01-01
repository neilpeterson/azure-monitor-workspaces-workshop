# AKS inventory health-model lab

A small inventory system for testing [Azure Monitor health models](https://learn.microsoft.com/en-us/azure/azure-monitor/health-models/overview). See [TASKS.md](TASKS.md) for the agreed architecture, delivery plan, and follow-ups.

## Quickstart

After the [one-time workstation/Azure setup](docs/workshop.md#before-deploying), run commands from the repository root.

```powershell
make deploy PARAMS=infra/parameters/local.bicepparam
```

This deploys the full lab end to end: Azure infrastructure, both image builds
and scans in ACR, SQL initialization, generated AKS manifests and workloads,
readiness checks, public API smoke tests, and then the health model with its
read-availability test. No separate build or deployment commands are required.
Set `config.healthModel.location` in the parameter file and register
`Microsoft.CloudHealth` in the target subscription before deploying.
Commit tracked source changes before deploying.

### Choose the networking mode

Set `config.network.privateNetworkingEnabled` in your parameter file:

| Value | Connectivity |
| --- | --- |
| `false` | Simpler public-endpoint lab: APIM Developer without VNet injection, public AKS gateway restricted to APIM IPs, SQL restricted to the AKS outbound IP and developer IP. |
| `true` (default) | Existing private networking: shared VNet, internal AKS gateway, SQL/ACR private endpoints and private build pool. APIM Developer or PremiumV2. |

For a **new public lab**, copy the placeholder example without overwriting your
existing private lab parameters:

```powershell
Copy-Item infra/parameters/public.example.bicepparam infra/parameters/public.local.bicepparam
```

Fill the placeholders in the ignored copy, including a **new resource group and
name prefix**, then use that same file for full or component deployments:

```powershell
make deploy PARAMS=infra/parameters/public.local.bicepparam
make deploy-sql PARAMS=infra/parameters/public.local.bicepparam
make smoke PARAMS=infra/parameters/public.local.bicepparam
```

The launcher rejects changing networking mode in an existing resource group.
This is a deployment-time choice, not an in-place migration switch. Both modes
use the same APIs, workload identities, health model, and fault exercises.
Public mode still has AKS-managed node/pod networking and pod isolation; it
removes custom private connectivity between Azure services.

## Target architecture

### Application architecture

#### Public networking (`false`)

```mermaid
flowchart LR
    Client["Client"] -->|HTTPS| AFD["Front Door + WAF"]
    AFD -->|HTTPS| APIM["APIM Developer<br/>FDID header policy"]
    APIM -->|"HTTP / APIM IPs only"| Gateway["AKS public gateway"]
    Gateway -->|HTTP| Inventory["Inventory API"]
    Inventory -->|"HTTP / adjustments only"| Catalog["Catalog API"]
    Inventory -->|TLS| SQL["Azure SQL<br/>Inventory + Catalog databases"]
    Catalog -->|TLS| SQL
```

SQL's firewall allows the fixed AKS outbound IP and your developer IP, **not**
the broad "Allow Azure services" rule. Entra authentication and database-specific
permissions still apply. ACR uses its authenticated public endpoint and standard
hosted ACR Tasks; no private build pool or private DNS is deployed.

**Lab limitations:** The FDID policy rejects missing/wrong `X-Azure-FDID` headers,
but a direct caller can forge a matching header. Without the private-mode network
restrictions, this is **not guaranteed Front Door-only access**. APIM-to-AKS HTTP
is now over public endpoints and is unencrypted. Use only disposable data, never
credentials or sensitive payloads; use HTTPS and stronger origin protection for
production. Caller authentication remains disabled in both modes.

#### Private networking (`true`)

The request path below shows the Premium v2 configuration. Build, registry, and
SRE resources are omitted for clarity; they remain part of the lab. APIM and AKS
share the lab's private application network. The SQL private endpoint is in that
same VNet's `private-endpoints` subnet. Azure SQL itself runs outside the VNet;
both databases share one logical server and are reached through that endpoint.

Stock reads use Inventory and its database. Adjustments also call Catalog and
its database. Public API access is anonymous for this lab.

**Lab-only HTTP:** Private application hops use HTTP solely to avoid creating and
managing certificates for this lab. Use HTTPS for all application hops in any
production deployment.

```mermaid
flowchart LR
    Client["Client"] -->|HTTPS| AFD["Front Door + WAF"]

    subgraph VNet["Private application VNet"]
        APIM["APIM Premium v2"]
        Gateway["AKS<br/>Private gateway"]
        Inventory["AKS<br/>Inventory API"]
        Catalog["AKS<br/>Catalog API"]
        SqlEndpoint["SQL private endpoint<br/>private-endpoints subnet"]
        APIM -->|HTTP| Gateway
        Gateway -->|HTTP| Inventory
        Inventory -->|"HTTP / adjustments only"| Catalog
        Inventory -->|TLS| SqlEndpoint
        Catalog -->|TLS| SqlEndpoint
    end

    AFD -->|"HTTPS / Private Link"| APIM
    SqlEndpoint -->|"Private Link / TLS"| SQL["Azure SQL logical server<br/>Inventory + Catalog databases"]
```

### Health-model architecture

The health model answers **"Can users read and adjust stock?"**, rather than just
"Are the Azure resources running?" It is a health dependency graph, not another
application request path. Each operation, service, or resource is an **entity**;
telemetry-based **signals** determine its health.

```mermaid
flowchart TB
    Root["Overall inventory workload health<br/>Rolls up the two operations"]
    Root --> Read["Read stock"]
    Root --> Adjust["Adjust stock"]
    Read --> Shared["Shared dependencies<br/>Front Door + APIM + AKS<br/>Inventory API + Inventory SQL"]
    Adjust --> Shared
    Adjust --> CatalogHealth["Adjustment-only dependencies<br/>Catalog API + Catalog SQL"]
```

**How to read it:** Arrows point down to what an entity depends on; health rolls
up in the opposite direction. Both operations need the shared dependencies, but
only adjustments need Catalog. The bottom boxes group dependencies for clarity;
the deployed model tracks them individually.

**What drives the health states:** Request errors and latency measure each
operation. Readiness checks and pod counts assess the APIs; SQL availability and
client failures assess the databases; Front Door origin metrics and Azure
Resource Health assess the infrastructure. A public availability test also
calls `GET /stock/SKU-1001` through Front Door to check the read path end to end.
These signals use Azure Monitor metrics and application/pod telemetry in Log
Analytics, evaluated against configured thresholds. Missing evidence can produce
an **Unknown** state; it is not treated as proof of health.

**Example:** A Catalog failure can make Adjust stock **Unhealthy** while Read
stock stays **Healthy**. The overall workload becomes **Degraded**, showing
partial availability instead of reporting the whole application as down. The
root is configured to become **Unhealthy** when both operations are non-healthy.
See [health-model configuration](docs/health-model.md) for detailed signals and rollup.

## Test the deployed API

Discover the public URL using the subscription and resource group from your local parameter file. No bearer token or API key is needed:

```powershell
$ApiUrl = az deployment group show --subscription '<SUBSCRIPTION_ID>' --resource-group '<RESOURCE_GROUP>' --name workshop-afd --query properties.outputs.result.value.endpointUrl --output tsv
```

```powershell
# Read all stock, one item, and its adjustment history (HTTP 200).
Invoke-RestMethod -Uri "$ApiUrl/stock" | ConvertTo-Json -Depth 10
Invoke-RestMethod -Uri "$ApiUrl/stock/SKU-1001" | ConvertTo-Json -Depth 10
Invoke-RestMethod -Uri "$ApiUrl/stock/SKU-1001/adjustments" | ConvertTo-Json -Depth 10

# Automated read/write check using your configured lab's deployment outputs.
make smoke PARAMS=infra/parameters/local.bicepparam
```

To test writes manually, add one unit and then remove it. Both requests should
return HTTP 201; adjustments exercise Inventory, Catalog, and both SQL databases.

```powershell
try { Invoke-RestMethod -Uri "$ApiUrl/stock/SKU-1001/adjustments" -Method Post -ContentType 'application/json' -Body '{"delta":1,"reason":"README test receive"}' -ErrorAction Stop; Invoke-RestMethod -Uri "$ApiUrl/stock/SKU-1001/adjustments" -Method Post -ContentType 'application/json' -Body '{"delta":-1,"reason":"README test restore"}' -ErrorAction Stop } catch { throw "Adjustment test failed; inspect stock/history before retrying. $($_.Exception.Message)" }
```

These writes restore the quantity but leave adjustment-history records. If a
request fails, inspect stock/history before retrying: POSTs are not idempotent.
The shared business-request limit is 60/minute. Catalog, `/docs`, `/healthz`,
and `/readyz` are not public APIM operations.

## Created resources

The [resource inventory](docs/resources.md) lists every resource returned for the
lab resource group, plus nested configuration and Kubernetes
objects, with all environment-specific names and identifiers masked. Resource
types and counts were checked against Azure and the supplied portal screenshot
on 2026-12-31.

| Area | Resources |
| --- | --- |
| Public entry | Front Door Premium, endpoint/routing, WAF policy; APIM Developer, or Premium v2 with managed Private Link in private mode. |
| Applications | AKS, node pool, public or private gateway, separate Inventory/Catalog deployments. |
| Images | ACR Premium; private endpoint and idle managed build pool only in private mode. Public mode uses hosted ACR Tasks. |
| Data | Azure SQL server, `inventory` and `catalog` databases; private endpoint or AKS outbound-IP firewall rule. |
| Network | Private mode: shared VNet, four subnets, NSGs, private DNS, NAT and endpoints. Public mode: fixed AKS gateway/outbound public IPs; AKS manages its underlying network. |
| Identity | AKS, workload, add-on, APIM, and SRE identities with scoped permissions. |
| Observability | Log Analytics, Application Insights, data collection rule, diagnostics, smart detector alert. |
| Health model | Azure Monitor health model, managed identity and scoped permissions, operation/dependency entities and signals, Standard read-availability test through Front Door. |
| SRE Agent | Agent resource and identities only; no workload connectors or remediation. |

## Services

| Service | Endpoints | Depends on |
| --- | --- | --- |
| Catalog API (`services/catalog`) | `GET /products`, `GET /products/{sku}`, `POST /products`, `PATCH /products/{sku}` | Catalog database |
| Inventory API (`services/inventory`) | `GET /stock`, `GET /stock/{sku}`, `GET /stock/{sku}/adjustments`, `POST /stock/{sku}/adjustments` | Inventory database; Catalog API for adjustments only |

Both services also expose `GET /healthz` (process is up) and `GET /readyz` (the service's own database is reachable), plus OpenAPI docs at `/docs`. Inventory readiness deliberately ignores Catalog, so a Catalog outage blocks stock adjustments (`503`) while stock reads keep working.

Local SQLite development creates tables and seeds five sample SKUs (`SKU-1001`
to `SKU-1005`). Azure SQL uses explicit privileged bootstrap; deployed APIs only
validate existing tables and operate on data.

### Configuration

| Variable | Service | Purpose |
| --- | --- | --- |
| `SQL_SERVER`, `SQL_DATABASE` | Both | Azure SQL server FQDN and database name. Authentication uses Microsoft Entra: workload identity in AKS, `DefaultAzureCredential` elsewhere. |
| `DATABASE_URL` | Both | SQLAlchemy URL that overrides the Azure SQL settings, e.g. `sqlite:///./catalog.db` for local development. |
| `DATABASE_INIT_MODE` | Both | `runtime` for Azure SQL: no DDL or seeding. `local` permits automatic initialization only with SQLite. |
| `SEED_SAMPLE_DATA` | Both | Enables local sample data; deployed workloads set `false`. Privileged bootstrap prepares the Azure SQL data separately. |
| `CATALOG_URL` | Inventory | Catalog base URL. Default: `http://catalog-api`. |
| `CATALOG_TIMEOUT_SECONDS` | Inventory | Timeout for Catalog calls. Default: `2`. |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Both | Enables OpenTelemetry export (requests, dependencies, SQL, logs) to Application Insights. |
| `FAULT_LATENCY_MS`, `FAULT_ERROR_RATE` | Both | Adds latency or returns HTTP 500 for a fraction (`0`-`1`) of API requests. Probes are unaffected. Use these to drive health-model state changes. |
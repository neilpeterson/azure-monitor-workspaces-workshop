# AKS inventory health-model lab

A small inventory system for testing [Azure Monitor health models](https://learn.microsoft.com/en-us/azure/azure-monitor/health-models/overview). See [TASKS.md](TASKS.md) for the agreed architecture, delivery plan, and follow-ups.

## Quickstart

After the [one-time workstation/Azure setup](docs/workshop.md#before-deploying),
run commands from the repository root on `staging`. All commands use your ignored
`infra/parameters/local.bicepparam`; no direct script calls are needed.
**No local Docker is required. Azure resources incur charges.**

```bash
make deploy
```

This deploys the full lab end to end: Azure infrastructure, both image builds
and scans in ACR, SQL initialization, generated AKS manifests and workloads,
readiness checks, and public API smoke tests. No separate build or deployment
commands are required. Commit tracked source changes before deploying.

Once the command succeeds, the Inventory API is accessible through Front Door.
See [API examples](#test-the-deployed-api) to call it, or
[troubleshooting](docs/troubleshooting.md) if deployment fails.
Azure Monitor health models remain a separate, deferred phase.

## Target architecture

The previous Developer-mode request path was validated on 2026-12-31.
The diagram shows the new Premium v2 option, which still needs live validation
after a fresh deployment. Health models remain deferred; see `TASKS.md`.

```mermaid
flowchart TB
    Client["Anonymous client / lab only"] -->|HTTPS| AFD["Azure Front Door + WAF"]

    subgraph VNet["VNet-connected application tier"]
        APIM["APIM Premium v2 / internal VNet injection"]
        subgraph AKS["AKS"]
            Gateway["Internal load balancer + Gateway API"]
            Inventory["Inventory API pod"]
            Catalog["Catalog API pod"]
            Gateway -->|HTTP| Inventory
            Inventory -->|"HTTP / stock adjustments only"| Catalog
        end
        APIM -->|"Private HTTP :80"| Gateway
    end

    AFD -->|"HTTPS / Private Link + FDID policy"| APIM
    Inventory -->|"TLS / private endpoint"| InventoryDB["Azure SQL / inventory database"]
    Catalog -->|"TLS / private endpoint"| CatalogDB["Azure SQL / catalog database"]
    ACR["Azure Container Registry"] -.->|"Image pull / private endpoint"| Inventory
    ACR -.->|"Image pull / private endpoint"| Catalog
    Build["ACR Tasks / private build pool"] -.->|"Build + push / private endpoint"| ACR
    Scan["Local Trivy / no Docker"] -.->|"Scan digests / developer IP"| ACR
    Inventory -.->|Telemetry| Monitor["Azure Monitor / Application Insights + workspaces"]
    Catalog -.->|Telemetry| Monitor
    APIM -.->|Diagnostics| Monitor
    Monitor -.->|"Later milestone"| Health["Azure Monitor health model"]
    SRE["Azure SRE Agent / deployment only / no workload connectors or agent logic"]
```

Solid arrows show the request/data path; dashed arrows show image distribution,
telemetry, or the later health-model phase. Other resource diagnostics also feed
Azure Monitor. SRE Agent sits outside the request path; workload integrations are
not configured in this phase.

Choose `config.apim.skuName` in the ignored parameter file:

| Value | Front Door to APIM | APIM networking |
| --- | --- | --- |
| `Developer` (shared default) | Public HTTPS, restricted by the AFD service-tag NSG and exact FDID policy | External VNet injection |
| `PremiumV2` | HTTPS over Front Door-managed Private Link, retaining the FDID policy | Internal VNet injection, delegated subnet, public network access disabled after connection approval |

`make deploy` handles the Premium v2 connection request, approval, and public-access
lockdown automatically. This requires private-endpoint approval permissions.
Premium v2 costs more and requires a fresh instance, not an in-place SKU change.
Private application traffic uses HTTP for now; HTTPS is a follow-up, not implied
by VNet isolation. SQL connections remain encrypted with Entra workload identity.
Developer administration/bootstrap uses narrow public-IP exceptions for the AKS
API server, SQL, and ACR; the application gateway remains private.

**Temporary lab exception:** caller authentication is disabled. Anyone who can
reach the Front Door endpoint can read stock and submit adjustments without a
token or API key. NSG/FDID restrictions protect the origin, not caller identity.
Use disposable lab data only; restoring authentication is tracked in `TASKS.md`.

## Test the deployed API

Discover the public URL using the subscription and resource group from your
local parameter file. No bearer token or API key is needed:

```bash
API_URL="$(az deployment group show \
  --subscription '<SUBSCRIPTION_ID>' \
  --resource-group '<RESOURCE_GROUP>' \
  --name workshop-afd \
  --query properties.outputs.result.value.endpointUrl --output tsv)"
```

```bash
# Read all stock, one item, and its adjustment history (HTTP 200).
curl --fail-with-body -sS "$API_URL/stock"
curl --fail-with-body -sS "$API_URL/stock/SKU-1001"
curl --fail-with-body -sS "$API_URL/stock/SKU-1001/adjustments"

# Automated read/write check using your configured lab's deployment outputs.
make smoke
```

To test writes manually, add one unit and then remove it. Both requests should
return HTTP 201; adjustments exercise Inventory, Catalog, and both SQL databases.

```bash
curl --fail-with-body -sS -w '\nHTTP %{http_code}\n' \
  "$API_URL/stock/SKU-1001/adjustments" \
  -H 'Content-Type: application/json' \
  -d '{"delta":1,"reason":"README test receive"}' &&
curl --fail-with-body -sS -w '\nHTTP %{http_code}\n' \
  "$API_URL/stock/SKU-1001/adjustments" \
  -H 'Content-Type: application/json' \
  -d '{"delta":-1,"reason":"README test restore"}'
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
| Public entry | Front Door Premium, endpoint/routing, WAF policy; APIM Developer or Premium v2 with managed Private Link. |
| Applications | AKS, node pool, private gateway, separate Inventory/Catalog deployments. |
| Images | ACR Premium, private endpoint, managed build pool (zero instances while idle). |
| Data | Azure SQL server, `inventory` and `catalog` databases, private endpoint. |
| Network | VNet, four subnets, NSGs, private DNS, NAT gateway, public IPs, load balancers, NICs. |
| Identity | AKS, workload, add-on, APIM, and SRE identities with scoped permissions. |
| Observability | Log Analytics, Application Insights, data collection rule, diagnostics, smart detector alert. |
| SRE Agent | Agent resource and identities only; no workload connectors or remediation. |

Use `make deploy` to deploy the complete lab.
Azure Monitor health models are [not deployed yet](docs/health-model.md).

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

## Run locally

Requires Python 3.12.

```bash
cd services
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r inventory/requirements.txt -r requirements-dev.txt

# Tests
(cd catalog && pytest) && (cd inventory && pytest)

# Run both APIs against SQLite
(cd catalog && PYTHONPATH=.. DATABASE_URL=sqlite:///./catalog.db uvicorn app.main:app --port 8081) &
(cd inventory && PYTHONPATH=.. DATABASE_URL=sqlite:///./inventory.db CATALOG_URL=http://localhost:8081 uvicorn app.main:app --port 8082) &

curl localhost:8082/stock/SKU-1001
curl -X POST localhost:8082/stock/SKU-1001/adjustments -H 'content-type: application/json' -d '{"delta": -5, "reason": "order"}'
```

## Build the images

No local Docker installation or daemon is required. After infrastructure exists,
build both `linux/amd64` images with the same pipeline used by `make deploy`:

```bash
make images
```

The launcher uploads only committed `services/` sources to `az acr build`.
A managed ACR Tasks pool in the VNet reaches the private registry; it scales to
one instance for new builds and back to zero afterward. This preview feature and
its dedicated subnet/NAT gateway preserve the developer-only public registry
allowlist. Pool compute is billed while allocated; NAT/public-IP costs remain
while the lab exists.

Local Trivy scans pushed images directly from ACR by digest, without Docker.
HIGH/CRITICAL findings block AKS deployment. Images that fail scanning remain in
the private registry but are not selected for deployment; reused images are
rescanned too. Temporary registry credentials are acquired through Azure CLI
and are not saved to your normal Docker configuration or Git.

The containers listen on port `8080` and run as a non-root user.

## SQL access and initialization

[`infra/sql/main.bicep`](infra/sql/main.bicep) creates an Entra-only logical server,
one database per API, and separate user-assigned workload identities federated to
`<service>-api` service accounts in namespace `inventory`. Workloads connect through
a private endpoint; only the configured developer IP may use public access.

The configured SQL administrator performs explicit schema/seed bootstrap.
Deployed application identities receive data access to their own database only,
not `db_ddladmin`. Local SQLite development retains automatic initialization.
If the AKS OIDC issuer changes, redeploy the SQL component to update federation.

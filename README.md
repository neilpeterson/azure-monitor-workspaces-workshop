# AKS inventory health-model lab

A small inventory system for testing [Azure Monitor health models](https://learn.microsoft.com/en-us/azure/azure-monitor/health-models/overview). See [TASKS.md](TASKS.md) for the agreed architecture, delivery plan, and follow-ups.

## Quickstart

Follow these steps from the repository root to deploy the lab and reach the
Inventory API through Front Door. Health models remain a later, separate phase.
**No local Docker is required. Azure resources incur charges.**

### 1. Prepare your workstation and Azure access

Install Azure CLI 2.86+, Python 3.12+, Git, Make, Trivy, kubectl, kubelogin, and
[ODBC Driver 18 for SQL Server](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server).
Use an Azure account with resource-deployment and role-assignment permissions,
and configure that account as the SQL administrator for bootstrap. You also need
an existing Entra group containing your account for AKS administration.
Check [regional availability and quota](docs/workshop.md#before-deploying).

```bash
git switch staging
python3.12 -m venv .venv
.venv/bin/python -m pip install -r services/requirements-dev.txt \
  -r services/catalog/requirements.txt -r services/inventory/requirements.txt
az login --tenant '<TENANT_ID>'
az bicep upgrade
```

Bicep must be 0.44.1 or newer. Register the deployment's resource providers in
your target subscription if they are not already registered:

```bash
for provider in Microsoft.Insights Microsoft.OperationalInsights Microsoft.Network \
  Microsoft.ContainerRegistry Microsoft.Authorization Microsoft.ContainerService \
  Microsoft.ManagedIdentity Microsoft.Sql Microsoft.Cdn Microsoft.ApiManagement Microsoft.App
do
  az provider register --namespace "$provider" --subscription '<SUBSCRIPTION_ID>' --wait
done
```

### 2. Configure the lab

Create the ignored local parameter file **only if it does not already exist**:

```bash
test -f infra/parameters/local.bicepparam || \
  cp infra/parameters/lab.example.bicepparam infra/parameters/local.bicepparam
```

Edit `infra/parameters/local.bicepparam` and replace the placeholders: subscription,
tenant, supported region and AKS version, new isolated resource-group/name prefix,
owner, developer object ID and public IPv4 `/32`, AKS administrator group, SQL
administrator, APIM publisher, and SRE Agent settings. Add shared-resource
exclusions as described in the [parameter guidance](docs/workshop.md#before-deploying).
Keep real identifiers in this ignored file; do not commit it.

Your workstation must retain the configured public egress IP throughout deployment
for ACR scanning, SQL bootstrap, and AKS access. Commit any tracked source changes
before proceeding; remote image builds use committed sources.

If recreating a deleted lab, [APIM soft-delete](https://learn.microsoft.com/azure/api-management/soft-delete)
reserves its name for 48 hours. Purge only the deleted lab instance, or wait for
retention to expire, before reusing that name.

### 3. Deploy everything

Run these commands in order. They use `infra/parameters/local.bicepparam`:

| Command | What it does |
| --- | --- |
| `make check` | Compile Bicep/parameters and run local tests; creates no Azure resources. |
| `make deploy` | Deploy infrastructure; build both images in ACR and scan them with Trivy; initialize SQL; generate/apply AKS manifests using scanned image digests; wait for readiness; run public API read/write smoke checks. |

No separate image-build or manifest-deployment commands are needed. Wait for
`make deploy` to finish successfully; provisioning APIM can take a long time.
If it fails, follow [troubleshooting](docs/troubleshooting.md) rather than
assuming the API is ready.

### 4. Call the public API

Use the same subscription and resource group as your local parameter file:

```bash
API_URL="$(az deployment group show \
  --subscription '<SUBSCRIPTION_ID>' \
  --resource-group '<RESOURCE_GROUP>' \
  --name workshop-afd \
  --query properties.outputs.result.value.endpointUrl --output tsv)" &&
curl --fail-with-body -sS -w '\nHTTP %{http_code}\n' "$API_URL/stock"
```

Expect **HTTP 200** and stock JSON. No bearer token or API key is required in this
temporary anonymous lab; use disposable data only. The public URL serves Inventory,
not Catalog, `/docs`, or the internal health endpoints. See
[API examples](#test-the-deployed-api) for individual items and stock adjustments.

## Target architecture

The public request path was validated in the deployed lab on 2026-12-31.
The diagram includes the deferred health-model phase; remaining acceptance and
control-review work is tracked in `TASKS.md`.

```mermaid
flowchart TB
    Client["Anonymous client / lab only"] -->|HTTPS| AFD["Azure Front Door + WAF"]

    subgraph VNet["VNet-connected application tier"]
        APIM["APIM Developer / external VNet mode"]
        subgraph AKS["AKS"]
            Gateway["Internal load balancer + Gateway API"]
            Inventory["Inventory API pod"]
            Catalog["Catalog API pod"]
            Gateway -->|HTTP| Inventory
            Inventory -->|"HTTP / stock adjustments only"| Catalog
        end
        APIM -->|"Private HTTP :80"| Gateway
    end

    AFD -->|"HTTPS / NSG service tag + FDID policy"| APIM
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

APIM accepts gateway traffic only from `AzureFrontDoor.Backend` and checks the
exact `X-Azure-FDID` in a global policy. There is no AFD-to-APIM Private Link.
Private application traffic uses HTTP for now; HTTPS is a follow-up, not implied
by VNet isolation. SQL connections remain encrypted with Entra workload identity.
Developer administration/bootstrap uses narrow public-IP exceptions for the AKS
API server, SQL, and ACR; the application gateway remains private.

**Temporary lab exception:** caller authentication is disabled. Anyone who can
reach the Front Door endpoint can read stock and submit adjustments without a
token or API key. NSG/FDID restrictions protect the origin, not caller identity.
Use disposable lab data only; restoring authentication is tracked in `TASKS.md`.

## Test the deployed API

Use `API_URL` from the quickstart. No bearer token or API key is needed:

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
| Public entry | Front Door Premium, endpoint/routing, WAF policy, APIM Developer. |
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

# AKS inventory health-model lab

A small inventory system for testing [Azure Monitor health models](https://learn.microsoft.com/en-us/azure/azure-monitor/health-models/overview). See [TASKS.md](TASKS.md) for the agreed architecture, delivery plan, and follow-ups.

## Target architecture

This diagram describes the solution implemented on `staging`, not an already
verified Azure deployment. Live acceptance and remaining control-review work are
tracked in `TASKS.md`.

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

## Deploy the lab

Start with the [staging walkthrough](docs/workshop.md), including prerequisites,
cost review, and the
[source-level control review](docs/controls.md). Use a new isolated resource group;
the existing reference resources are not deployment targets.

```bash
# Only copy if you do not already have a local lab parameter file.
cp infra/parameters/lab.example.bicepparam infra/parameters/msft-lab.bicepparam
# Fill the placeholders in the ignored msft-lab.bicepparam.
make plan
make check
make deploy
```

`make deploy` orchestrates infrastructure, remote ACR image builds, database bootstrap, workloads,
and smoke checks. `make deploy-sql` (or `make deploy sql`) updates only SQL against
its existing prerequisites. All components use the same inherited parameter
source; set `PARAMS=path/to/environment.bicepparam` to select another environment.
`make deploy-sre-agent` provisions only the agent resource/identities and operator
access, without agent logic, workload connectors, or remediation.

`make what-if` previews the composed infrastructure against an existing owned
resource group; `make what-if COMPONENT=sql` previews a component using recorded
dependency outputs. `make destroy CONFIRM=<exact-resource-group>` removes only the
owned workshop group, including its SQL data.

Health models are an [explicit follow-on milestone](docs/health-model.md), not part
of the initial deployment. HTTPS for private application traffic is also deferred.
See [troubleshooting](docs/troubleshooting.md) for connectivity and identity issues.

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

# AKS inventory health-model lab

A small inventory system for testing [Azure Monitor health models](https://learn.microsoft.com/en-us/azure/azure-monitor/health-models/overview). See [TASKS.md](TASKS.md) for the agreed architecture, delivery plan, and follow-ups.

## Target architecture

This diagram describes the planned solution, not an already deployed environment.
The two APIs and initial SQL infrastructure exist; the remaining deployment work
is tracked in `TASKS.md`.

```mermaid
flowchart TB
    Client["Client / Entra user token"] -->|HTTPS| AFD["Azure Front Door + WAF"]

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

## Services

| Service | Endpoints | Depends on |
| --- | --- | --- |
| Catalog API (`services/catalog`) | `GET /products`, `GET /products/{sku}`, `POST /products`, `PATCH /products/{sku}` | Catalog database |
| Inventory API (`services/inventory`) | `GET /stock`, `GET /stock/{sku}`, `GET /stock/{sku}/adjustments`, `POST /stock/{sku}/adjustments` | Inventory database; Catalog API for adjustments only |

Both services also expose `GET /healthz` (process is up) and `GET /readyz` (the service's own database is reachable), plus OpenAPI docs at `/docs`. Inventory readiness deliberately ignores Catalog, so a Catalog outage blocks stock adjustments (`503`) while stock reads keep working.

On first start, each service creates its tables and seeds five sample SKUs (`SKU-1001` to `SKU-1005`). Set `SEED_SAMPLE_DATA=false` to skip seeding.

### Configuration

| Variable | Service | Purpose |
| --- | --- | --- |
| `SQL_SERVER`, `SQL_DATABASE` | Both | Azure SQL server FQDN and database name. Authentication uses Microsoft Entra: workload identity in AKS, `DefaultAzureCredential` elsewhere. |
| `DATABASE_URL` | Both | SQLAlchemy URL that overrides the Azure SQL settings, e.g. `sqlite:///./catalog.db` for local development. |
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

Build from `services/` so the shared package is in the build context. AKS nodes are `linux/amd64`.

```bash
cd services
docker build --platform linux/amd64 -f catalog/Dockerfile -t <registry>/catalog-api:1.0.0 .
docker build --platform linux/amd64 -f inventory/Dockerfile -t <registry>/inventory-api:1.0.0 .
```

The containers listen on port `8080` and run as a non-root user.

## Deploy Azure SQL

[`infra/sql/main.bicep`](infra/sql/main.bicep) creates:

- A logical SQL server with Microsoft Entra-only authentication. The deploying user is the default admin.
- One database per service (`catalog`, `inventory`).
- One user-assigned managed identity per service, federated to Kubernetes service account `<service>-api` in namespace `inventory`.

The AKS cluster's OIDC issuer URL is a required parameter, and the cluster must have OIDC issuer and workload identity enabled. If the cluster changes, redeploy with the new issuer URL; the identities and databases are unchanged.

```bash
RG=rg-inventory-lab
az group create -n $RG -l eastus2

ISSUER=$(az aks show -g <aks-resource-group> -n <aks-name> --query oidcIssuerProfile.issuerUrl -o tsv)
MY_IP=$(curl -s https://api.ipify.org)

az deployment group create -g $RG -n inventory-sql \
  --template-file infra/sql/main.bicep \
  --parameters aksOidcIssuerUrl=$ISSUER clientIpAddress=$MY_IP

# Create a database user for each workload identity (requires go-sqlcmd: brew install sqlcmd)
bash infra/sql/grant-access.sh $RG inventory-sql

# Values for the Kubernetes manifests
az deployment group show -g $RG -n inventory-sql --query properties.outputs -o json
```

Each identity gets `db_datareader`, `db_datawriter`, and `db_ddladmin` on its own database only. The services create their own tables at startup.

To connect from AKS, label each pod with `azure.workload.identity/use: "true"`, use the `<service>-api` service account annotated with `azure.workload.identity/client-id: <clientId>`, and set `SQL_SERVER` and `SQL_DATABASE`.

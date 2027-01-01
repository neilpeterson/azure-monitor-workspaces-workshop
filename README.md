# AKS inventory health-model lab

A small inventory system for testing [Azure Monitor health models](https://learn.microsoft.com/en-us/azure/azure-monitor/health-models/overview). See [TASKS.md](TASKS.md) for the agreed architecture, delivery plan, and follow-ups.

## Quickstart

Work from the repository root on `staging`. Complete the
[one-time setup](docs/workshop.md#before-deploying): Azure login, required tools,
Python dependencies, and the ignored `infra/parameters/local.bicepparam`.
Keep an existing parameter file; only copy the example when creating a new one.
**No local Docker is required. Azure resources incur charges.**

| Command | What it does |
| --- | --- |
| `make plan` | Show the deployment order; creates nothing. |
| `make check` | Compile Bicep/parameters and run local tests; creates no Azure resources. |
| `make deploy` | Deploy the full lab: infrastructure, images, SQL bootstrap, AKS workloads, and API smoke checks. |
| `make images` | Build both images remotely in ACR and scan them with Trivy; save digests only when both pass. |
| `make bootstrap` | Initialize both SQL databases and grant workload-identity access using the configured SQL administrator. |
| `make apps` | Deploy the previously scanned images and private gateway to AKS; wait for readiness. |
| `make smoke` | Test the public API: read stock, add one unit, and remove it to restore the quantity. |
| `make deploy sql` | Update just SQL; other components are not redeployed. |

For a new lab, run `make check` followed by `make deploy`. The separate
`images`, `bootstrap`, `apps`, and `smoke` commands are for resuming or updating
an existing deployment; you do not need to run them again after a successful
`make deploy`. Image builds require committed source changes.

All commands use the same inherited parameter file. Select a different one with
`PARAMS=path/to/environment.bicepparam`. Use `make what-if COMPONENT=sql` to preview
a component update. See the [walkthrough](docs/workshop.md) for other components,
costs, and cleanup, and [troubleshooting](docs/troubleshooting.md) for failures.
Health models, private HTTP-to-HTTPS migration, and API caller authentication
remain follow-ups; SRE Agent is deployed without workload integrations.

### Optional public IP allocation tags

Set `config.network.publicIpTag` in the ignored local parameter file to an
approved allocation tag; an empty string (the default) disables tagging, **not
outbound access**. Set `publicIpTagAllowedLocations` to the regions approved for
that tag. The provided example lists `centralus`, `eastus`, and `eastus2`.
The launcher rejects other lab regions when tagging is enabled: the public IP,
NAT gateway/VNet, and AKS load balancer must be colocated, not independently moved.

Tagging uses Azure public IP `properties.ipTags` with `ipTagType: FirstPartyUsage`,
not ordinary resource tags or NSG allow rules. It covers the build/APIM NAT IP
and an explicit AKS outbound IP; Azure-managed service endpoints such as Front
Door and the AKS control plane are not customer-owned public IP resources.
Allocation still requires subscription authorization and regional capacity.

For an existing lab, preview `make what-if COMPONENT=network` and
`make what-if COMPONENT=aks` before deployment. Enabling/changing the tag allocates
new egress addresses and can interrupt outbound connections. Incremental deployment
does not delete superseded public IP resources: after validating the new paths,
review and remove only detached, lab-owned old IPs. Do not assume the old IPs have
been retagged. Disabling tagging also changes the egress configuration.

Removing the NAT/public IP without replacement breaks private ACR builds'
downloads and APIM's external platform dependencies. Removing AKS egress also
affects cluster operations, identity-token acquisition, and telemetry. An approved
shared NAT/firewall and routing would be needed instead; simply deleting the IP
is not a supported no-egress deployment mode. The private application gateway
does not need a public IP, and Front Door/APIM remain public entry points.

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

Replace the hostname placeholder with your endpoint, or use the discovery command
below. No bearer token or API key is needed:

```bash
API_URL="https://<FRONT_DOOR_HOSTNAME>"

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

For another deployment, discover its URL instead of using the lab URL above:

```bash
API_URL="$(az deployment group show \
  --subscription '<SUBSCRIPTION_ID>' \
  --resource-group '<RESOURCE_GROUP>' \
  --name workshop-afd \
  --query properties.outputs.result.value.endpointUrl --output tsv)"
```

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

# Resource inventory (masked)

Resource types and counts last verified: **2026-12-31**, using Azure CLI,
Kubernetes, Bicep, and the supplied portal screenshot. All environment-specific
names, IDs, hostnames, and generated suffixes are intentionally replaced with
placeholders. Resolve actual values locally; never paste them into tracked files.

| Scope | Placeholder |
| --- | --- |
| Subscription | `<SUBSCRIPTION_ID>` |
| Lab resource group | `<LAB_RESOURCE_GROUP>` |
| Regional resources | `<AZURE_REGION>` |
| Global resources | Front Door, WAF, private DNS zones/links, smart detector alert |

The verified lab group returned **35 resources**, including children such as the
Front Door endpoint, ACR build pool, DNS links, and SQL `master` database omitted
from the screenshot's main list. This count excludes some nested settings and
role assignments described below. Deployment-history entries are not additional
running services.

Optional IP-tagging configuration is now available in source but is **not part
of the live verification above**. It allocates a tagged replacement NAT IP plus
an explicit tagged AKS outbound IP in the lab group, with a control-plane
Network Contributor assignment scoped to that IP. Tag values stay in ignored
local parameters; both IPs use `FirstPartyUsage` and the lab's approved region.
Superseded IPs are not automatically deleted by incremental deployments.

Premium v2 networking is also a **source change awaiting fresh live validation**;
the historical count above describes Developer mode. `config.apim.skuName` selects
Developer/external VNet or PremiumV2/internal VNet when private networking is enabled. Premium v2 adds an APIM subnet
delegation and a Front Door-managed private endpoint connection to APIM's Gateway.
The managed endpoint is not a new customer-owned NIC/public IP in the lab group.
`make deploy` handles approval and public-network-access lockdown; the exact FDID
policy remains in both modes. No extra lab-VNet private DNS zone is needed for
Front Door's managed Private Link connection.

## Optional public networking

`config.network.privateNetworkingEnabled: false` selects the simpler public
topology for a **new** resource group. Its resources have **not been verified in
Azure**; the count/date above remain historical private-mode evidence.

| Area | Difference from the private inventory below |
| --- | --- |
| APIM | Developer, `virtualNetworkType: None`, public HTTPS, same FDID policy. No APIM subnet or NSG; a forged matching header can bypass Front Door. |
| AKS gateway | Fixed Standard public IP in the lab group; source `/32` rules admit only APIM's dedicated public IPs. HTTP remains a lab-only exception. |
| AKS outbound | Fixed Standard public IP in the lab group, used by the SQL firewall. Control-plane Network Contributor assignments are scoped to the two public IPs. |
| SQL | No private endpoint, NIC, or private DNS. Public firewall admits only developer and AKS outbound IPs; Entra-only authentication and TLS remain. |
| ACR | Premium authenticated public registry, no anonymous/admin access. No IP restriction, private endpoint/NIC, or dedicated build pool; hosted ACR Tasks build both images. |
| Custom network | No shared application VNet, four custom subnets, associated NSGs, NAT gateway/IP, or private DNS zones/links. AKS still manages its underlying network. |
| Other resources | Front Door/WAF, monitoring, identities, two databases, health model/test, and SRE Agent remain. |

The `workshop-network` deployment records empty private-resource IDs and the
selected mode; it creates no network resources in public mode. A resource-group
tag records the mode so the launcher rejects in-place conversions. Changing a
condition in incremental Bicep does not delete old resources; use a fresh group.

## Lab resource group

Names are placeholders; paths separated by `/` identify parent/child relationships.
Platform-created resources are identified explicitly and are not necessarily
declared directly in Bicep. The table below describes private networking.

| Resource name (masked) | Type | Purpose / owner |
| --- | --- | --- |
| `<APIM_NAME>` | API Management | Developer/external VNet or Premium v2/internal VNet gateway; forwards Front Door traffic to private AKS ingress. |
| `<FRONT_DOOR_PROFILE>` | Front Door profile | Premium public HTTPS entry point. |
| `<FRONT_DOOR_PROFILE>/<FRONT_DOOR_ENDPOINT>` | Front Door endpoint | Azure-provided public hostname. |
| `<WAF_POLICY>` | Front Door WAF policy | Managed request/bot rules in prevention mode. |
| `<AKS_CLUSTER>` | Kubernetes service | Hosts both APIs and managed Gateway API ingress. |
| `<ACR_NAME>` | Container registry | Premium private registry for the two scanned application images. |
| `<ACR_NAME>/build` | ACR agent pool | VNet-connected S1 build compute; scaled to zero when idle. |
| `<SQL_SERVER>` | SQL server | Entra-only logical server; encrypted connections and developer-only public exception. |
| `<SQL_SERVER>/catalog` | SQL database | Catalog products and service-specific data permissions. |
| `<SQL_SERVER>/inventory` | SQL database | Stock levels and adjustment history. |
| `<SQL_SERVER>/master` | SQL database | Azure-created system database, not a third application database. |
| `<SRE_AGENT>` | Azure SRE Agent | Resource-only deployment; no workload connectors or remediation permissions. |
| `<APPLICATION_INSIGHTS>` | Application Insights | Request/dependency telemetry for the APIs and APIM. |
| `<LOG_ANALYTICS_WORKSPACE>` | Log Analytics workspace | Application Insights, container, and resource diagnostic logs. |
| `<CONTAINER_DATA_COLLECTION_RULE>` | Data collection rule | Routes Container Insights data to the workspace. |
| `Failure Anomalies - <APPLICATION_INSIGHTS>` | Smart detector alert rule | Platform-created failure-anomaly detection. |
| `<AKS_CONTROL_PLANE_IDENTITY>` | Managed identity | AKS access to its subnet and kubelet identity. |
| `<AKS_KUBELET_IDENTITY>` | Managed identity | Node image pulls from ACR. |
| `<CATALOG_IDENTITY>` | Managed identity | Catalog workload's SQL access and telemetry publishing. |
| `<INVENTORY_IDENTITY>` | Managed identity | Inventory workload's SQL access and telemetry publishing. |
| `<SRE_AGENT_IDENTITY>` | Managed identity | SRE Agent's configured action identity. |
| `<VNET_NAME>` | Virtual network | Connects APIM, AKS, private endpoints, and build compute. |
| `<AKS_NSG>` | Network security group | Restricts application ingress to APIM and required load-balancer probes. |
| `<APIM_NSG>` | Network security group | Developer: Front Door-only gateway ingress and classic dependencies. Premium v2: default private VNet/probe ingress and scoped backend/platform egress. |
| `<BUILD_NSG>` | Network security group | Build subnet isolation and required outbound access. |
| `<BUILD_NAT_GATEWAY>` | NAT gateway | Explicit outbound access shared by build and APIM subnets. |
| `<BUILD_PUBLIC_IP>` | Public IP | NAT egress address; not an application ingress endpoint. |
| `<ACR_PRIVATE_ENDPOINT>` | Private endpoint | Private registry access for AKS and build compute. |
| `<SQL_PRIVATE_ENDPOINT>` | Private endpoint | Private SQL access for both workloads. |
| `<ACR_PRIVATE_ENDPOINT_NIC>` | Network interface | Azure-created ACR private-endpoint NIC. |
| `<SQL_PRIVATE_ENDPOINT_NIC>` | Network interface | Azure-created SQL private-endpoint NIC. |
| `privatelink.azurecr.io` | Private DNS zone | Standard registry private DNS zone, not an environment-specific hostname. |
| `privatelink.database.windows.net` | Private DNS zone | Standard SQL private DNS zone. |
| `privatelink.azurecr.io/<VNET_LINK>` | Private DNS VNet link | Links registry private DNS to the lab VNet. |
| `privatelink.database.windows.net/<VNET_LINK>` | Private DNS VNet link | Links SQL private DNS to the lab VNet. |

## Nested configuration and access

These are part of the deployment even when the portal resource list omits them.
Desired settings are defined in [infra/](../infra/); inventory refreshes must also
review child resources, extension resources, and platform-generated settings.

| Parent | Children / configuration |
| --- | --- |
| VNet | `aks`, `apim`, `private-endpoints`, and `acr-build` subnets; NSG and NAT associations; Premium v2 delegates `apim` to `Microsoft.ApiManagement/service`. Address ranges come from local parameters. |
| Front Door | `apim` origin group and origin; `inventory` endpoint route; `inventory-waf` security-policy association; Premium v2 origin uses a shared Private Link resource targeting APIM Gateway. |
| APIM | `inventory` API and four imported operations; `edge-health` API and `probe` operation; global/per-API policies; `azuremonitor` and `applicationinsights` loggers/diagnostics; Premium v2 adds an approved Front Door private endpoint connection. |
| ACR | `catalog-api` and `inventory-api` repositories, commit tags, scanned immutable digests, build-run history, developer-IP network rule. Images/history are data-plane artifacts, not separate ARM resources. |
| AKS | `system` agent pool, OIDC/workload identity, Gateway API/app routing, Container Insights, platform add-ons, authorized developer IP; `ContainerInsightsExtension` DCR association. |
| SQL | Entra administrator, `DeveloperOnly` firewall rule, `default` Proxy connection policy, server auditing, `current` transparent-data-encryption settings on both application databases. |
| SQL databases | Bootstrap creates schemas, seed data, contained workload users, and object-scoped DML grants; runtime identities do not initialize schemas. |
| Workload identities | `aks-catalog-api` and `aks-inventory-api` federated credentials map to corresponding `inventory` namespace service accounts. Actual identity names and IDs stay local. |
| Private endpoints / DNS | `default` DNS zone groups, private-link connections, and generated private DNS records. |
| Diagnostics | `workspace` settings on VNet, ACR, AKS, Front Door, APIM, and both application databases. |
| Role assignments | Developer ACR push/tasks access; kubelet ACR pull; control-plane subnet Network Contributor and kubelet Managed Identity Operator; AKS operator cluster-user/admin access; APIM and both APIs' telemetry-publisher access; SRE Agent operator access. |
| Embedded identities | APIM and SRE Agent also have system-assigned identities; these are not separate user-assigned identity rows. |

## Kubernetes resources

Application resources live in namespace **`inventory`**, with restricted Pod
Security. Names below are generic names defined by the renderer, not private
environment identifiers. The renderer is
[scripts/runtime_manifests.py](../scripts/runtime_manifests.py).
Pod/ReplicaSet names and counts change with rollouts or autoscaling.

| Resources | Names / purpose |
| --- | --- |
| API Deployments | `catalog-api`, `inventory-api`; two ready pods each at verification time. |
| API Services | `catalog-api`, `inventory-api`; internal ClusterIP services on port 8080. |
| Workload ServiceAccounts | `catalog-api`, `inventory-api`; distinct federated SQL identities. |
| App ConfigMaps | `catalog-api`, `inventory-api`; database/telemetry settings. |
| PodDisruptionBudgets | `catalog-api`, `inventory-api`; preserve at least one replica. |
| Gateway configuration | `gateway-options` ConfigMap, `inventory-gateway` Gateway, `inventory` HTTPRoute. |
| Managed gateway resources | `inventory-gateway-approuting-istio` Deployment, Service, ServiceAccount, HPA, and PodDisruptionBudget; two ready gateway pods at verification time. |
| NetworkPolicies | `default-deny`, `catalog-api-ingress`, `catalog-api-egress`, `inventory-api-ingress`, `inventory-api-egress`, `gateway-ingress`, `gateway-egress`. |
| Platform objects in the namespace | `default` ServiceAccount; `kube-root-ca.crt`, `istio-ca-root-cert`, and `istio-ca-crl` ConfigMaps. |
| Platform namespaces | AKS-managed DNS/Cilium, policy, monitoring, and app-routing/Istio controllers also run outside `inventory`; these are not extra application tiers. |

## Not deployed

- A separate Azure Monitor workspace for managed Prometheus or Grafana.
- Custom domains and application TLS certificates.
- API caller-authentication app registrations.
- SRE workload connectors, agent logic, or automated remediation.

### Health-model resources (source-defined, pending live inventory refresh)

`make deploy` adds the following after successful application smoke checks.
`make deploy-health-model PARAMS=infra/parameters/local.bicepparam ENABLE_HEALTH_MODEL=1`
updates them independently using the same parameter file and deployment outputs:

| Resource / configuration | Purpose |
| --- | --- |
| `<HEALTH_MODEL>` (`Microsoft.CloudHealth/healthmodels`) | Operation-aware workload health with a system-assigned identity. |
| Model children | One authentication setting, ten entities including the root, thirteen relationships, twenty-two paid metric/log signals and four free Resource Health signals with default settings. |
| Six role assignments | Reader on Front Door, APIM, AKS and each SQL database; Monitoring Reader on the existing workspace. |
| `<HEALTH_MODEL>-stock-read` (`Microsoft.Insights/webtests`) | Standard HTTPS GET test through Front Door, linked to existing Application Insights; three test locations, every five minutes per location. |
| Data annotations | Deployment, fault-configuration and reset events on model entities; these are data, not additional resources. |

The read test can be disabled through shared configuration; the resource remains
with `Enabled=false` and its two model signals are omitted. Removing the
component-only opt-in flag does not delete resources or exclude the model from
full deployment. See
[health-model cost and cleanup guidance](health-model.md). No new workspace,
Prometheus pipeline, action group, or scheduled write-test runner is added.
This section does not change the historical live resource count above.

**Cost/cleanup:** the idle ACR pool does not eliminate registry, NAT/public-IP,
AKS node/disk, APIM, Front Door/WAF, SQL, monitoring, or SRE costs. Follow the
[workshop cleanup instructions](workshop.md); verify deletion and review
retained/soft-deleted resources afterward.

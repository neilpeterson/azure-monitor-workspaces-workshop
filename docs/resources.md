# Deployed resource inventory

Last verified: **2026-12-31**, using Azure CLI, Kubernetes, the Bicep modules, and
the supplied portal screenshot. This is a snapshot of the `msft-lab` environment,
not a guarantee that every future deployment has the same generated names.

| Scope | Value |
| --- | --- |
| Subscription | `65ae371b-6c46-4e36-8a7b-93efb1f2c2bd` |
| Lab resource group | `rg-azure-monitor-health-model-poc-msft-lab` |
| AKS-managed resource group | `rg-aks-health-model-msft-lab-nodes` |
| Regional resources | Central US |
| Global resources | Front Door, WAF, private DNS zones/links, smart detector alert |

The lab group returned **35 resources**, including children such as the Front
Door endpoint, ACR build pool, DNS links, and SQL `master` database that are not
shown as separate rows in the screenshot. The node group returned **7 resources**.
Neither count includes every nested setting, role assignment, or VMSS instance
resource; those are described separately below. Deployment-history entries are
not additional running services.

## Lab resource group

Names below are relative to their parent where separated by `/`. Platform-created
resources are identified explicitly; do not assume every observed resource is
declared directly in Bicep.

| Resource name | Type | Purpose / owner |
| --- | --- | --- |
| `apim-health-model-msft-lab-zahxd6r6yqqzq` | API Management | Developer-tier gateway in the APIM subnet; accepts Front Door traffic and forwards to private AKS ingress. |
| `afd-health-model-msft-lab` | Front Door profile | Premium public HTTPS entry point. |
| `afd-health-model-msft-lab/afd-health-model-msft-lab-zahxd6r6yqqzq` | Front Door endpoint | Azure-provided public hostname. |
| `wafhealthmodelmsftlab` | Front Door WAF policy | Managed request/bot rules in prevention mode. |
| `aks-health-model-msft-lab` | Kubernetes service | Hosts both APIs and managed Gateway API ingress. |
| `acrhealthmodelmsftlabzahxd6r6yqqzq` | Container registry | Premium private registry for the two scanned application images. |
| `acrhealthmodelmsftlabzahxd6r6yqqzq/build` | ACR agent pool | VNet-connected S1 build compute; scaled to zero when idle. |
| `sql-health-model-msft-lab-zahxd6r6yqqzq` | SQL server | Entra-only logical server; encrypted connections and developer-only public exception. |
| `sql-health-model-msft-lab-zahxd6r6yqqzq/catalog` | SQL database | Catalog products and service-specific data permissions. |
| `sql-health-model-msft-lab-zahxd6r6yqqzq/inventory` | SQL database | Stock levels and adjustment history. |
| `sql-health-model-msft-lab-zahxd6r6yqqzq/master` | SQL database | Azure-created system database, not a third application database. |
| `sre-health-model-msft-lab` | Azure SRE Agent | Resource-only deployment; no workload connectors or remediation permissions. |
| `appi-health-model-msft-lab` | Application Insights | Request/dependency telemetry for the APIs and APIM. |
| `log-health-model-msft-lab` | Log Analytics workspace | Application Insights, container, and resource diagnostic logs. |
| `dcr-aks-health-model-msft-lab-containers` | Data collection rule | Routes Container Insights data to the workspace. |
| `Failure Anomalies - appi-health-model-msft-lab` | Smart detector alert rule | Platform-created Application Insights failure-anomaly detection. |
| `id-aks-health-model-msft-lab-control-plane` | Managed identity | AKS control-plane access to its subnet and kubelet identity. |
| `id-aks-health-model-msft-lab-kubelet` | Managed identity | Node image pulls from ACR. |
| `id-health-model-msft-lab-catalog` | Managed identity | Catalog workload's SQL access and telemetry publishing. |
| `id-health-model-msft-lab-inventory` | Managed identity | Inventory workload's SQL access and telemetry publishing. |
| `sre-health-model-msft-lab-identity` | Managed identity | SRE Agent's configured action identity. |
| `vnet-health-model-msft-lab` | Virtual network | Connects APIM, AKS, private endpoints, and build compute. |
| `nsg-health-model-msft-lab-aks` | Network security group | Restricts application ingress to APIM and required load-balancer probes. |
| `nsg-health-model-msft-lab-apim` | Network security group | Front Door-only gateway ingress plus APIM platform dependencies. |
| `nsg-health-model-msft-lab-build` | Network security group | Build subnet isolation and required outbound access. |
| `nat-health-model-msft-lab-build` | NAT gateway | Explicit outbound access shared by build and APIM subnets. |
| `pip-health-model-msft-lab-build` | Public IP | NAT egress address; not an application ingress endpoint. |
| `pe-acrhealthmodelmsftlabzahxd6r6yqqzq` | Private endpoint | Private registry access for AKS and build compute. |
| `pe-sql-health-model-msft-lab-zahxd6r6yqqzq` | Private endpoint | Private SQL access for both workloads. |
| `pe-acrhealthmodelmsftlabzahxd6r6yqqzq.nic.44d2b9fe-0255-4a85-9159-ba38ed2a0e8c` | Network interface | Azure-created ACR private-endpoint NIC. |
| `pe-sql-health-model-msft-lab-zahxd6r6yqqzq.nic.76647b94-8027-4d52-92fc-12f952a096dd` | Network interface | Azure-created SQL private-endpoint NIC. |
| `privatelink.azurecr.io` | Private DNS zone | Resolves registry private endpoint addresses. |
| `privatelink.database.windows.net` | Private DNS zone | Resolves the SQL private endpoint address. |
| `privatelink.azurecr.io/link-health-model-msft-lab` | Private DNS VNet link | Links registry private DNS to the lab VNet. |
| `privatelink.database.windows.net/link-health-model-msft-lab` | Private DNS VNet link | Links SQL private DNS to the lab VNet. |

## AKS-managed resource group

AKS owns these resources. Change their desired configuration through AKS/Bicep
or Kubernetes, not by editing generated load balancers, identities, or NSGs.
Generated names can change during recreation or upgrades.

| Resource name | Type | Purpose |
| --- | --- | --- |
| `aks-system-42083054-vmss` | Virtual machine scale set | `system` node pool: two `Standard_D4s_v5` nodes at verification time. |
| `kubernetes` | Load balancer | AKS outbound connectivity; not public application ingress. |
| `kubernetes-internal` | Load balancer | Private application gateway at `10.42.0.20`; APIM-only source range. |
| `aks-agentpool-22377007-nsg` | Network security group | AKS-generated node/load-balancer rules. |
| `1b09ad99-24ed-4247-8b1d-f2afbdc019c1` | Public IP | AKS outbound load-balancer IP; nodes have no individual public IPs. |
| `webapprouting-aks-health-model-msft-lab` | Managed identity | Managed application-routing add-on. |
| `azurepolicy-aks-health-model-msft-lab` | Managed identity | Observed enabled Azure Policy add-on; not explicitly enabled by this repository's AKS template. |

The VMSS also owns two VM instances (`0`, `1`), their network interfaces, and
managed OS disks. They are not separate rows in the generic group listing:

| Instance | Managed OS disk name |
| --- | --- |
| `aks-system-42083054-vmss_0` | `aks-system-42083054-aks-system-42083054-vOS__1_538b1ac92b774827aaab341480202dfc` |
| `aks-system-42083054-vmss_1` | `aks-system-42083054-aks-system-42083054-vOS__1_e620b74ae3ac4beb846fa95befda64b3` |

Both instance NICs are named `aks-system-42083054-vmss`, under distinct VMSS child
paths: `virtualMachines/0/networkInterfaces/aks-system-42083054-vmss` and
`virtualMachines/1/networkInterfaces/aks-system-42083054-vmss`.

## Nested configuration and access

These are part of the deployment even when the portal resource list omits them.
Names and desired settings are defined in [infra/](../infra/); inventory refreshes
must also review children, extension resources, and platform-generated settings.

| Parent | Children / configuration |
| --- | --- |
| VNet | `aks` (`10.42.0.0/22`), `apim` (`10.42.4.0/24`), `private-endpoints` (`10.42.5.0/24`), `acr-build` (`10.42.6.0/24`) subnets; NSG and NAT associations. |
| Front Door | `apim` origin group and origin; `inventory` endpoint route; `inventory-waf` security-policy association. |
| APIM | `inventory` API and its four imported operations; `edge-health` API and `probe` operation; global/per-API policies; `azuremonitor` and `applicationinsights` loggers/diagnostics. |
| ACR | `catalog-api` and `inventory-api` repositories, commit tags, scanned immutable digests, build-run history, developer-IP network rule. Images/history are data-plane artifacts, not separate ARM resources. |
| AKS | `system` agent pool, OIDC/workload identity, Gateway API/app routing, Container Insights, platform add-ons, authorized developer IP; `ContainerInsightsExtension` DCR association. |
| SQL | Entra administrator, `DeveloperOnly` firewall rule, `default` Proxy connection policy, server auditing, `current` transparent-data-encryption settings on both application databases. |
| SQL databases | Bootstrap creates schemas, seed data, contained workload users, and object-scoped DML grants; runtime identities do not initialize schemas. |
| Workload identities | `aks-catalog-api` and `aks-inventory-api` federated credentials map to the corresponding `inventory` namespace service accounts. |
| Private endpoints / DNS | `default` DNS zone groups, private-link connections, and generated private DNS records. |
| Diagnostics | `workspace` settings on VNet, ACR, AKS, Front Door, APIM, and both application databases. |
| Role assignments | Developer ACR push/tasks access; kubelet ACR pull; control-plane subnet Network Contributor and kubelet Managed Identity Operator; AKS operator cluster-user/admin access; APIM and both APIs' telemetry-publisher access; SRE Agent operator access. |
| Embedded identities | APIM and SRE Agent also have system-assigned identities; these are not separate user-assigned identity rows. |

## Kubernetes resources

Application resources live in namespace **`inventory`**, with restricted Pod
Security. The renderer is [scripts/runtime_manifests.py](../scripts/runtime_manifests.py).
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
| Platform namespaces | AKS-managed DNS/Cilium, policy, monitoring, and app-routing/Istio controllers also run outside `inventory`; these are managed add-ons, not extra application tiers. |

## Not deployed

- Azure Monitor health model and its entities/signals: deferred follow-up.
- A separate Azure Monitor workspace for managed Prometheus or Grafana.
- Custom domains, application TLS certificates, and AFD-to-APIM Private Link.
- API caller-authentication app registrations.
- SRE workload connectors, agent logic, or automated remediation.

## Keeping this inventory current

Update this file in the same change as infrastructure, runtime-manifest, or
deployment changes. After applying a change, rerun the read-only checks below,
reconcile added/removed resources and purposes, and update the verification date.
If Azure access is unavailable, label changes as planned/unverified rather than
presenting source declarations as deployed resources. This is a maintained
inventory, not an automatic background synchronization service.

```bash
SUBSCRIPTION_ID="65ae371b-6c46-4e36-8a7b-93efb1f2c2bd"
RESOURCE_GROUP="rg-azure-monitor-health-model-poc-msft-lab"
CLUSTER_NAME="aks-health-model-msft-lab"

NODE_RESOURCE_GROUP="$(az aks show --subscription "$SUBSCRIPTION_ID" \
  --resource-group "$RESOURCE_GROUP" --name "$CLUSTER_NAME" \
  --query nodeResourceGroup --output tsv)"

for group in "$RESOURCE_GROUP" "$NODE_RESOURCE_GROUP"; do
  printf '\nResource group: %s\n' "$group"
  az resource list --subscription "$SUBSCRIPTION_ID" --resource-group "$group" \
    --query 'sort_by([], &type)[].{Name:name,Type:type,Location:location}' \
    --output table
done

# Generic resource lists do not include every child or extension resource.
az vmss list --subscription "$SUBSCRIPTION_ID" \
  --resource-group "$NODE_RESOURCE_GROUP" --query '[].name' --output tsv
# Use the current scale-set name from the preceding command.
az vmss list-instances --subscription "$SUBSCRIPTION_ID" \
  --resource-group "$NODE_RESOURCE_GROUP" --name aks-system-42083054-vmss \
  --query '[].{Name:name,OSDisk:storageProfile.osDisk.managedDisk.id}' --output table
az vmss nic list --subscription "$SUBSCRIPTION_ID" \
  --resource-group "$NODE_RESOURCE_GROUP" --vmss-name aks-system-42083054-vmss \
  --query '[].{Name:name,Id:id}' --output table
az network vnet subnet list --subscription "$SUBSCRIPTION_ID" \
  --resource-group "$RESOURCE_GROUP" --vnet-name vnet-health-model-msft-lab \
  --query '[].{Name:name,Prefix:addressPrefix}' --output table
```

After `make apps`, inspect Kubernetes using its dedicated kubeconfig, not your
shared default context:

```bash
LAB_KUBECONFIG=".lab/dbc6501e-ce60-58cd-b0c9-3a071d7c7597/kubeconfig"
kubectl --kubeconfig "$LAB_KUBECONFIG" --context "$CLUSTER_NAME" \
  --namespace inventory get \
  deployments,pods,services,serviceaccounts,configmaps,networkpolicies,poddisruptionbudgets,gateways,httproutes,horizontalpodautoscalers
```

The `.lab/<environment-id>` path above is specific to this subscription/resource
group. Keep kubeconfigs, lab parameters, credentials, and exported sensitive
configuration out of Git. Review nested resources using the relevant `az` service
commands or portal child blades as well as the Bicep source; a screenshot or
`az resource list` alone is not a complete child-resource inventory.

**Cost/cleanup:** the idle ACR pool does not eliminate registry, NAT/public-IP,
AKS node/disk, APIM, Front Door/WAF, SQL, monitoring, or SRE costs. Follow the
[workshop cleanup instructions](workshop.md); deleting the owned lab group also
triggers AKS cleanup of its managed node group. Verify both groups are removed
and review retained/soft-deleted resources afterward.

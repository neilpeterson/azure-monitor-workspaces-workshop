# AKS API health-model lab

## Goal

Build a minimal two-tier API on AKS to test [Azure Monitor health models](https://learn.microsoft.com/en-us/azure/azure-monitor/health-models/overview). Keep the app's business logic simple so the lab can focus on telemetry and how dependency health rolls up.

## Request path

`Azure Front Door -> Azure API Management (APIM) -> AKS API tier -> AKS backend tier -> Azure managed datastore`

- Run the two AKS tiers in separate pods, with a distinct container image for each tier.
- The API tier calls the backend tier; the backend tier calls the managed datastore.
- The API operation and datastore are open decisions. Redis and SQL are candidates.

## Existing Azure resources

| Component | Resource ID |
| --- | --- |
| Azure Front Door | `/subscriptions/65ae371b-6c46-4e36-8a7b-93efb1f2c2bd/resourceGroups/rg-sc-api-gateway-msft-lab/providers/Microsoft.Cdn/profiles/afd-api-gateway-msft-lab` |
| Azure API Management | `/subscriptions/65ae371b-6c46-4e36-8a7b-93efb1f2c2bd/resourceGroups/rg-sc-api-gateway-msft-lab/providers/Microsoft.ApiManagement/service/apim-api-gateway-msft-lab` |
| Azure Kubernetes Service | `/subscriptions/65ae371b-6c46-4e36-8a7b-93efb1f2c2bd/resourceGroups/rg-prometheus-lab-001-msft/providers/Microsoft.ContainerService/managedClusters/aks-prometheus-lab-001-msft` |Create tLe
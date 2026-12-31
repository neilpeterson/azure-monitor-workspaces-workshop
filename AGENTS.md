# AKS API health-model lab

## Goal

Build a minimal two-tier API on AKS to test [Azure Monitor health models](https://learn.microsoft.com/en-us/azure/azure-monitor/health-models/overview). Keep the app's business logic simple so the lab can focus on telemetry and how dependency health rolls up.

## Request path

`Azure Front Door -> Azure API Management (APIM) -> AKS API tier -> AKS backend tier -> Azure managed datastore`

- Run the two AKS tiers in separate pods, with a distinct container image for each tier.
- The API tier calls the backend tier; the backend tier calls the managed datastore.
- Inventory reads use its own Azure SQL database. Stock adjustments also call
  Catalog, which uses a separate Azure SQL database. Preserve partial failures.
- The approved architecture and outstanding validation are tracked in `TASKS.md`.
- Use APIM Developer with external VNet injection. AFD reaches APIM over HTTPS;
  enforce both the `AzureFrontDoor.Backend` NSG restriction and global FDID policy.
- The internal AKS application-routing Gateway API uses HTTP for this lab.
  HTTPS is explicitly deferred. SQL connections remain encrypted.
- Deploy only a new isolated environment, never the reference resources below.
- Use inherited Bicep parameters; keep `msft-lab.bicepparam` and `.lab/` ignored.
- Work on feature branches and merge into `staging` for user testing, not `main`.
- Do not claim SFI certification from static checks or mark live checks complete
  without deploying and observing their results.
- When deployment resources or commands change, update the README quickstart and
  `docs/resources.md` in the same change. Include AKS-managed resources and nested
  configuration; refresh the inventory's verification date only after live checks.

## Existing Azure resources

| Component | Resource ID |
| --- | --- |
| Azure Front Door | `/subscriptions/65ae371b-6c46-4e36-8a7b-93efb1f2c2bd/resourceGroups/rg-sc-api-gateway-msft-lab/providers/Microsoft.Cdn/profiles/afd-api-gateway-msft-lab` |
| Azure API Management | `/subscriptions/65ae371b-6c46-4e36-8a7b-93efb1f2c2bd/resourceGroups/rg-sc-api-gateway-msft-lab/providers/Microsoft.ApiManagement/service/apim-api-gateway-msft-lab` |
| Azure Kubernetes Service | `/subscriptions/65ae371b-6c46-4e36-8a7b-93efb1f2c2bd/resourceGroups/rg-prometheus-lab-001-msft/providers/Microsoft.ContainerService/managedClusters/aks-prometheus-lab-001-msft` |
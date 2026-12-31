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
- Deploy only a new isolated environment, never existing shared resources.
- Use inherited Bicep parameters; keep `local.bicepparam` and `.lab/` ignored.
- Work on feature branches and merge into `staging` for user testing, not `main`.
- Do not claim SFI certification from static checks or mark live checks complete
  without deploying and observing their results.
- When deployment resources or commands change, update the README quickstart and
  `docs/resources.md` in the same change. Cover the lab resource group, nested
  configuration, and workloads, but omit the AKS-managed resource group.
  Refresh the inventory's verification date only after live checks.
- Use placeholders in tracked documentation and examples. Never commit actual
  resource names, endpoint hostnames, subscription/tenant/object/client IDs,
  personal names/emails, developer IPs, or generated environment identifiers.
  Public Azure API namespaces, built-in role IDs, package names, and documentation
  URLs are technical constants, not private deployment identifiers.

## Protected shared resources

Keep exclusions in the ignored local parameter file:
`config.deployment.protectedResourceGroupNames` and
`config.deployment.protectedClusterNames`. Do not put actual shared-resource names
in tracked code, tests, or documentation. Keep ownership and kubeconfig checks
enabled independently of these environment-specific exclusions.
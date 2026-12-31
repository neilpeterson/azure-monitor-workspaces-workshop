// Azure SQL for the inventory lab: one logical server, one database per API, and one
// workload identity per API that AKS pods use to sign in with Microsoft Entra (no passwords).
targetScope = 'resourceGroup'

@description('Azure region for all resources.')
param location string = resourceGroup().location

@description('Short prefix used in resource names.')
param namePrefix string = 'inventory-lab'

@description('Logical SQL server name. Must be globally unique.')
param sqlServerName string = 'sql-${namePrefix}-${uniqueString(resourceGroup().id)}'

@description('Display name of the Microsoft Entra principal that administers the SQL server. Defaults to the deploying user.')
param sqlAdminLogin string = deployer().userPrincipalName

@description('Object ID of the Microsoft Entra SQL administrator. Defaults to the deploying user.')
param sqlAdminObjectId string = deployer().objectId

@allowed(['User', 'Group', 'Application'])
param sqlAdminPrincipalType string = 'User'

@description('OIDC issuer URL of the AKS cluster (az aks show --query oidcIssuerProfile.issuerUrl).')
param aksOidcIssuerUrl string

@description('Kubernetes namespace that the API service accounts live in.')
param kubernetesNamespace string = 'inventory'

@description('APIs that get their own database and workload identity. Each uses service account <name>-api.')
param services array = ['catalog', 'inventory']

@description('Database SKU. Basic avoids serverless auto-pause, which would add noise to health signals.')
param databaseSku object = {
  name: 'Basic'
  tier: 'Basic'
}

@description('Allow connections from Azure services (needed for AKS egress without a private endpoint).')
param allowAzureServices bool = true

@description('Optional public IP allowed through the firewall, e.g. to run grant-access.sh from your machine.')
param clientIpAddress string = ''

resource sqlServer 'Microsoft.Sql/servers@2023-08-01-preview' = {
  name: sqlServerName
  location: location
  properties: {
    minimalTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled'
    administrators: {
      administratorType: 'ActiveDirectory'
      azureADOnlyAuthentication: true
      login: sqlAdminLogin
      sid: sqlAdminObjectId
      principalType: sqlAdminPrincipalType
      tenantId: tenant().tenantId
    }
  }
}

resource allowAzure 'Microsoft.Sql/servers/firewallRules@2023-08-01-preview' = if (allowAzureServices) {
  parent: sqlServer
  name: 'AllowAllWindowsAzureIps'
  properties: {
    startIpAddress: '0.0.0.0'
    endIpAddress: '0.0.0.0'
  }
}

resource allowClient 'Microsoft.Sql/servers/firewallRules@2023-08-01-preview' = if (!empty(clientIpAddress)) {
  parent: sqlServer
  name: 'AllowClientIp'
  properties: {
    startIpAddress: clientIpAddress
    endIpAddress: clientIpAddress
  }
}

resource databases 'Microsoft.Sql/servers/databases@2023-08-01-preview' = [
  for service in services: {
    parent: sqlServer
    name: service
    location: location
    sku: databaseSku
  }
]

resource identities 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = [
  for service in services: {
    name: 'id-${namePrefix}-${service}'
    location: location
  }
]

resource federatedCredentials 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = [
  for (service, i) in services: {
    parent: identities[i]
    name: 'aks-${service}-api'
    properties: {
      issuer: aksOidcIssuerUrl
      subject: 'system:serviceaccount:${kubernetesNamespace}:${service}-api'
      audiences: ['api://AzureADTokenExchange']
    }
  }
]

output sqlServerFqdn string = sqlServer.properties.fullyQualifiedDomainName
output tenantId string = tenant().tenantId
output services array = [
  for (service, i) in services: {
    name: service
    database: databases[i].name
    identityName: identities[i].name
    clientId: identities[i].properties.clientId
    serviceAccount: '${service}-api'
  }
]

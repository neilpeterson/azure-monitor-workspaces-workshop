targetScope = 'resourceGroup'

param namePrefix string
param sqlServerName string
param location string
param privateNetworkingEnabled bool = true
@description('Fixed AKS outbound IPv4 address, required for public networking.')
param aksOutboundIpAddress string = ''
@description('Display name of the explicitly configured Entra administrator; no deployer identity assumptions.')
param sqlAdminLogin string
param sqlAdminObjectId string
@allowed(['User', 'Group', 'Application'])
param sqlAdminPrincipalType string = 'User'
param aksOidcIssuerUrl string
param privateEndpointSubnetResourceId string
param privateDnsZoneResourceId string
@description('Reserved address in the private-endpoints subnet; used by the application SQL egress network policy.')
param privateEndpointIpAddress string = '10.42.5.10'
@description('Single developer public IPv4 address without CIDR suffix. The launcher must validate it.')
@minLength(7)
@maxLength(15)
param developerIpAddress string
param workspaceResourceId string
param tags object = {}
param kubernetesNamespace string = 'inventory'
param databaseSkuName string = 'Basic'
param databaseSkuTier string = 'Basic'

var serviceNames = ['catalog', 'inventory']

resource sqlServer 'Microsoft.Sql/servers@2025-01-01' = {
  name: sqlServerName
  location: location
  tags: tags
  properties: {
    minimalTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled'
    restrictOutboundNetworkAccess: 'Enabled'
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

// SQL treats the special 0.0.0.0 rule as "allow every Azure service", never as a single host.
resource developerFirewall 'Microsoft.Sql/servers/firewallRules@2025-01-01' = if (developerIpAddress != '0.0.0.0') {
  parent: sqlServer
  name: 'DeveloperOnly'
  properties: {
    startIpAddress: developerIpAddress
    endIpAddress: developerIpAddress
  }
}

resource aksFirewall 'Microsoft.Sql/servers/firewallRules@2025-01-01' = if (!privateNetworkingEnabled && !empty(aksOutboundIpAddress) && aksOutboundIpAddress != '0.0.0.0') {
  parent: sqlServer
  name: 'AksOutboundOnly'
  properties: {
    startIpAddress: aksOutboundIpAddress
    endIpAddress: aksOutboundIpAddress
  }
}

resource connectionPolicy 'Microsoft.Sql/servers/connectionPolicies@2025-01-01' = {
  parent: sqlServer
  name: 'default'
  properties: {
    // Redirect needs additional ports; Proxy keeps workload network policies at TCP 1433.
    connectionType: 'Proxy'
  }
}

resource databases 'Microsoft.Sql/servers/databases@2025-01-01' = [for service in serviceNames: {
  parent: sqlServer
  name: service
  location: location
  tags: tags
  sku: { name: databaseSkuName, tier: databaseSkuTier }
  properties: {
    collation: 'SQL_Latin1_General_CP1_CI_AS'
    requestedBackupStorageRedundancy: 'Local'
  }
}]

resource encryption 'Microsoft.Sql/servers/databases/transparentDataEncryption@2025-01-01' = [for (service, i) in serviceNames: {
  parent: databases[i]
  name: 'current'
  properties: { state: 'Enabled' }
}]

resource identities 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = [for service in serviceNames: {
  name: 'id-${namePrefix}-${service}'
  location: location
  tags: tags
}]

resource federatedCredentials 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2024-11-30' = [for (service, i) in serviceNames: {
  parent: identities[i]
  name: 'aks-${service}-api'
  properties: {
    issuer: aksOidcIssuerUrl
    subject: 'system:serviceaccount:${kubernetesNamespace}:${service}-api'
    audiences: ['api://AzureADTokenExchange']
  }
}]

resource privateEndpoint 'Microsoft.Network/privateEndpoints@2025-05-01' = if (privateNetworkingEnabled) {
  name: 'pe-${sqlServerName}'
  location: location
  tags: tags
  properties: {
    subnet: { id: privateEndpointSubnetResourceId }
    privateLinkServiceConnections: [{
      name: 'sql'
      properties: {
        privateLinkServiceId: sqlServer.id
        groupIds: ['sqlServer']
      }
    }]
    ipConfigurations: [{
      name: 'sql'
      properties: {
        groupId: 'sqlServer'
        memberName: 'sqlServer'
        privateIPAddress: privateEndpointIpAddress
      }
    }]
  }
}

resource privateDns 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2025-05-01' = if (privateNetworkingEnabled) {
  parent: privateEndpoint
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [{
      name: 'sql'
      properties: { privateDnsZoneId: privateDnsZoneResourceId }
    }]
  }
}

resource auditing 'Microsoft.Sql/servers/auditingSettings@2025-01-01' = {
  parent: sqlServer
  name: 'default'
  properties: {
    state: 'Enabled'
    isAzureMonitorTargetEnabled: true
    // Do not collect SQL statement text or request bodies.
    auditActionsAndGroups: ['SUCCESSFUL_DATABASE_AUTHENTICATION_GROUP', 'FAILED_DATABASE_AUTHENTICATION_GROUP']
  }
}

resource databaseDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = [for (service, i) in serviceNames: {
  name: 'workspace'
  scope: databases[i]
  properties: {
    workspaceId: workspaceResourceId
    logs: [
      { category: 'Errors', enabled: true }
      { category: 'Timeouts', enabled: true }
      { category: 'SQLSecurityAuditEvents', enabled: true }
    ]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}]

output resourceId string = sqlServer.id
output sqlServerFqdn string = sqlServer.properties.fullyQualifiedDomainName
output tenantId string = tenant().tenantId
output inventoryDatabaseName string = databases[1].name
output catalogDatabaseName string = databases[0].name
output inventoryIdentityPrincipalId string = identities[1].properties.principalId
output catalogIdentityPrincipalId string = identities[0].properties.principalId
output inventoryIdentityClientId string = identities[1].properties.clientId
output catalogIdentityClientId string = identities[0].properties.clientId
output sqlPrivateEndpointIp string = privateNetworkingEnabled ? privateEndpointIpAddress : ''
output services array = [for (service, i) in serviceNames: {
  name: service
  database: databases[i].name
  identityName: identities[i].name
  identityResourceId: identities[i].id
  principalId: identities[i].properties.principalId
  clientId: identities[i].properties.clientId
  serviceAccount: '${service}-api'
}]

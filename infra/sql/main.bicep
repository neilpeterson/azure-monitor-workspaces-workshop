import { WorkshopConfig, labTags } from '../config.bicep'

param config WorkshopConfig
@description('The `result` outputs of the components this one depends on.')
param dependencies object = {}

var name = 'sql-${config.deployment.namePrefix}-${uniqueString(resourceGroup().id)}'
var location = config.deployment.location
var tags = labTags(config)
var developerIpAddress = split(config.developerAccess.publicIpv4Cidr, '/')[0]
var serviceNames = ['catalog', 'inventory']

resource sqlServer 'Microsoft.Sql/servers@2025-01-01' = {
  name: name
  location: location
  tags: tags
  properties: {
    minimalTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled'
    restrictOutboundNetworkAccess: 'Enabled'
    administrators: {
      administratorType: 'ActiveDirectory'
      azureADOnlyAuthentication: true
      login: config.sqlAdmin.displayName
      sid: config.sqlAdmin.objectId
      principalType: config.sqlAdmin.principalType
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
  sku: { name: 'Basic', tier: 'Basic' }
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
  name: 'id-${config.deployment.namePrefix}-${service}'
  location: location
  tags: tags
}]

resource federatedCredentials 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2024-11-30' = [for (service, i) in serviceNames: {
  parent: identities[i]
  name: 'aks-${service}-api'
  properties: {
    issuer: dependencies.aks.oidcIssuerUrl
    subject: 'system:serviceaccount:inventory:${service}-api'
    audiences: ['api://AzureADTokenExchange']
  }
}]

resource privateEndpoint 'Microsoft.Network/privateEndpoints@2025-05-01' = {
  name: 'pe-${name}'
  location: location
  tags: tags
  properties: {
    subnet: { id: dependencies.network.privateEndpointSubnetId }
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
        // Reserved address; the application SQL egress network policy allows only this.
        privateIPAddress: config.network.sqlPrivateEndpointIpAddress
      }
    }]
  }
}

resource privateDns 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2025-05-01' = {
  parent: privateEndpoint
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [{
      name: 'sql'
      properties: { privateDnsZoneId: dependencies.network.sqlPrivateDnsZoneResourceId }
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
    workspaceId: dependencies.monitoring.workspaceResourceId
    logs: [
      { category: 'Errors', enabled: true }
      { category: 'Timeouts', enabled: true }
      { category: 'SQLSecurityAuditEvents', enabled: true }
    ]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}]

module telemetryPublishers '../monitoring/publisher.bicep' = [for (service, i) in serviceNames: {
  name: '${service}-telemetry-publisher'
  params: {
    applicationInsightsName: dependencies.monitoring.applicationInsightsName
    principalId: identities[i].properties.principalId
  }
}]

output result object = {
  sqlServerName: sqlServer.name
  resourceId: sqlServer.id
  sqlServerFqdn: sqlServer.properties.fullyQualifiedDomainName
  tenantId: tenant().tenantId
  catalogDatabaseName: databases[0].name
  inventoryDatabaseName: databases[1].name
  catalogIdentityClientId: identities[0].properties.clientId
  inventoryIdentityClientId: identities[1].properties.clientId
  sqlPrivateEndpointIp: config.network.sqlPrivateEndpointIpAddress
}

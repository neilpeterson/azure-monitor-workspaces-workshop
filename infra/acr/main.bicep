targetScope = 'resourceGroup'

@minLength(5)
@maxLength(50)
param name string
param location string
param privateNetworkingEnabled bool = true
param privateEndpointSubnetResourceId string
param privateDnsZoneResourceId string
param buildSubnetResourceId string
@description('Single developer public IPv4 address without CIDR suffix. The launcher must reject broad/invalid values.')
@minLength(7)
@maxLength(15)
param developerIpAddress string
param developerPrincipalId string
@allowed(['User', 'Group', 'ServicePrincipal'])
param developerPrincipalType string = 'User'
param workspaceResourceId string
param tags object = {}

resource registry 'Microsoft.ContainerRegistry/registries@2025-11-01' = {
  name: name
  location: location
  tags: tags
  sku: { name: 'Premium' }
  properties: {
    adminUserEnabled: false
    anonymousPullEnabled: false
    publicNetworkAccess: 'Enabled'
    networkRuleBypassOptions: 'None'
    networkRuleSet: {
      defaultAction: privateNetworkingEnabled ? 'Deny' : 'Allow'
      ipRules: privateNetworkingEnabled ? [{ action: 'Allow', value: '${developerIpAddress}/32' }] : []
    }
    roleAssignmentMode: 'LegacyRegistryPermissions'
    dataEndpointEnabled: true
  }
}

resource developerPush 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, developerPrincipalId, 'AcrPush')
  scope: registry
  properties: {
    principalId: developerPrincipalId
    principalType: developerPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '8311e382-0749-4cb8-b61a-304f252e45ec')
  }
}

resource privateEndpoint 'Microsoft.Network/privateEndpoints@2025-05-01' = if (privateNetworkingEnabled) {
  name: 'pe-${name}'
  location: location
  tags: tags
  properties: {
    subnet: { id: privateEndpointSubnetResourceId }
    privateLinkServiceConnections: [{
      name: 'registry'
      properties: {
        privateLinkServiceId: registry.id
        groupIds: ['registry']
      }
    }]
  }
}

resource buildPool 'Microsoft.ContainerRegistry/registries/agentPools@2025-03-01-preview' = if (privateNetworkingEnabled) {
  parent: registry
  name: 'build'
  location: location
  tags: tags
  properties: {
    // ACR requires at least one instance on creation; the launcher idles it afterward.
    count: 1
    os: 'Linux'
    tier: 'S1'
    virtualNetworkSubnetResourceId: buildSubnetResourceId
  }
  dependsOn: [
    privateDns
  ]
}

resource developerTasks 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, developerPrincipalId, 'ContainerRegistryTasksContributor')
  scope: registry
  properties: {
    principalId: developerPrincipalId
    principalType: developerPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'fb382eab-e894-4461-af04-94435c366c3f')
  }
}

resource privateDns 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2025-05-01' = if (privateNetworkingEnabled) {
  parent: privateEndpoint
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [{
      name: 'registry'
      properties: { privateDnsZoneId: privateDnsZoneResourceId }
    }]
  }
}

resource diagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'workspace'
  scope: registry
  properties: {
    workspaceId: workspaceResourceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: [{ categoryGroup: 'allLogs', enabled: true }]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

output resourceId string = registry.id
output name string = registry.name
output loginServer string = registry.properties.loginServer
output privateEndpointResourceId string = privateNetworkingEnabled ? privateEndpoint!.id : ''
output buildAgentPoolName string = privateNetworkingEnabled ? buildPool!.name : ''

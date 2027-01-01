import { WorkshopConfig, labTags } from '../config.bicep'

param config WorkshopConfig
@description('The `result` outputs of the components this one depends on.')
param dependencies object = {}

var name = 'acr${replace(config.deployment.namePrefix, '-', '')}${uniqueString(resourceGroup().id)}'
var location = config.deployment.location
var tags = labTags(config)
var developerPrincipalId = config.developerAccess.principalObjectId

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
      defaultAction: 'Deny'
      ipRules: [{ action: 'Allow', value: config.developerAccess.publicIpv4Cidr }]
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
    principalType: 'User'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '8311e382-0749-4cb8-b61a-304f252e45ec')
  }
}

resource privateEndpoint 'Microsoft.Network/privateEndpoints@2025-05-01' = {
  name: 'pe-${name}'
  location: location
  tags: tags
  properties: {
    subnet: { id: dependencies.network.privateEndpointSubnetId }
    privateLinkServiceConnections: [{
      name: 'registry'
      properties: {
        privateLinkServiceId: registry.id
        groupIds: ['registry']
      }
    }]
  }
}

resource buildPool 'Microsoft.ContainerRegistry/registries/agentPools@2025-03-01-preview' = {
  parent: registry
  name: 'build'
  location: location
  tags: tags
  properties: {
    // ACR requires at least one instance on creation; the launcher idles it afterward.
    count: 1
    os: 'Linux'
    tier: 'S1'
    virtualNetworkSubnetResourceId: dependencies.network.buildSubnetId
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
    principalType: 'User'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'fb382eab-e894-4461-af04-94435c366c3f')
  }
}

resource privateDns 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2025-05-01' = {
  parent: privateEndpoint
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [{
      name: 'registry'
      properties: { privateDnsZoneId: dependencies.network.acrPrivateDnsZoneResourceId }
    }]
  }
}

resource diagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'workspace'
  scope: registry
  properties: {
    workspaceId: dependencies.monitoring.workspaceResourceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: [{ categoryGroup: 'allLogs', enabled: true }]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

output result object = {
  resourceId: registry.id
  registryName: registry.name
  loginServer: registry.properties.loginServer
  buildAgentPoolName: buildPool.name
}

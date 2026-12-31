targetScope = 'resourceGroup'

// Verified API: https://learn.microsoft.com/azure/templates/microsoft.app/2026-07-01/agents
// Platform logs below are not a workload telemetry connector. No resource scopes,
// knowledge graph, incident integrations, Agent ID, or remediation permissions are provisioned.
param name string
@description('Independent SRE region; verify subscription onboarding and provider availability in https://sre.azure.com before deployment.')
param location string
@minLength(1)
@description('Explicit provider API identifier, e.g. MicrosoftFoundry or Anthropic. Verify subscription/region support and approve data handling first; no default provider is selected.')
param modelProvider string
@description('Optional model pin. Empty leaves provider model routing to the service.')
param modelName string = ''
param operatorPrincipalId string
@allowed([
  'User'
  'Group'
  'ServicePrincipal'
])
param operatorPrincipalType string = 'User'
param applicationInsightsAppId string
@secure()
param applicationInsightsConnectionString string
param environment string

// Official role UUID: microsoft/sre-agent labs/starter-lab/infra/modules/sre-agent.bicep.
var administratorRoleId = 'e79298df-d852-4c6d-84f9-5d13249d1e55'
var tags = {
  workshop: 'aks-api-health-model'
  environment: environment
  component: 'sre-agent'
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${name}-identity'
  location: location
  tags: tags
}

resource agent 'Microsoft.App/agents@2026-07-01' = {
  name: name
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned,UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    defaultModel: union({
      provider: modelProvider
    }, empty(modelName) ? {} : {
      name: modelName
    })
    actionConfiguration: {
      mode: 'ReadOnly'
      accessLevel: 'Low'
      identity: identity.id
    }
    logConfiguration: {
      applicationInsightsConfiguration: {
        appId: applicationInsightsAppId
        connectionString: applicationInsightsConnectionString
      }
    }
    upgradeChannel: 'Stable'
  }
}

resource operatorAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(agent.id, operatorPrincipalId, administratorRoleId)
  scope: agent
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', administratorRoleId)
    principalId: operatorPrincipalId
    principalType: operatorPrincipalType
  }
}

output resourceId string = agent.id
output accessUrl string = agent.properties.agentEndpoint
output principalId string = agent.identity.principalId!
output userAssignedIdentityResourceId string = identity.id
output userAssignedIdentityPrincipalId string = identity.properties.principalId

// Verified API: https://learn.microsoft.com/azure/templates/microsoft.app/2026-07-01/agents
// The stable Swagger makes logConfiguration optional. Omit the unverified
// connection-string integration rather than weaken Entra-only shared monitoring.
// No resource scopes, connectors, Agent ID, or remediation permissions are provisioned.
import { WorkshopConfig, labTags } from '../config.bicep'

param config WorkshopConfig

var name = config.sreAgent.name
// Independent region; verify subscription onboarding at https://sre.azure.com before deployment.
var location = config.sreAgent.location
var tags = union({ component: 'sre-agent' }, labTags(config))
var operatorPrincipalId = config.sreAgent.operatorObjectId
// Official role UUID: microsoft/sre-agent labs/starter-lab/infra/modules/sre-agent.bicep.
var administratorRoleId = 'e79298df-d852-4c6d-84f9-5d13249d1e55'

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
    defaultModel: {
      provider: config.sreAgent.modelProvider
      // Automatic leaves model routing to the configured provider.
      name: 'Automatic'
    }
    actionConfiguration: {
      mode: 'Review'
      accessLevel: 'Low'
      identity: identity.id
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
    principalType: 'User'
  }
}

output result object = {
  resourceId: agent.id
  accessUrl: agent.properties.agentEndpoint
  principalId: agent.identity.principalId!
  userAssignedIdentityResourceId: identity.id
}

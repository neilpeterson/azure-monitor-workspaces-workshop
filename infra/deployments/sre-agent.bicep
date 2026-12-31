import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

module agent '../sre-agent/main.bicep' = {
  name: 'sre-agent-resources'
  params: {
    name: config.sreAgent.name
    location: config.sreAgent.location
    environment: config.deployment.environmentName
    modelProvider: config.sreAgent.modelProvider
    operatorPrincipalId: config.sreAgent.operatorObjectId
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

output result object = {
  resourceId: agent.outputs.resourceId
  accessUrl: agent.outputs.accessUrl
  principalId: agent.outputs.principalId
  userAssignedIdentityResourceId: agent.outputs.userAssignedIdentityResourceId
  userAssignedIdentityPrincipalId: agent.outputs.userAssignedIdentityPrincipalId
}

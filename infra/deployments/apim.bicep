import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

var name = 'apim-${config.deployment.namePrefix}-${uniqueString(resourceGroup().id)}'
module apim '../apim/main.bicep' = {
  name: 'apim-resources'
  params: {
    name: name
    environment: config.deployment.environmentName
    location: config.deployment.location
    subnetResourceId: dependencies.network.apimSubnetId
    publisherEmail: config.apim.publisherEmail
    publisherName: config.apim.publisherName
    frontDoorId: dependencies.afd.frontDoorId
    tenantId: config.deployment.tenantId
    audience: config.auth.apiAudience
    delegatedScope: config.auth.delegatedScope
    allowedUserObjectIds: config.auth.allowedUserObjectIds
    gatewayPrivateIp: config.network.ingressIpAddress
    workspaceResourceId: dependencies.monitoring.workspaceResourceId
    applicationInsightsName: dependencies.monitoring.applicationInsightsName
    applicationInsightsConnectionString: dependencies.monitoring.applicationInsightsConnectionString
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

output result object = {
  name: name
  resourceId: apim.outputs.resourceId
  gatewayUrl: apim.outputs.gatewayUrl
  principalId: apim.outputs.principalId
}

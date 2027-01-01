import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

module acr '../acr/main.bicep' = {
  name: 'acr-resources'
  params: {
    name: 'acr${replace(config.deployment.namePrefix, '-', '')}${uniqueString(resourceGroup().id)}'
    location: config.deployment.location
    privateNetworkingEnabled: config.network.?privateNetworkingEnabled ?? true
    workspaceResourceId: dependencies.monitoring.workspaceResourceId
    privateEndpointSubnetResourceId: dependencies.network.privateEndpointSubnetId
    privateDnsZoneResourceId: dependencies.network.acrPrivateDnsZoneResourceId
    buildSubnetResourceId: dependencies.network.buildSubnetId
    developerIpAddress: split(config.developerAccess.publicIpv4Cidr, '/')[0]
    developerPrincipalId: config.developerAccess.principalObjectId
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

output result object = {
  resourceId: acr.outputs.resourceId
  registryName: acr.outputs.name
  loginServer: acr.outputs.loginServer
  privateEndpointResourceId: acr.outputs.privateEndpointResourceId
  buildAgentPoolName: acr.outputs.buildAgentPoolName
}

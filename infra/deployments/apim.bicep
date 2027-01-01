import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}
param disablePublicNetworkAccess bool = true

var privateNetworkingEnabled = config.network.?privateNetworkingEnabled ?? true
var name = 'apim-${config.deployment.namePrefix}-${uniqueString(resourceGroup().id)}${config.apim.skuName == 'PremiumV2' ? '-v2' : ''}'
var privateLinkRequestMessage = 'workshop-afd:${dependencies.afd.frontDoorId}'
module apim '../apim/main.bicep' = {
  name: 'apim-resources'
  params: {
    name: name
    environment: config.deployment.environmentName
    location: config.deployment.location
    skuName: config.apim.skuName
    privateNetworkingEnabled: privateNetworkingEnabled
    disablePublicNetworkAccess: disablePublicNetworkAccess
    subnetResourceId: dependencies.network.apimSubnetId
    publisherEmail: config.apim.publisherEmail
    publisherName: config.apim.publisherName
    frontDoorId: dependencies.afd.frontDoorId
    gatewayIp: privateNetworkingEnabled ? config.network.ingressIpAddress : dependencies.aks.gatewayPublicIpAddress
    workspaceResourceId: dependencies.monitoring.workspaceResourceId
    applicationInsightsName: dependencies.monitoring.applicationInsightsName
    applicationInsightsConnectionString: dependencies.monitoring.applicationInsightsConnectionString
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

module privateOrigin '../afd/private-origin.bicep' = if (privateNetworkingEnabled && config.apim.skuName == 'PremiumV2') {
  name: 'afd-private-origin'
  params: {
    profileName: dependencies.afd.profileName
    endpointName: dependencies.afd.endpointName
    apimResourceId: apim.outputs.resourceId
    apimHostname: '${name}.azure-api.net'
    privateLinkLocation: config.deployment.location
    requestMessage: privateLinkRequestMessage
  }
}

output result object = {
  name: name
  resourceId: apim.outputs.resourceId
  gatewayUrl: apim.outputs.gatewayUrl
  principalId: apim.outputs.principalId
  privateLinkRequestMessage: privateLinkRequestMessage
  publicIpAddresses: apim.outputs.publicIpAddresses
}

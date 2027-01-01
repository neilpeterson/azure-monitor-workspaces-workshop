import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

var privateNetworkingEnabled = config.network.?privateNetworkingEnabled ?? true

module network '../network/main.bicep' = if (privateNetworkingEnabled) {
  name: 'network-resources'
  params: {
    namePrefix: config.deployment.namePrefix
    location: config.deployment.location
    apimSkuName: config.apim.skuName
    publicIpTag: config.network.?publicIpTag ?? ''
    workspaceResourceId: dependencies.monitoring.workspaceResourceId
    vnetAddressPrefix: config.network.vnetAddressPrefix
    aksSubnetAddressPrefix: config.network.aksSubnetPrefix
    apimSubnetAddressPrefix: config.network.apimSubnetPrefix
    privateEndpointSubnetAddressPrefix: config.network.privateEndpointSubnetPrefix
    buildSubnetAddressPrefix: config.network.buildSubnetPrefix
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

output result object = {
  privateNetworkingEnabled: privateNetworkingEnabled
  apimSkuName: config.apim.skuName
  virtualNetworkResourceId: privateNetworkingEnabled ? network!.outputs.virtualNetworkResourceId : ''
  aksSubnetId: privateNetworkingEnabled ? network!.outputs.aksSubnetResourceId : ''
  apimSubnetId: privateNetworkingEnabled ? network!.outputs.apimSubnetResourceId : ''
  privateEndpointSubnetId: privateNetworkingEnabled ? network!.outputs.privateEndpointSubnetResourceId : ''
  buildSubnetId: privateNetworkingEnabled ? network!.outputs.buildSubnetResourceId : ''
  sqlPrivateDnsZoneResourceId: privateNetworkingEnabled ? network!.outputs.sqlPrivateDnsZoneResourceId : ''
  acrPrivateDnsZoneResourceId: privateNetworkingEnabled ? network!.outputs.acrPrivateDnsZoneResourceId : ''
  aksSubnetPrefix: privateNetworkingEnabled ? network!.outputs.aksSubnetPrefix : ''
  apimSubnetPrefix: privateNetworkingEnabled ? network!.outputs.apimSubnetPrefix : ''
  privateEndpointSubnetPrefix: privateNetworkingEnabled ? network!.outputs.privateEndpointSubnetPrefix : ''
}

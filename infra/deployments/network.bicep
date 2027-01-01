import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

module network '../network/main.bicep' = {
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
  apimSkuName: config.apim.skuName
  virtualNetworkResourceId: network.outputs.virtualNetworkResourceId
  aksSubnetId: network.outputs.aksSubnetResourceId
  apimSubnetId: network.outputs.apimSubnetResourceId
  privateEndpointSubnetId: network.outputs.privateEndpointSubnetResourceId
  buildSubnetId: network.outputs.buildSubnetResourceId
  sqlPrivateDnsZoneResourceId: network.outputs.sqlPrivateDnsZoneResourceId
  acrPrivateDnsZoneResourceId: network.outputs.acrPrivateDnsZoneResourceId
  aksSubnetPrefix: network.outputs.aksSubnetPrefix
  apimSubnetPrefix: network.outputs.apimSubnetPrefix
  privateEndpointSubnetPrefix: network.outputs.privateEndpointSubnetPrefix
}

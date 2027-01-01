import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

var prefix = config.deployment.namePrefix
var endpointName = 'afd-${prefix}-${uniqueString(resourceGroup().id)}'
var apimName = 'apim-${prefix}-${uniqueString(resourceGroup().id)}${config.apim.skuName == 'PremiumV2' ? '-v2' : ''}'
module afd '../afd/main.bicep' = {
  name: 'afd-resources'
  params: {
    environment: config.deployment.environmentName
    profileName: 'afd-${prefix}'
    endpointName: endpointName
    wafPolicyName: 'waf${replace(prefix, '-', '')}'
    apimHostname: '${apimName}.azure-api.net'
    usePrivateLink: (config.network.?privateNetworkingEnabled ?? true) && config.apim.skuName == 'PremiumV2'
    workspaceResourceId: dependencies.monitoring.workspaceResourceId
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

output result object = {
  apimSkuName: config.apim.skuName
  apimResourceId: resourceId('Microsoft.ApiManagement/service', apimName)
  endpointName: endpointName
  profileName: 'afd-${prefix}'
  profileResourceId: afd.outputs.profileResourceId
  frontDoorId: afd.outputs.frontDoorId
  endpointHostname: afd.outputs.endpointHostname
  endpointUrl: afd.outputs.endpointUrl
}

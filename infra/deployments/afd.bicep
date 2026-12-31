import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

var prefix = config.deployment.namePrefix
var endpointName = 'afd-${prefix}-${uniqueString(resourceGroup().id)}'
module afd '../afd/main.bicep' = {
  name: 'afd-resources'
  params: {
    environment: config.deployment.environmentName
    profileName: 'afd-${prefix}'
    endpointName: endpointName
    wafPolicyName: 'waf${replace(prefix, '-', '')}'
    apimHostname: 'apim-${prefix}-${uniqueString(resourceGroup().id)}.azure-api.net'
    workspaceResourceId: dependencies.monitoring.workspaceResourceId
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

output result object = {
  profileName: 'afd-${prefix}'
  profileResourceId: afd.outputs.profileResourceId
  frontDoorId: afd.outputs.frontDoorId
  endpointHostname: afd.outputs.endpointHostname
  endpointUrl: afd.outputs.endpointUrl
}

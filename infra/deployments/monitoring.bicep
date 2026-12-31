import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

var prefix = config.deployment.namePrefix
var tags = union(config.tags, {
  workshop: 'aks-health-model-lab'
  environment: config.deployment.environmentName
})

module monitoring '../monitoring/main.bicep' = {
  name: 'monitoring-resources'
  params: {
    location: config.deployment.location
    workspaceName: 'log-${prefix}'
    applicationInsightsName: 'appi-${prefix}'
    tags: tags
    retentionInDays: config.monitoring.retentionInDays
  }
}

output result object = {
  workspaceName: 'log-${prefix}'
  location: config.deployment.location
  workspaceResourceId: monitoring.outputs.workspaceResourceId
  workspaceCustomerId: monitoring.outputs.workspaceCustomerId
  applicationInsightsName: monitoring.outputs.applicationInsightsName
  applicationInsightsResourceId: monitoring.outputs.applicationInsightsResourceId
  applicationInsightsAppId: monitoring.outputs.applicationInsightsAppId
  applicationInsightsConnectionString: monitoring.outputs.applicationInsightsConnectionString
}

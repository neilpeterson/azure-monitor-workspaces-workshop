import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}
param enableHealthModel bool = false

module health '../health-model/main.bicep' = {
  name: 'health-model-resources'
  params: {
    enableHealthModel: enableHealthModel
    location: config.healthModel.location
    healthModelName: 'health-${config.deployment.namePrefix}'
    settings: config.healthModel.?settings ?? {}
    frontDoorUrl: dependencies.afd.endpointUrl
    webTestLocation: config.deployment.location
    workspaceName: dependencies.monitoring.workspaceName
    applicationInsightsName: dependencies.monitoring.applicationInsightsName
    frontDoorName: dependencies.afd.profileName
    apimName: dependencies.apim.name
    aksName: dependencies.aks.clusterName
    sqlServerName: dependencies.sql.sqlServerName
    inventoryDatabaseName: 'inventory'
    catalogDatabaseName: 'catalog'
    inventoryServiceName: 'inventory-api'
    catalogServiceName: 'catalog-api'
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

output result object = {
  enabled: health.outputs.enabled
  resourceId: health.outputs.healthModelResourceId
  principalId: health.outputs.healthModelPrincipalId
  name: 'health-${config.deployment.namePrefix}'
  syntheticTestName: health.outputs.syntheticTestName
}

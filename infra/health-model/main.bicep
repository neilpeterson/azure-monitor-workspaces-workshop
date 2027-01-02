import { WorkshopConfig, labTags } from '../config.bicep'

param config WorkshopConfig
@description('The `result` outputs of the components this one depends on.')
param dependencies object = {}

var name = 'health-${config.deployment.namePrefix}'

module model './model.bicep' = {
  name: 'health-model-resources'
  params: {
    location: config.healthModel.location
    healthModelName: name
    settings: config.healthModel.?settings ?? {}
    frontDoorUrl: dependencies.afd.endpointUrl
    webTestLocation: config.deployment.location
    workspaceName: dependencies.monitoring.workspaceName
    applicationInsightsName: dependencies.monitoring.applicationInsightsName
    frontDoorName: dependencies.afd.profileName
    apimName: dependencies.apim.name
    apimSkuName: config.apim.skuName
    aksName: dependencies.aks.clusterName
    sqlServerName: dependencies.sql.sqlServerName
    inventoryDatabaseName: 'inventory'
    catalogDatabaseName: 'catalog'
    kubernetesNamespace: 'inventory'
    inventoryServiceName: 'inventory-api'
    catalogServiceName: 'catalog-api'
    inventoryRoleName: 'inventory-api'
    catalogRoleName: 'catalog-api'
    tags: labTags(config)
  }
}

output result object = {
  name: name
  resourceId: model.outputs.healthModelResourceId
  principalId: model.outputs.healthModelPrincipalId
  syntheticTestNames: model.outputs.syntheticTestNames
}

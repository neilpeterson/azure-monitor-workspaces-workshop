targetScope = 'resourceGroup'

@description('False creates no resources. Full deployment enables this module after application smoke checks.')
param enableHealthModel bool = false
param location string
param healthModelName string
param frontDoorUrl string
param webTestLocation string
param settings object = {}
param workspaceName string
param applicationInsightsName string
param frontDoorName string
param apimName string
param aksName string
param sqlServerName string
param inventoryDatabaseName string
param catalogDatabaseName string
param kubernetesNamespace string = 'inventory'
param inventoryServiceName string = 'inventory-api'
param catalogServiceName string = 'catalog-api'
param inventoryRoleName string = 'inventory-api'
param catalogRoleName string = 'catalog-api'
param tags object = {}

module model './model.bicep' = if (enableHealthModel) {
  name: '${deployment().name}-model'
  params: {
    location: location
    healthModelName: healthModelName
    frontDoorUrl: frontDoorUrl
    webTestLocation: webTestLocation
    settings: settings
    workspaceName: workspaceName
    applicationInsightsName: applicationInsightsName
    frontDoorName: frontDoorName
    apimName: apimName
    aksName: aksName
    sqlServerName: sqlServerName
    inventoryDatabaseName: inventoryDatabaseName
    catalogDatabaseName: catalogDatabaseName
    kubernetesNamespace: kubernetesNamespace
    inventoryServiceName: inventoryServiceName
    catalogServiceName: catalogServiceName
    inventoryRoleName: inventoryRoleName
    catalogRoleName: catalogRoleName
    tags: tags
  }
}

output enabled bool = enableHealthModel
output healthModelResourceId string = enableHealthModel ? model!.outputs.healthModelResourceId : ''
output healthModelPrincipalId string = enableHealthModel ? model!.outputs.healthModelPrincipalId : ''
output syntheticTestName string = enableHealthModel ? model!.outputs.syntheticTestName : ''

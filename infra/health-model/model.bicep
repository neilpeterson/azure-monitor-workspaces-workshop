targetScope = 'resourceGroup'

param location string
param healthModelName string
param workspaceName string
param applicationInsightsName string
param frontDoorName string
param apimName string
param aksName string
param sqlServerName string
param inventoryDatabaseName string
param catalogDatabaseName string
param kubernetesNamespace string
param inventoryServiceName string
param catalogServiceName string
param inventoryRoleName string
param catalogRoleName string
param tags object

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: workspaceName
}
resource frontDoor 'Microsoft.Cdn/profiles@2024-09-01' existing = {
  name: frontDoorName
}
resource apim 'Microsoft.ApiManagement/service@2024-05-01' existing = {
  name: apimName
}
resource aks 'Microsoft.ContainerService/managedClusters@2025-01-01' existing = {
  name: aksName
}
resource inventoryDatabase 'Microsoft.Sql/servers/databases@2023-08-01' existing = {
  name: '${sqlServerName}/${inventoryDatabaseName}'
}
resource catalogDatabase 'Microsoft.Sql/servers/databases@2023-08-01' existing = {
  name: '${sqlServerName}/${catalogDatabaseName}'
}

resource healthModel 'Microsoft.CloudHealth/healthmodels@2026-11-01' = {
  name: healthModelName
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {}
}

var readerRoleId = subscriptionResourceId(
  'Microsoft.Authorization/roleDefinitions',
  'acdd72a7-3385-48ef-bd42-f606fba81ae7'
)
var monitoringReaderRoleId = subscriptionResourceId(
  'Microsoft.Authorization/roleDefinitions',
  '43d0d8ad-25c7-4714-9337-8ba259a9fe05'
)

resource workspaceReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: workspace
  name: guid(workspace.id, healthModel.id, monitoringReaderRoleId)
  properties: {
    roleDefinitionId: monitoringReaderRoleId
    principalId: healthModel.identity.principalId
    principalType: 'ServicePrincipal'
  }
}
resource frontDoorReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: frontDoor
  name: guid(frontDoor.id, healthModel.id, readerRoleId)
  properties: {
    roleDefinitionId: readerRoleId
    principalId: healthModel.identity.principalId
    principalType: 'ServicePrincipal'
  }
}
resource apimReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: apim
  name: guid(apim.id, healthModel.id, readerRoleId)
  properties: {
    roleDefinitionId: readerRoleId
    principalId: healthModel.identity.principalId
    principalType: 'ServicePrincipal'
  }
}
resource aksReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: aks
  name: guid(aks.id, healthModel.id, readerRoleId)
  properties: {
    roleDefinitionId: readerRoleId
    principalId: healthModel.identity.principalId
    principalType: 'ServicePrincipal'
  }
}
resource inventorySqlReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: inventoryDatabase
  name: guid(inventoryDatabase.id, healthModel.id, readerRoleId)
  properties: {
    roleDefinitionId: readerRoleId
    principalId: healthModel.identity.principalId
    principalType: 'ServicePrincipal'
  }
}
resource catalogSqlReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: catalogDatabase
  name: guid(catalogDatabase.id, healthModel.id, readerRoleId)
  properties: {
    roleDefinitionId: readerRoleId
    principalId: healthModel.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

resource authentication 'Microsoft.CloudHealth/healthmodels/authenticationsettings@2026-11-01' = {
  parent: healthModel
  name: 'monitoring-identity'
  properties: {
    authenticationKind: 'ManagedIdentity'
    managedIdentityName: 'SystemAssigned'
  }
  dependsOn: [
    workspaceReader
    frontDoorReader
    apimReader
    aksReader
    inventorySqlReader
    catalogSqlReader
  ]
}

var graph = loadJsonContent('model.json')
var requestTemplate = loadTextContent('queries/requests.kql')
var podTemplate = loadTextContent('queries/pods.kql')
var dependencyTemplate = loadTextContent('queries/dependencies.kql')
var appIdJson = string([resourceId('Microsoft.Insights/components', applicationInsightsName)])
var roles = {
  inventory: inventoryRoleName
  catalog: catalogRoleName
}
var services = {
  inventory: inventoryServiceName
  catalog: catalogServiceName
}
var resources = {
  'front-door': frontDoor.id
  apim: apim.id
  aks: aks.id
  'inventory-sql': inventoryDatabase.id
  'catalog-sql': catalogDatabase.id
}
var errorRules = {
  degradedRule: { operator: 'GreaterThanOrEqual', threshold: 5 }
  unhealthyRule: { operator: 'GreaterThanOrEqual', threshold: 20 }
}
var latencyRules = {
  degradedRule: { operator: 'GreaterThanOrEqual', threshold: 1000 }
  unhealthyRule: { operator: 'GreaterThanOrEqual', threshold: 3000 }
}
var coverageRules = {
  degradedRule: { operator: 'GreaterThanOrEqual', threshold: 1 }
  unhealthyRule: { operator: 'GreaterThanOrEqual', threshold: 2 }
}
var availabilityRules = {
  degradedRule: { operator: 'LessThan', threshold: 100 }
  unhealthyRule: { operator: 'LessThan', threshold: 90 }
}
var requestSignals = [
  {
    name: 'server-errors'
    unit: 'Percent'
    value: 'iff(Observed < 5, real(null), 100.0 * Failed / Requests)'
    rules: errorRules
  }
  { name: 'latency-p95', unit: 'MilliSeconds', value: 'iff(Observed < 5, real(null), P95)', rules: latencyRules }
  { name: 'sample-coverage', unit: 'Count', value: 'iff(Observed < 5, 1.0, 0.0)', rules: coverageRules }
]

// The service creates a root whose entity name equals the model name.
resource root 'Microsoft.CloudHealth/healthmodels/entities@2026-11-01' = {
  parent: healthModel
  name: healthModelName
  properties: {
    displayName: 'Inventory workload (operation availability)'
    signalGroups: {
      dependencies: {
        aggregationType: 'MaxNotHealthy'
        degradedThreshold: 1
        unhealthyThreshold: 2
        unit: 'Absolute'
        ignoreUnknown: false
      }
    }
  }
}

resource entities 'Microsoft.CloudHealth/healthmodels/entities@2026-11-01' = [
  for entity in graph.entities: {
    parent: healthModel
    name: entity.name
    properties: {
      displayName: entity.displayName
      impact: 'Standard'
      signalGroups: union(
        {
          dependencies: {
            aggregationType: 'WorstOf'
            ignoreUnknown: false
          }
        },
        contains(resources, entity.name)
          ? {
              azureResource: {
                authenticationSetting: authentication.name
                azureResourceId: resources[entity.name]
                resourceHealth: {
                  enabled: entity.name == 'front-door' ? 'Disabled' : 'Enabled'
                }
                signals: entity.kind == 'database' || entity.name == 'front-door'
                  ? [
                      {
                        name: 'availability'
                        signalKind: 'AzureResourceMetric'
                        metricNamespace: entity.kind == 'database'
                          ? 'Microsoft.Sql/servers/databases'
                          : 'Microsoft.Cdn/profiles'
                        metricName: entity.kind == 'database' ? 'availability' : 'OriginHealthPercentage'
                        aggregationType: 'Average'
                        dataUnit: 'Percent'
                        refreshInterval: 'PT1M'
                        timeGrain: 'PT5M'
                        evaluationRules: availabilityRules
                      }
                    ]
                  : []
              }
            }
          : {},
        entity.kind != 'infrastructure'
          ? {
              azureLogAnalytics: {
                authenticationSetting: authentication.name
                logAnalyticsWorkspaceResourceId: workspace.id
                signals: entity.kind == 'database'
                  ? [
                      {
                        name: 'sql-client-failures'
                        signalKind: 'LogAnalyticsQuery'
                        queryText: replace(
                          replace(dependencyTemplate, '__ROLE_JSON__', string([roles[entity.role]])),
                          '__APP_ID_JSON__',
                          appIdJson
                        )
                        valueColumnName: 'value'
                        dataUnit: 'Percent'
                        refreshInterval: 'PT1M'
                        timeGrain: 'PT10M'
                        evaluationRules: errorRules
                      }
                    ]
                  : concat(
                      map(requestSignals, signal => {
                        name: signal.name
                        signalKind: 'LogAnalyticsQuery'
                        queryText: replace(
                          replace(
                            replace(
                              replace(requestTemplate, '__ROLE_JSON__', string([roles[entity.role]])),
                              '__APP_ID_JSON__',
                              appIdJson
                            ),
                            '__OPERATION__',
                            entity.kind == 'operation' ? entity.operation : 'readiness'
                          ),
                          '__VALUE__',
                          signal.value
                        )
                        valueColumnName: 'value'
                        dataUnit: signal.unit
                        refreshInterval: 'PT1M'
                        timeGrain: 'PT10M'
                        evaluationRules: signal.rules
                      }),
                      entity.kind == 'service'
                        ? [
                            {
                              name: 'running-pods'
                              signalKind: 'LogAnalyticsQuery'
                              queryText: replace(
                                replace(
                                  replace(podTemplate, '__CLUSTER_ID_JSON__', string([aks.id])),
                                  '__NAMESPACE_JSON__',
                                  string([kubernetesNamespace])
                                ),
                                '__SERVICE_JSON__',
                                string([services[entity.role]])
                              )
                              valueColumnName: 'value'
                              dataUnit: 'Count'
                              refreshInterval: 'PT1M'
                              timeGrain: 'PT10M'
                              evaluationRules: {
                                unhealthyRule: { operator: 'LessThan', threshold: 1 }
                              }
                            }
                          ]
                        : [],
                      entity.name == 'catalog-api'
                        ? [
                            {
                              name: 'catalog-server-errors'
                              signalKind: 'LogAnalyticsQuery'
                              queryText: replace(
                                replace(
                                  replace(
                                    replace(requestTemplate, '__ROLE_JSON__', string([catalogRoleName])),
                                    '__APP_ID_JSON__',
                                    appIdJson
                                  ),
                                  '__OPERATION__',
                                  'catalog'
                                ),
                                '__VALUE__',
                                requestSignals[0].value
                              )
                              valueColumnName: 'value'
                              dataUnit: 'Percent'
                              refreshInterval: 'PT1M'
                              timeGrain: 'PT10M'
                              evaluationRules: errorRules
                            }
                          ]
                        : []
                    )
              }
            }
          : {}
      )
    }
  }
]

resource operationRelationships 'Microsoft.CloudHealth/healthmodels/relationships@2026-11-01' = [
  for operation in ['stock-read', 'stock-adjustment']: {
    parent: healthModel
    name: 'root-to-${operation}'
    properties: {
      parentEntityName: root.name
      childEntityName: operation
    }
    dependsOn: [entities]
  }
]

resource relationships 'Microsoft.CloudHealth/healthmodels/relationships@2026-11-01' = [
  for relationship in graph.relationships: {
    parent: healthModel
    name: '${relationship.parent}-to-${relationship.child}'
    properties: {
      parentEntityName: relationship.parent
      childEntityName: relationship.child
    }
    dependsOn: [entities]
  }
]

output healthModelResourceId string = healthModel.id
output healthModelPrincipalId string = healthModel.identity.principalId

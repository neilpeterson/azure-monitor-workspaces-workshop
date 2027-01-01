targetScope = 'resourceGroup'

param location string
param healthModelName string
param frontDoorUrl string
param webTestLocation string
param settings object
param workspaceName string
param applicationInsightsName string
param frontDoorName string
param apimName string
@allowed(['Developer', 'PremiumV2'])
param apimSkuName string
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

var tuning = union(loadJsonContent('settings.json'), settings)
var queryWindowStart = tuning.windowMinutes + tuning.ingestionDelayMinutes
var queryTimeGrain = 'PT${queryWindowStart + 1}M'
var refreshInterval = tuning.refreshMinutes == 60 ? 'PT1H' : 'PT${tuning.refreshMinutes}M'
var syntheticTestName = '${healthModelName}-stock-read'

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: applicationInsightsName
}

resource readTest 'Microsoft.Insights/webtests@2022-06-15' = {
  name: syntheticTestName
  location: webTestLocation
  kind: 'standard'
  tags: union(tags, {
    'hidden-link:${appInsights.id}': 'Resource'
  })
  properties: {
    Name: syntheticTestName
    SyntheticMonitorId: syntheticTestName
    Kind: 'standard'
    Enabled: tuning.syntheticReadEnabled
    Frequency: 300
    Timeout: 30
    RetryEnabled: false
    Locations: [for id in tuning.syntheticLocations: { Id: id }]
    Request: {
      RequestUrl: '${frontDoorUrl}/stock/SKU-1001'
      HttpVerb: 'GET'
      FollowRedirects: false
      ParseDependentRequests: false
    }
    ValidationRules: {
      ExpectedHttpStatusCode: 200
      SSLCheck: true
      SSLCertRemainingLifetimeCheck: 7
      ContentValidation: {
        ContentMatch: 'SKU-1001'
        IgnoreCase: false
        PassIfTextFound: true
      }
    }
  }
}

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
var requestTemplate = replace(replace(loadTextContent('queries/requests.kql'), '__WINDOW_START__', string(queryWindowStart)), '__DELAY__', string(tuning.ingestionDelayMinutes))
var podTemplate = replace(replace(loadTextContent('queries/pods.kql'), '__WINDOW_START__', string(queryWindowStart)), '__DELAY__', string(tuning.ingestionDelayMinutes))
var dependencyTemplate = replace(replace(replace(loadTextContent('queries/dependencies.kql'), '__WINDOW_START__', string(queryWindowStart)), '__DELAY__', string(tuning.ingestionDelayMinutes)), '__MIN_SAMPLES__', string(tuning.minimumSamples))
var syntheticTemplate = replace(replace(replace(replace(loadTextContent('queries/availability.kql'), '__WINDOW_START__', string(queryWindowStart)), '__DELAY__', string(tuning.ingestionDelayMinutes)), '__APP_ID_JSON__', string([appInsights.id])), '__TEST_NAME_JSON__', string([syntheticTestName]))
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
  degradedRule: { operator: 'GreaterThanOrEqual', threshold: tuning.errorDegradedPercent }
  unhealthyRule: { operator: 'GreaterThanOrEqual', threshold: tuning.errorUnhealthyPercent }
}
var latencyRules = {
  degradedRule: { operator: 'GreaterThanOrEqual', threshold: tuning.latencyDegradedMs }
  unhealthyRule: { operator: 'GreaterThanOrEqual', threshold: tuning.latencyUnhealthyMs }
}
var coverageRules = {
  degradedRule: { operator: 'GreaterThanOrEqual', threshold: 1 }
  unhealthyRule: { operator: 'GreaterThanOrEqual', threshold: 2 }
}
var availabilityRules = {
  degradedRule: { operator: 'LessThan', threshold: 100 }
  unhealthyRule: { operator: 'LessThan', threshold: 90 }
}
var capacityRules = {
  degradedRule: { operator: 'GreaterThan', threshold: tuning.capacityDegradedPercent }
  unhealthyRule: { operator: 'GreaterThan', threshold: tuning.capacityUnhealthyPercent }
}
var dtuRules = {
  degradedRule: { operator: 'GreaterThan', threshold: tuning.dtuDegradedPercent }
  unhealthyRule: { operator: 'GreaterThan', threshold: tuning.dtuUnhealthyPercent }
}
var podRules = {
  degradedRule: { operator: 'LessThan', threshold: tuning.minimumRunningPods }
  unhealthyRule: { operator: 'LessThan', threshold: 1 }
}
// Every metric uses Average. On non-Premium classic APIM tiers, Maximum always reports 0.
var metricDefaults = {
  signalKind: 'AzureResourceMetric'
  aggregationType: 'Average'
  dataUnit: 'Percent'
  refreshInterval: refreshInterval
  timeGrain: 'PT${tuning.windowMinutes}M'
}
var databaseSignals = [
  union(metricDefaults, {
    name: 'availability'
    metricNamespace: 'Microsoft.Sql/servers/databases'
    metricName: 'availability'
    evaluationRules: availabilityRules
  })
  union(metricDefaults, {
    name: 'dtu-percent'
    metricNamespace: 'Microsoft.Sql/servers/databases'
    metricName: 'dtu_consumption_percent'
    evaluationRules: dtuRules
  })
]
var metricSignals = {
  'front-door': [
    union(metricDefaults, {
      name: 'availability'
      metricNamespace: 'Microsoft.Cdn/profiles'
      metricName: 'OriginHealthPercentage'
      evaluationRules: availabilityRules
    })
  ]
  apim: [
    union(metricDefaults, {
      name: 'gateway-capacity'
      metricNamespace: 'Microsoft.ApiManagement/service'
      // v2 tiers report gateway CPU instead of the classic Capacity metric.
      metricName: apimSkuName == 'PremiumV2' ? 'CpuPercent_Gateway' : 'Capacity'
      timeGrain: 'PT30M'
      evaluationRules: capacityRules
    })
  ]
  aks: []
  'inventory-sql': databaseSignals
  'catalog-sql': databaseSignals
}
var requestSignals = [
  {
    name: 'server-errors'
    unit: 'Percent'
    value: 'iff(Observed < ${tuning.minimumSamples}, real(null), 100.0 * Failed / Requests)'
    rules: errorRules
  }
  { name: 'latency-p95', unit: 'MilliSeconds', value: 'iff(Observed < ${tuning.minimumSamples}, real(null), P95)', rules: latencyRules }
  { name: 'sample-coverage', unit: 'Count', value: 'iff(Observed < ${tuning.minimumSamples}, 1.0, 0.0)', rules: coverageRules }
]

// The service creates a root whose entity name equals the model name.
resource root 'Microsoft.CloudHealth/healthmodels/entities@2026-11-01' = {
  parent: healthModel
  name: healthModelName
  properties: {
    displayName: 'Inventory workload'
    signalGroups: {
      dependencies: {
        aggregationType: 'WorstOf'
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
      impact: entity.?impact ?? 'Standard'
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
                signals: metricSignals[entity.name]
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
                        refreshInterval: refreshInterval
                        timeGrain: queryTimeGrain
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
                        refreshInterval: refreshInterval
                        timeGrain: queryTimeGrain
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
                              refreshInterval: refreshInterval
                              timeGrain: queryTimeGrain
                              evaluationRules: podRules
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
                              refreshInterval: refreshInterval
                              timeGrain: queryTimeGrain
                              evaluationRules: errorRules
                            }
                          ]
                        : [],
                      entity.name == 'stock-read' && tuning.syntheticReadEnabled
                        ? [
                            {
                              name: 'synthetic-read-errors'
                              signalKind: 'LogAnalyticsQuery'
                              queryText: replace(syntheticTemplate, '__VALUE__', 'iff(Observed == 0, real(null), 100.0 * Failed / Observed)')
                              valueColumnName: 'value'
                              dataUnit: 'Percent'
                              refreshInterval: refreshInterval
                              timeGrain: queryTimeGrain
                              evaluationRules: errorRules
                            }
                            {
                              name: 'synthetic-read-coverage'
                              signalKind: 'LogAnalyticsQuery'
                              queryText: replace(syntheticTemplate, '__VALUE__', 'iff(Observed == 0, 1.0, 0.0)')
                              valueColumnName: 'value'
                              dataUnit: 'Count'
                              refreshInterval: refreshInterval
                              timeGrain: queryTimeGrain
                              evaluationRules: coverageRules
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
output syntheticTestName string = syntheticTestName

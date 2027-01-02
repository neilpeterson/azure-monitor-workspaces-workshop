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
// The adjustment asks for far more stock than exists, so it exercises the whole path, including both
// databases, and is then refused. It never changes stock.
var liveTests = [
  {
    name: '${healthModelName}-stock-read'
    verb: 'GET'
    path: '/stock/SKU-1001'
    body: null
    expectedStatus: 200
    expectedText: 'SKU-1001'
  }
  {
    name: '${healthModelName}-stock-adjustment'
    verb: 'POST'
    path: '/stock/SKU-1001/adjustments'
    body: base64('{"delta":-1000000,"reason":"health test"}')
    expectedStatus: 409
    expectedText: 'Insufficient stock'
  }
]

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: applicationInsightsName
}

resource webTests 'Microsoft.Insights/webtests@2022-06-15' = [
  for test in liveTests: {
    name: test.name
    location: webTestLocation
    kind: 'standard'
    tags: union(tags, {
      'hidden-link:${appInsights.id}': 'Resource'
    })
    properties: {
      Name: test.name
      SyntheticMonitorId: test.name
      Kind: 'standard'
      Enabled: tuning.syntheticTestsEnabled
      Frequency: 300
      Timeout: 30
      RetryEnabled: false
      Locations: [for id in tuning.syntheticLocations: { Id: id }]
      Request: {
        RequestUrl: '${frontDoorUrl}${test.path}'
        HttpVerb: test.verb
        RequestBody: test.body
        Headers: test.body == null ? null : [{ key: 'Content-Type', value: 'application/json' }]
        FollowRedirects: false
        ParseDependentRequests: false
      }
      ValidationRules: {
        ExpectedHttpStatusCode: test.expectedStatus
        SSLCheck: true
        SSLCertRemainingLifetimeCheck: 7
        ContentValidation: {
          ContentMatch: test.expectedText
          IgnoreCase: false
          PassIfTextFound: true
        }
      }
    }
  }
]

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
var syntheticTemplate = replace(replace(replace(loadTextContent('queries/availability.kql'), '__WINDOW_START__', string(queryWindowStart)), '__DELAY__', string(tuning.ingestionDelayMinutes)), '__APP_ID_JSON__', string([appInsights.id]))
var appIdJson = string([resourceId('Microsoft.Insights/components', applicationInsightsName)])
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
var availabilityRules = {
  degradedRule: { operator: 'LessThan', threshold: 100 }
  unhealthyRule: { operator: 'LessThan', threshold: 90 }
}
// High load is a warning, not an outage. The API requires an Unhealthy rule, so use one that a percentage
// cannot reach.
var neverUnhealthy = { operator: 'GreaterThan', threshold: 100 }
var capacityRules = {
  degradedRule: { operator: 'GreaterThan', threshold: tuning.capacityDegradedPercent }
  unhealthyRule: neverUnhealthy
}
var dtuRules = {
  degradedRule: { operator: 'GreaterThan', threshold: tuning.dtuDegradedPercent }
  unhealthyRule: neverUnhealthy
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
var queryDefaults = {
  signalKind: 'LogAnalyticsQuery'
  valueColumnName: 'value'
  refreshInterval: refreshInterval
  timeGrain: queryTimeGrain
}
var errorPercent = 'iff(Observed < ${tuning.minimumSamples}, real(null), 100.0 * Failed / Requests)'
var latencyP95 = 'iff(Observed < ${tuning.minimumSamples}, real(null), P95)'

func requestQuery(template string, appIdJson string, role string, operation string, value string) string =>
  replace(
    replace(
      replace(replace(template, '__ROLE_JSON__', string([role])), '__APP_ID_JSON__', appIdJson),
      '__OPERATION__',
      operation
    ),
    '__VALUE__',
    value
  )

func podQuery(template string, clusterId string, namespace string, service string) string =>
  replace(
    replace(
      replace(template, '__CLUSTER_ID_JSON__', string([clusterId])),
      '__NAMESPACE_JSON__',
      string([namespace])
    ),
    '__SERVICE_JSON__',
    string([service])
  )

func liveTestErrors(template string, testName string) string =>
  replace(
    replace(template, '__TEST_NAME_JSON__', string([testName])),
    '__VALUE__',
    'iff(Observed == 0, real(null), 100.0 * Failed / Observed)'
  )

// Only the user actions measure user requests. Failed adjustments counted on any shared entity would
// bypass the Limited impact of Adjust stock.
var logSignals = {
  'stock-read': concat(
    [
      union(queryDefaults, {
        name: 'server-errors'
        queryText: requestQuery(requestTemplate, appIdJson, inventoryRoleName, 'read', errorPercent)
        dataUnit: 'Percent'
        evaluationRules: errorRules
      })
      union(queryDefaults, {
        name: 'latency-p95'
        queryText: requestQuery(requestTemplate, appIdJson, inventoryRoleName, 'read', latencyP95)
        dataUnit: 'MilliSeconds'
        evaluationRules: latencyRules
      })
    ],
    tuning.syntheticTestsEnabled
      ? [
          union(queryDefaults, {
            name: 'live-test-errors'
            queryText: liveTestErrors(syntheticTemplate, liveTests[0].name)
            dataUnit: 'Percent'
            evaluationRules: errorRules
          })
        ]
      : []
  )
  'stock-adjustment': concat(
    [
      union(queryDefaults, {
        name: 'server-errors'
        queryText: requestQuery(requestTemplate, appIdJson, inventoryRoleName, 'adjustment', errorPercent)
        dataUnit: 'Percent'
        evaluationRules: errorRules
      })
      union(queryDefaults, {
        name: 'latency-p95'
        queryText: requestQuery(requestTemplate, appIdJson, inventoryRoleName, 'adjustment', latencyP95)
        dataUnit: 'MilliSeconds'
        evaluationRules: latencyRules
      })
    ],
    tuning.syntheticTestsEnabled
      ? [
          union(queryDefaults, {
            name: 'live-test-errors'
            queryText: liveTestErrors(syntheticTemplate, liveTests[1].name)
            dataUnit: 'Percent'
            evaluationRules: errorRules
          })
        ]
      : []
  )
  'public-entry': []
  'inventory-api': [
    union(queryDefaults, {
      name: 'running-pods'
      queryText: podQuery(podTemplate, aks.id, kubernetesNamespace, inventoryServiceName)
      dataUnit: 'Count'
      evaluationRules: podRules
    })
  ]
  'catalog-api': [
    union(queryDefaults, {
      name: 'running-pods'
      queryText: podQuery(podTemplate, aks.id, kubernetesNamespace, catalogServiceName)
      dataUnit: 'Count'
      evaluationRules: podRules
    })
    union(queryDefaults, {
      name: 'server-errors'
      queryText: requestQuery(requestTemplate, appIdJson, catalogRoleName, 'catalog', errorPercent)
      dataUnit: 'Percent'
      evaluationRules: errorRules
    })
  ]
  'front-door': []
  apim: []
  aks: []
  'inventory-sql': []
  'catalog-sql': []
}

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
        empty(logSignals[entity.name])
          ? {}
          : {
              azureLogAnalytics: {
                authenticationSetting: authentication.name
                logAnalyticsWorkspaceResourceId: workspace.id
                signals: logSignals[entity.name]
              }
            }
      )
    }
  }
]

resource relationships 'Microsoft.CloudHealth/healthmodels/relationships@2026-11-01' = [
  for relationship in graph.relationships: {
    parent: healthModel
    name: '${relationship.parent}-to-${relationship.child}'
    properties: {
      parentEntityName: relationship.parent == 'root' ? root.name : relationship.parent
      childEntityName: relationship.child
    }
    dependsOn: [entities]
  }
]

output healthModelResourceId string = healthModel.id
output healthModelPrincipalId string = healthModel.identity.principalId
output syntheticTestNames array = [for test in liveTests: test.name]

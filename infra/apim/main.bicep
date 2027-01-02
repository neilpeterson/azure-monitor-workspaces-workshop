import { WorkshopConfig, labTags } from '../config.bicep'

param config WorkshopConfig
@description('The `result` outputs of the components this one depends on.')
param dependencies object = {}
@description('Premium v2 bootstrap only: the launcher disables public network access after Private Link approval.')
param disablePublicNetworkAccess bool = true

// Developer: external VNet, NSG-restricted to Front Door. Premium v2: internal VNet, reached by Private Link.
var usePrivateLink = config.apim.skuName == 'PremiumV2'
var name = 'apim-${config.deployment.namePrefix}-${uniqueString(resourceGroup().id)}${usePrivateLink ? '-v2' : ''}'
var privateLinkRequestMessage = 'workshop-afd:${dependencies.afd.frontDoorId}'
// Compares the AFD properties.frontDoorId UUID, NOT its ARM resource ID. Limits are calls per renewal period.
var globalPolicy = replace(replace(replace(loadTextContent('global-policy.xml'), '__FRONT_DOOR_ID__', dependencies.afd.frontDoorId), '__RATE_CALLS__', '60'), '__RATE_SECONDS__', '60')

resource apim 'Microsoft.ApiManagement/service@2024-05-01' = {
  name: name
  location: config.deployment.location
  tags: union({ component: 'apim' }, labTags(config))
  sku: {
    name: config.apim.skuName
    capacity: 1
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    publisherEmail: config.apim.publisherEmail
    publisherName: config.apim.publisherName
    virtualNetworkType: usePrivateLink ? 'Internal' : 'External'
    virtualNetworkConfiguration: {
      subnetResourceId: dependencies.network.apimSubnetId
    }
    publicNetworkAccess: usePrivateLink && disablePublicNetworkAccess ? 'Disabled' : 'Enabled'
    // TLS/cipher overrides are classic-tier settings; Premium v2 manages them.
    ...(!usePrivateLink ? {
      customProperties: {
        'Microsoft.WindowsAzure.ApiManagement.Gateway.Security.Protocols.Tls10': 'false'
        'Microsoft.WindowsAzure.ApiManagement.Gateway.Security.Protocols.Tls11': 'false'
        'Microsoft.WindowsAzure.ApiManagement.Gateway.Security.Protocols.Ssl30': 'false'
        'Microsoft.WindowsAzure.ApiManagement.Gateway.Security.Backend.Protocols.Tls10': 'false'
        'Microsoft.WindowsAzure.ApiManagement.Gateway.Security.Backend.Protocols.Tls11': 'false'
        'Microsoft.WindowsAzure.ApiManagement.Gateway.Security.Backend.Protocols.Ssl30': 'false'
        'Microsoft.WindowsAzure.ApiManagement.Gateway.Security.Ciphers.TripleDes168': 'false'
      }
    } : {})
  }
}

resource policy 'Microsoft.ApiManagement/service/policies@2024-05-01' = {
  parent: apim
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: globalPolicy
  }
}

resource inventory 'Microsoft.ApiManagement/service/apis@2024-05-01' = {
  parent: apim
  name: 'inventory'
  properties: {
    displayName: 'Inventory API'
    apiRevision: '1'
    path: ''
    protocols: [
      'https'
    ]
    serviceUrl: 'http://${config.network.ingressIpAddress}'
    subscriptionRequired: false
    format: 'openapi+json'
    value: loadTextContent('inventory.openapi.json')
  }
  dependsOn: [
    policy
  ]
}

resource inventoryPolicy 'Microsoft.ApiManagement/service/apis/policies@2024-05-01' = {
  parent: inventory
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: loadTextContent('api-policy.xml')
  }
}

resource probe 'Microsoft.ApiManagement/service/apis@2024-05-01' = {
  parent: apim
  name: 'edge-health'
  properties: {
    displayName: 'AFD health probe only'
    path: 'edge-health'
    protocols: [
      'https'
    ]
    serviceUrl: 'http://${config.network.ingressIpAddress}'
    subscriptionRequired: false
  }
  dependsOn: [
    policy
  ]
}

resource probeOperation 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = {
  parent: probe
  name: 'probe'
  properties: {
    displayName: 'Inventory readiness'
    method: 'GET'
    urlTemplate: '/'
    responses: [
      {
        statusCode: 200
        description: 'Inventory and its database are ready; Catalog is intentionally excluded.'
      }
      {
        statusCode: 503
        description: 'Inventory is not ready.'
      }
    ]
  }
}

resource probePolicy 'Microsoft.ApiManagement/service/apis/policies@2024-05-01' = {
  parent: probe
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: loadTextContent('probe-policy.xml')
  }
}

resource azureMonitorLogger 'Microsoft.ApiManagement/service/loggers@2024-05-01' = {
  parent: apim
  name: 'azuremonitor'
  properties: {
    loggerType: 'azureMonitor'
    isBuffered: true
  }
}

resource applicationInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: dependencies.monitoring.applicationInsightsName
}

resource telemetryPublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(applicationInsights.id, apim.id, '3913510d-42f4-4e42-8a64-420c390055eb')
  scope: applicationInsights
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '3913510d-42f4-4e42-8a64-420c390055eb')
    principalId: apim.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

// https://learn.microsoft.com/azure/api-management/api-management-howto-app-insights
resource applicationInsightsLogger 'Microsoft.ApiManagement/service/loggers@2024-05-01' = {
  parent: apim
  name: 'applicationinsights'
  properties: {
    loggerType: 'applicationInsights'
    resourceId: applicationInsights.id
    credentials: {
      connectionString: dependencies.monitoring.applicationInsightsConnectionString
      identityClientId: 'SystemAssigned'
    }
    isBuffered: true
  }
  dependsOn: [
    telemetryPublisher
  ]
}

resource traceLogging 'Microsoft.ApiManagement/service/diagnostics@2024-05-01' = {
  parent: apim
  name: 'applicationinsights'
  properties: {
    loggerId: applicationInsightsLogger.id
    alwaysLog: 'allErrors'
    httpCorrelationProtocol: 'W3C'
    logClientIp: false
    sampling: {
      samplingType: 'fixed'
      percentage: 100
    }
    frontend: {
      request: {
        headers: []
        body: {
          bytes: 0
        }
      }
      response: {
        headers: []
        body: {
          bytes: 0
        }
      }
    }
    backend: {
      request: {
        headers: []
        body: {
          bytes: 0
        }
      }
      response: {
        headers: []
        body: {
          bytes: 0
        }
      }
    }
  }
}

resource gatewayLogging 'Microsoft.ApiManagement/service/diagnostics@2024-05-01' = {
  parent: apim
  name: 'azuremonitor'
  properties: {
    loggerId: azureMonitorLogger.id
    alwaysLog: 'allErrors'
    logClientIp: false
    sampling: {
      samplingType: 'fixed'
      percentage: 100
    }
    frontend: {
      request: {
        headers: [
          'X-Request-ID'
          'traceparent'
        ]
        body: {
          bytes: 0
        }
      }
      response: {
        headers: [
          'X-Request-ID'
        ]
        body: {
          bytes: 0
        }
      }
    }
    backend: {
      request: {
        headers: [
          'X-Request-ID'
          'traceparent'
        ]
        body: {
          bytes: 0
        }
      }
      response: {
        headers: [
          'X-Request-ID'
        ]
        body: {
          bytes: 0
        }
      }
    }
  }
}

resource diagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  scope: apim
  name: 'workspace'
  properties: {
    workspaceId: dependencies.monitoring.workspaceResourceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: [
      {
        category: 'GatewayLogs'
        enabled: true
      }
    ]
    metrics: [
      {
        category: 'AllMetrics'
        enabled: true
      }
    ]
  }
}

module privateOrigin '../afd/private-origin.bicep' = if (usePrivateLink) {
  name: 'afd-private-origin'
  params: {
    profileName: dependencies.afd.profileName
    endpointName: dependencies.afd.endpointName
    apimResourceId: apim.id
    apimHostname: '${name}.azure-api.net'
    privateLinkLocation: config.deployment.location
    requestMessage: privateLinkRequestMessage
  }
}

output result object = {
  name: apim.name
  resourceId: apim.id
  gatewayUrl: apim.properties.gatewayUrl
  principalId: apim.identity.principalId
  privateLinkRequestMessage: privateLinkRequestMessage
}

targetScope = 'resourceGroup'

param name string
param location string
param privateNetworkingEnabled bool = true
@allowed(['Developer', 'PremiumV2'])
param skuName string = 'Developer'
@description('Premium v2 bootstrap only: the launcher disables public network access after Private Link approval.')
param disablePublicNetworkAccess bool = true
@description('Dedicated APIM subnet: external/AFD-restricted for Developer, delegated/internal for Premium v2.')
param subnetResourceId string
param publisherEmail string
param publisherName string
@minLength(36)
@maxLength(36)
@description('AFD properties.frontDoorId UUID, NOT its ARM resource ID.')
param frontDoorId string
@description('Private or public IPv4 address of the Inventory Gateway API load balancer. HTTP is a lab-only exception.')
param gatewayIp string
param workspaceResourceId string
@description('Existing Entra-only Application Insights component in this resource group.')
param applicationInsightsName string
@secure()
param applicationInsightsConnectionString string
param environment string
@description('Caller ownership tags, merged over component defaults.')
param tags object = {}
@minValue(1)
param rateLimitCalls int = 60
@minValue(1)
@maxValue(300)
param rateLimitRenewalSeconds int = 60

var globalPolicy = replace(replace(replace(loadTextContent('global-policy.xml'), '__FRONT_DOOR_ID__', frontDoorId), '__RATE_CALLS__', string(rateLimitCalls)), '__RATE_SECONDS__', string(rateLimitRenewalSeconds))

resource apim 'Microsoft.ApiManagement/service@2024-05-01' = {
  name: name
  location: location
  tags: union({
    workshop: 'aks-api-health-model'
    environment: environment
    component: 'apim'
  }, tags)
  sku: {
    name: skuName
    capacity: 1
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    publisherEmail: publisherEmail
    publisherName: publisherName
    virtualNetworkType: privateNetworkingEnabled ? (skuName == 'PremiumV2' ? 'Internal' : 'External') : 'None'
    ...(privateNetworkingEnabled ? { virtualNetworkConfiguration: {
      subnetResourceId: subnetResourceId
    }} : {})
    publicNetworkAccess: privateNetworkingEnabled && skuName == 'PremiumV2' && disablePublicNetworkAccess ? 'Disabled' : 'Enabled'
    // TLS/cipher overrides are classic-tier settings; Premium v2 manages them.
    ...(skuName == 'Developer' ? {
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
    serviceUrl: 'http://${gatewayIp}'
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
    serviceUrl: 'http://${gatewayIp}'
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
  name: applicationInsightsName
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
      connectionString: applicationInsightsConnectionString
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
    workspaceId: workspaceResourceId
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

output resourceId string = apim.id
output gatewayUrl string = apim.properties.gatewayUrl
output principalId string = apim.identity.principalId
output publicIpAddresses array = apim.properties.publicIPAddresses ?? []

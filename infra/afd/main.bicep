import { WorkshopConfig, labTags } from '../config.bicep'

param config WorkshopConfig
@description('The `result` outputs of the components this one depends on.')
param dependencies object = {}

var tags = union({ component: 'afd' }, labTags(config))
// Premium v2 origin/route are deployed with APIM, because Private Link needs the APIM resource ID.
var usePrivateLink = config.apim.skuName == 'PremiumV2'
// Derived, not read from APIM outputs: APIM already depends on this profile's Front Door ID.
var apimName = 'apim-${config.deployment.namePrefix}-${uniqueString(resourceGroup().id)}${usePrivateLink ? '-v2' : ''}'
var apimHostname = '${apimName}.azure-api.net'

resource profile 'Microsoft.Cdn/profiles@2024-09-01' = {
  name: 'afd-${config.deployment.namePrefix}'
  location: 'global'
  tags: tags
  sku: {
    name: 'Premium_AzureFrontDoor'
  }
  properties: {
    originResponseTimeoutSeconds: 60
  }
}

resource endpoint 'Microsoft.Cdn/profiles/afdEndpoints@2024-09-01' = {
  parent: profile
  name: 'afd-${config.deployment.namePrefix}-${uniqueString(resourceGroup().id)}'
  location: 'global'
  tags: tags
  properties: {
    enabledState: 'Enabled'
  }
}

resource originGroup 'Microsoft.Cdn/profiles/originGroups@2024-09-01' = {
  parent: profile
  name: 'apim'
  properties: {
    healthProbeSettings: {
      probePath: '/edge-health'
      probeProtocol: 'Https'
      probeRequestType: 'GET'
      probeIntervalInSeconds: 60
    }
    loadBalancingSettings: {
      sampleSize: 4
      successfulSamplesRequired: 3
      additionalLatencyInMilliseconds: 50
    }
    sessionAffinityState: 'Disabled'
  }
}

resource origin 'Microsoft.Cdn/profiles/originGroups/origins@2024-09-01' = if (!usePrivateLink) {
  parent: originGroup
  name: 'apim'
  properties: {
    hostName: apimHostname
    originHostHeader: apimHostname
    httpsPort: 443
    priority: 1
    weight: 1000
    enabledState: 'Enabled'
    enforceCertificateNameCheck: true
  }
}

resource route 'Microsoft.Cdn/profiles/afdEndpoints/routes@2024-09-01' = if (!usePrivateLink) {
  parent: endpoint
  name: 'inventory'
  properties: {
    originGroup: {
      id: originGroup.id
    }
    supportedProtocols: [
      'Https'
    ]
    patternsToMatch: [
      '/stock'
      '/stock/*'
      '/edge-health'
    ]
    forwardingProtocol: 'HttpsOnly'
    httpsRedirect: 'Enabled'
    linkToDefaultDomain: 'Enabled'
    enabledState: 'Enabled'
    // Omit cacheConfiguration: its presence enables caching, hiding lab failures.
  }
  dependsOn: [
    origin
  ]
}

resource waf 'Microsoft.Network/frontDoorWebApplicationFirewallPolicies@2024-02-01' = {
  name: 'waf${replace(config.deployment.namePrefix, '-', '')}'
  location: 'global'
  tags: tags
  sku: {
    name: 'Premium_AzureFrontDoor'
  }
  properties: {
    policySettings: {
      enabledState: 'Enabled'
      mode: 'Prevention'
      requestBodyCheck: 'Enabled'
    }
    managedRules: {
      managedRuleSets: [
        {
          ruleSetType: 'Microsoft_DefaultRuleSet'
          ruleSetVersion: '2.1'
          ruleSetAction: 'Block'
        }
        {
          ruleSetType: 'Microsoft_BotManagerRuleSet'
          ruleSetVersion: '1.1'
          ruleSetAction: 'Block'
        }
      ]
    }
  }
}

resource wafAssociation 'Microsoft.Cdn/profiles/securityPolicies@2024-09-01' = {
  parent: profile
  name: 'inventory-waf'
  properties: {
    parameters: {
      type: 'WebApplicationFirewall'
      wafPolicy: {
        id: waf.id
      }
      associations: [
        {
          domains: [
            {
              id: endpoint.id
            }
          ]
          patternsToMatch: [
            '/*'
          ]
        }
      ]
    }
  }
}

resource diagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  scope: profile
  name: 'workspace'
  properties: {
    workspaceId: dependencies.monitoring.workspaceResourceId
    logs: [
      {
        category: 'FrontDoorAccessLog'
        enabled: true
      }
      {
        category: 'FrontDoorHealthProbeLog'
        enabled: true
      }
      {
        category: 'FrontDoorWebApplicationFirewallLog'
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

output result object = {
  apimSkuName: config.apim.skuName
  apimResourceId: resourceId('Microsoft.ApiManagement/service', apimName)
  endpointName: endpoint.name
  profileName: profile.name
  profileResourceId: profile.id
  frontDoorId: profile.properties.frontDoorId
  endpointUrl: 'https://${endpoint.properties.hostName}'
}

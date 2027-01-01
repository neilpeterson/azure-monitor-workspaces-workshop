targetScope = 'resourceGroup'

param profileName string
param endpointName string
param apimResourceId string
param apimHostname string
param privateLinkLocation string
param requestMessage string

resource profile 'Microsoft.Cdn/profiles@2024-09-01' existing = {
  name: profileName
}
resource endpoint 'Microsoft.Cdn/profiles/afdEndpoints@2024-09-01' existing = {
  parent: profile
  name: endpointName
}
resource originGroup 'Microsoft.Cdn/profiles/originGroups@2024-09-01' existing = {
  parent: profile
  name: 'apim'
}

resource origin 'Microsoft.Cdn/profiles/originGroups/origins@2024-09-01' = {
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
    sharedPrivateLinkResource: {
      privateLink: { id: apimResourceId }
      groupId: 'Gateway'
      privateLinkLocation: privateLinkLocation
      requestMessage: requestMessage
    }
  }
}

resource route 'Microsoft.Cdn/profiles/afdEndpoints/routes@2024-09-01' = {
  parent: endpoint
  name: 'inventory'
  properties: {
    originGroup: { id: originGroup.id }
    supportedProtocols: ['Https']
    patternsToMatch: ['/stock', '/stock/*', '/edge-health']
    forwardingProtocol: 'HttpsOnly'
    httpsRedirect: 'Enabled'
    linkToDefaultDomain: 'Enabled'
    enabledState: 'Enabled'
  }
  dependsOn: [origin]
}

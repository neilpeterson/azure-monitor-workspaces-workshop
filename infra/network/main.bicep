import { WorkshopConfig, labTags } from '../config.bicep'

param config WorkshopConfig
@description('The `result` outputs of the components this one depends on.')
param dependencies object = {}

var namePrefix = config.deployment.namePrefix
var location = config.deployment.location
var tags = labTags(config)
var aksSubnetPrefix = config.network.aksSubnetPrefix
var apimSubnetPrefix = config.network.apimSubnetPrefix
var privateEndpointSubnetPrefix = config.network.privateEndpointSubnetPrefix
var buildSubnetPrefix = config.network.buildSubnetPrefix
// Optional FirstPartyUsage IP allocation tag, not an NSG rule or resource metadata tag.
var publicIpTag = config.network.?publicIpTag ?? ''
var publicIpTagValue = empty(publicIpTag) || startsWith(publicIpTag, '/') ? publicIpTag : '/${publicIpTag}'

// Classic Developer external VNet requirements:
// https://learn.microsoft.com/azure/api-management/virtual-network-reference
var apimInboundRules = [
  { name: 'FrontDoorHttps', priority: 100, source: 'AzureFrontDoor.Backend', ports: ['443'], protocol: 'Tcp' }
  { name: 'PlatformManagement', priority: 110, source: 'ApiManagement', ports: ['3443'], protocol: 'Tcp' }
  { name: 'PlatformProbes', priority: 120, source: 'AzureLoadBalancer', ports: ['6390', '6391'], protocol: 'Tcp' }
  { name: 'InternalCache', priority: 130, source: apimSubnetPrefix, ports: ['6381-6383'], protocol: 'Tcp' }
  { name: 'RateLimitCounters', priority: 140, source: apimSubnetPrefix, ports: ['4290'], protocol: 'Udp' }
]
var apimOutboundRules = [
  { name: 'PrivateGateway', priority: 100, destination: aksSubnetPrefix, ports: ['80'], protocol: 'Tcp' }
  { name: 'Storage', priority: 110, destination: 'Storage', ports: ['443'], protocol: 'Tcp' }
  { name: 'PlatformSql', priority: 120, destination: 'Sql', ports: ['1433'], protocol: 'Tcp' }
  { name: 'KeyVault', priority: 130, destination: 'AzureKeyVault', ports: ['443'], protocol: 'Tcp' }
  { name: 'Entra', priority: 140, destination: 'AzureActiveDirectory', ports: ['443'], protocol: 'Tcp' }
  { name: 'Monitor', priority: 150, destination: 'AzureMonitor', ports: ['443', '1886'], protocol: 'Tcp' }
  { name: 'Dns', priority: 160, destination: '168.63.129.16', ports: ['53'], protocol: '*' }
  { name: 'InternalCacheOutbound', priority: 170, destination: apimSubnetPrefix, ports: ['6381-6383'], protocol: 'Tcp' }
  { name: 'RateLimitCountersOutbound', priority: 180, destination: apimSubnetPrefix, ports: ['4290'], protocol: 'Udp' }
  // NSGs cannot filter the documented certificate, Windows Update and diagnostic FQDNs.
  { name: 'PlatformHttpsAndCertificateValidation', priority: 190, destination: 'Internet', ports: ['80', '443'], protocol: 'Tcp' }
  { name: 'PlatformTime', priority: 200, destination: 'Internet', ports: ['123'], protocol: 'Udp' }
  { name: 'PlatformActivation', priority: 210, destination: 'AzureCloud', ports: ['1688'], protocol: 'Tcp' }
]

var premiumApimOutboundRules = [
  { name: 'PrivateGateway', priority: 100, destination: aksSubnetPrefix, ports: ['80'], protocol: 'Tcp' }
  { name: 'KeyVault', priority: 130, destination: 'AzureKeyVault', ports: ['443'], protocol: 'Tcp' }
  { name: 'Entra', priority: 140, destination: 'AzureActiveDirectory', ports: ['443'], protocol: 'Tcp' }
  { name: 'Monitor', priority: 150, destination: 'AzureMonitor', ports: ['443'], protocol: 'Tcp' }
  { name: 'Dns', priority: 160, destination: '168.63.129.16', ports: ['53'], protocol: '*' }
  { name: 'InternalPlatform', priority: 170, destination: apimSubnetPrefix, ports: ['*'], protocol: '*' }
]
var privateApim = config.apim.skuName == 'PremiumV2'

resource apimNsg 'Microsoft.Network/networkSecurityGroups@2025-05-01' = {
  name: 'nsg-${namePrefix}-apim'
  location: location
  tags: tags
  properties: {
    securityRules: concat(
      // Premium v2 uses the NSG's default VNet/load-balancer inbound rules, not public AFD sources.
      map(privateApim ? [] : apimInboundRules, rule => {
        name: rule.name
        properties: {
          priority: rule.priority
          direction: 'Inbound'
          access: 'Allow'
          protocol: rule.protocol
          sourcePortRange: '*'
          destinationPortRanges: rule.ports
          sourceAddressPrefix: rule.source
          destinationAddressPrefix: apimSubnetPrefix
        }
      }),
      privateApim ? [] : [{
        name: 'DenyOtherInbound'
        properties: {
          priority: 4000
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourcePortRange: '*'
          destinationPortRange: '*'
          sourceAddressPrefix: '*'
          destinationAddressPrefix: '*'
        }
      }],
      map(privateApim ? premiumApimOutboundRules : apimOutboundRules, rule => {
        name: rule.name
        properties: {
          priority: rule.priority
          direction: 'Outbound'
          access: 'Allow'
          protocol: rule.protocol
          sourcePortRange: '*'
          ...(contains(rule.ports, '*')
            ? { destinationPortRange: '*' }
            : { destinationPortRanges: rule.ports })
          sourceAddressPrefix: apimSubnetPrefix
          destinationAddressPrefix: rule.destination
        }
      }),
      [{
        name: 'DenyOtherOutbound'
        properties: {
          priority: 4000
          direction: 'Outbound'
          access: 'Deny'
          protocol: '*'
          sourcePortRange: '*'
          destinationPortRange: '*'
          sourceAddressPrefix: '*'
          destinationAddressPrefix: '*'
        }
      }]
    )
  }
}

resource aksNsg 'Microsoft.Network/networkSecurityGroups@2025-05-01' = {
  name: 'nsg-${namePrefix}-aks'
  location: location
  tags: tags
  properties: {
    securityRules: [
      {
        name: 'ApimPrivateGateway'
        properties: {
          priority: 100
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: apimSubnetPrefix
          sourcePortRange: '*'
          destinationAddressPrefix: aksSubnetPrefix
          destinationPortRanges: ['80', '30000-32767']
        }
      }
      {
        name: 'GatewayLoadBalancerProbes'
        properties: {
          priority: 110
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: 'AzureLoadBalancer'
          sourcePortRange: '*'
          destinationAddressPrefix: aksSubnetPrefix
          destinationPortRanges: ['80', '15021', '30000-32767']
        }
      }
      {
        // Override AllowVnetInBound; the Gateway Service must also restrict source ranges.
        name: 'DenyOtherGatewaySources'
        properties: {
          priority: 120
          direction: 'Inbound'
          access: 'Deny'
          protocol: 'Tcp'
          sourceAddressPrefix: '*'
          sourcePortRange: '*'
          destinationAddressPrefix: aksSubnetPrefix
          destinationPortRanges: ['80', '30000-32767']
        }
      }
    ]
  }
}

resource buildOutboundIp 'Microsoft.Network/publicIPAddresses@2025-05-01' = {
  // Allocate a new address when enabling/changing the tag; do not retag an allocated IP.
  name: empty(publicIpTag) ? 'pip-${namePrefix}-build' : 'pip-${namePrefix}-build-${uniqueString(publicIpTag)}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    publicIPAllocationMethod: 'Static'
    ipTags: empty(publicIpTag) ? [] : [{ ipTagType: 'FirstPartyUsage', tag: publicIpTagValue }]
  }
}

resource buildNat 'Microsoft.Network/natGateways@2025-05-01' = {
  name: 'nat-${namePrefix}-build'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    publicIpAddresses: [{ id: buildOutboundIp.id }]
  }
}

var buildOutboundRules = [
  { name: 'PrivateRegistry', priority: 100, destination: privateEndpointSubnetPrefix, ports: ['443'], protocol: 'Tcp' }
  { name: 'Dns', priority: 110, destination: '168.63.129.16', ports: ['53'], protocol: '*' }
  // Package feeds, base images, and ACR Tasks service dependencies use public HTTPS.
  { name: 'BuildDependencies', priority: 120, destination: 'Internet', ports: ['80', '443'], protocol: 'Tcp' }
  { name: 'PoolDiagnostics', priority: 130, destination: 'AzureMonitor', ports: ['12000'], protocol: 'Tcp' }
]

resource buildNsg 'Microsoft.Network/networkSecurityGroups@2025-05-01' = {
  name: 'nsg-${namePrefix}-build'
  location: location
  tags: tags
  properties: {
    securityRules: concat(
      [{
        name: 'DenyInbound'
        properties: {
          priority: 4000
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourcePortRange: '*'
          destinationPortRange: '*'
          sourceAddressPrefix: '*'
          destinationAddressPrefix: '*'
        }
      }],
      map(buildOutboundRules, rule => {
        name: rule.name
        properties: {
          priority: rule.priority
          direction: 'Outbound'
          access: 'Allow'
          protocol: rule.protocol
          sourcePortRange: '*'
          destinationPortRanges: rule.ports
          sourceAddressPrefix: buildSubnetPrefix
          destinationAddressPrefix: rule.destination
        }
      }),
      [{
        name: 'DenyOtherOutbound'
        properties: {
          priority: 4000
          direction: 'Outbound'
          access: 'Deny'
          protocol: '*'
          sourcePortRange: '*'
          destinationPortRange: '*'
          sourceAddressPrefix: '*'
          destinationAddressPrefix: '*'
        }
      }]
    )
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2025-05-01' = {
  name: 'vnet-${namePrefix}'
  location: location
  tags: tags
  properties: {
    addressSpace: {
      addressPrefixes: [config.network.vnetAddressPrefix]
    }
    subnets: [
      {
        name: 'aks'
        properties: {
          addressPrefix: aksSubnetPrefix
          networkSecurityGroup: { id: aksNsg.id }
          defaultOutboundAccess: false
        }
      }
      {
        name: 'apim'
        properties: {
          addressPrefix: apimSubnetPrefix
          networkSecurityGroup: { id: apimNsg.id }
          defaultOutboundAccess: false
          natGateway: { id: buildNat.id }
          serviceEndpoints: privateApim ? [] : [{ service: 'Microsoft.Storage' }]
          delegations: privateApim ? [{
            name: 'apim'
            properties: { serviceName: 'Microsoft.ApiManagement/service' }
          }] : []
        }
      }
      {
        name: 'acr-build'
        properties: {
          addressPrefix: buildSubnetPrefix
          networkSecurityGroup: { id: buildNsg.id }
          natGateway: { id: buildNat.id }
          defaultOutboundAccess: false
        }
      }
      {
        name: 'private-endpoints'
        properties: {
          addressPrefix: privateEndpointSubnetPrefix
          privateEndpointNetworkPolicies: 'Disabled'
          defaultOutboundAccess: false
        }
      }
    ]
  }
}

var dnsZoneNames = ['privatelink${environment().suffixes.sqlServerHostname}', 'privatelink.azurecr.io']

resource privateDnsZones 'Microsoft.Network/privateDnsZones@2024-06-01' = [for zoneName in dnsZoneNames: {
  name: zoneName
  location: 'global'
  tags: tags
}]

resource privateDnsLinks 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = [for (zoneName, i) in dnsZoneNames: {
  parent: privateDnsZones[i]
  name: 'link-${namePrefix}'
  location: 'global'
  tags: tags
  properties: {
    registrationEnabled: false
    virtualNetwork: { id: vnet.id }
  }
}]

resource vnetDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'workspace'
  scope: vnet
  properties: {
    workspaceId: dependencies.monitoring.workspaceResourceId
    logs: [{ categoryGroup: 'allLogs', enabled: true }]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

output result object = {
  apimSkuName: config.apim.skuName
  aksSubnetId: '${vnet.id}/subnets/aks'
  apimSubnetId: '${vnet.id}/subnets/apim'
  privateEndpointSubnetId: '${vnet.id}/subnets/private-endpoints'
  buildSubnetId: '${vnet.id}/subnets/acr-build'
  sqlPrivateDnsZoneResourceId: privateDnsZones[0].id
  acrPrivateDnsZoneResourceId: privateDnsZones[1].id
  aksSubnetPrefix: aksSubnetPrefix
  apimSubnetPrefix: apimSubnetPrefix
  privateEndpointSubnetPrefix: privateEndpointSubnetPrefix
}

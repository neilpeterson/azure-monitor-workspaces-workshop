targetScope = 'resourceGroup'

param name string
param location string
param privateNetworkingEnabled bool = true
@description('Optional FirstPartyUsage allocation tag. Uses an explicit outbound IP when set.')
param publicIpTag string = ''
param aksSubnetResourceId string
param acrResourceId string
@description('Single developer public IPv4 address without CIDR suffix. The launcher must validate it.')
@minLength(7)
@maxLength(15)
param developerIpAddress string
param operatorPrincipalId string
@allowed(['User', 'Group', 'ServicePrincipal'])
param operatorPrincipalType string = 'User'
param workspaceResourceId string
@description('Log Analytics region; the Container Insights DCR must be colocated with its workspace.')
param workspaceLocation string = location
@description('Region-supported Kubernetes minor/patch selected explicitly by the operator.')
@minLength(4)
param kubernetesVersion string
param tags object = {}
param nodeVmSize string = 'Standard_D4s_v5'
@minValue(2)
@maxValue(10)
param nodeCount int = 2
param podCidr string = '10.44.0.0/16'
param serviceCidr string = '10.43.0.0/16'
param dnsServiceIp string = '10.43.0.10'

var publicIpTagValue = empty(publicIpTag) || startsWith(publicIpTag, '/') ? publicIpTag : '/${publicIpTag}'
var explicitOutboundIp = !privateNetworkingEnabled || !empty(publicIpTag)

resource registry 'Microsoft.ContainerRegistry/registries@2025-11-01' existing = {
  name: last(split(acrResourceId, '/'))
  scope: resourceGroup(split(acrResourceId, '/')[2], split(acrResourceId, '/')[4])
}

resource controlPlaneIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: 'id-${name}-control-plane'
  location: location
  tags: tags
}

resource kubeletIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: 'id-${name}-kubelet'
  location: location
  tags: tags
}

resource outboundIp 'Microsoft.Network/publicIPAddresses@2025-05-01' = if (explicitOutboundIp) {
  name: empty(publicIpTag) ? 'pip-${name}-outbound' : 'pip-${name}-outbound-${uniqueString(publicIpTag)}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    publicIPAllocationMethod: 'Static'
    ipTags: empty(publicIpTag) ? [] : [{ ipTagType: 'FirstPartyUsage', tag: publicIpTagValue }]
  }
}

resource outboundIpAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (explicitOutboundIp) {
  name: guid(outboundIp!.id, controlPlaneIdentity.id, 'NetworkContributor')
  scope: outboundIp
  properties: {
    principalId: controlPlaneIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4d97b98b-1d4f-4787-a291-c67834d212e7')
  }
}

resource gatewayIp 'Microsoft.Network/publicIPAddresses@2025-05-01' = if (!privateNetworkingEnabled) {
  name: empty(publicIpTag) ? 'pip-${name}-gateway' : 'pip-${name}-gateway-${uniqueString(publicIpTag)}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    publicIPAllocationMethod: 'Static'
    ipTags: empty(publicIpTag) ? [] : [{ ipTagType: 'FirstPartyUsage', tag: publicIpTagValue }]
  }
}

resource gatewayIpAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!privateNetworkingEnabled) {
  name: guid(gatewayIp!.id, controlPlaneIdentity.id, 'NetworkContributor')
  scope: gatewayIp
  properties: {
    principalId: controlPlaneIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4d97b98b-1d4f-4787-a291-c67834d212e7')
  }
}

module subnetAccess './subnet-access.bicep' = if (privateNetworkingEnabled) {
  name: '${name}-subnet-access'
  scope: resourceGroup(
    privateNetworkingEnabled ? split(aksSubnetResourceId, '/')[2] : subscription().subscriptionId,
    privateNetworkingEnabled ? split(aksSubnetResourceId, '/')[4] : resourceGroup().name
  )
  params: {
    virtualNetworkName: privateNetworkingEnabled ? split(aksSubnetResourceId, '/')[8] : ''
    subnetName: privateNetworkingEnabled ? split(aksSubnetResourceId, '/')[10] : ''
    principalId: controlPlaneIdentity.properties.principalId
  }
}

resource kubeletIdentityAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(kubeletIdentity.id, controlPlaneIdentity.id, 'ManagedIdentityOperator')
  scope: kubeletIdentity
  properties: {
    principalId: controlPlaneIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'f1a07417-d97a-45cb-824c-7a7467783830')
  }
}

module registryPull './registry-access.bicep' = {
  name: '${name}-registry-access'
  scope: resourceGroup(split(acrResourceId, '/')[2], split(acrResourceId, '/')[4])
  params: {
    registryName: registry.name
    principalId: kubeletIdentity.properties.principalId
  }
}

resource cluster 'Microsoft.ContainerService/managedClusters@2026-02-01' = {
  name: name
  location: location
  tags: tags
  sku: { name: 'Base', tier: 'Standard' }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${controlPlaneIdentity.id}': {} }
  }
  properties: {
    kubernetesVersion: kubernetesVersion
    nodeResourceGroup: 'rg-${name}-nodes'
    dnsPrefix: name
    enableRBAC: true
    disableLocalAccounts: true
    aadProfile: {
      managed: true
      enableAzureRBAC: true
      tenantID: tenant().tenantId
    }
    apiServerAccessProfile: {
      enablePrivateCluster: false
      authorizedIPRanges: ['${developerIpAddress}/32']
    }
    oidcIssuerProfile: { enabled: true }
    securityProfile: { workloadIdentity: { enabled: true } }
    identityProfile: {
      kubeletidentity: {
        resourceId: kubeletIdentity.id
        clientId: kubeletIdentity.properties.clientId
        objectId: kubeletIdentity.properties.principalId
      }
    }
    agentPoolProfiles: [{
      name: 'system'
      mode: 'System'
      type: 'VirtualMachineScaleSets'
      count: nodeCount
      vmSize: nodeVmSize
      osType: 'Linux'
      osSKU: 'AzureLinux'
      osDiskType: 'Managed'
      osDiskSizeGB: 64
      maxPods: 60
      ...(privateNetworkingEnabled ? { vnetSubnetID: aksSubnetResourceId } : {})
      enableNodePublicIP: false
      upgradeSettings: { maxSurge: '1' }
    }]
    networkProfile: {
      networkPlugin: 'azure'
      networkPluginMode: 'overlay'
      networkDataplane: 'cilium'
      networkPolicy: 'cilium'
      podCidr: podCidr
      serviceCidr: serviceCidr
      dnsServiceIP: dnsServiceIp
      loadBalancerSku: 'standard'
      outboundType: 'loadBalancer'
      loadBalancerProfile: explicitOutboundIp
        ? { outboundIPs: { publicIPs: [{ id: outboundIp!.id }] } }
        : { managedOutboundIPs: { count: 1 } }
    }
    autoUpgradeProfile: {
      upgradeChannel: 'patch'
      nodeOSUpgradeChannel: 'NodeImage'
    }
    // Stable ARM support, not the retired NGINX ingress path:
    // https://learn.microsoft.com/azure/templates/microsoft.containerservice/2026-02-01/managedclusters
    ingressProfile: {
      gatewayAPI: { installation: 'Standard' }
      webAppRouting: {
        enabled: true
        nginx: { defaultIngressControllerType: 'None' }
        gatewayAPIImplementations: { appRoutingIstio: { mode: 'Enabled' } }
      }
    }
    addonProfiles: {
      omsagent: {
        enabled: true
        config: {
          logAnalyticsWorkspaceResourceID: workspaceResourceId
          useAADAuth: 'true'
        }
      }
    }
  }
  dependsOn: [subnetAccess, kubeletIdentityAccess, registryPull, outboundIpAccess, gatewayIpAccess]
}

resource operatorAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(cluster.id, operatorPrincipalId, 'AksRbacClusterAdmin')
  scope: cluster
  properties: {
    principalId: operatorPrincipalId
    principalType: operatorPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'b1ff04bb-8a4e-4dc4-8eb5-8693973ce19b')
  }
}

resource operatorCredentials 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(cluster.id, operatorPrincipalId, 'AksClusterUser')
  scope: cluster
  properties: {
    principalId: operatorPrincipalId
    principalType: operatorPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4abbcc35-e782-43d8-92c5-2d3f1bd2253f')
  }
}

resource diagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'workspace'
  scope: cluster
  properties: {
    workspaceId: workspaceResourceId
    logAnalyticsDestinationType: 'Dedicated'
    // Exclude kube-audit and kube-audit-admin, which may capture workload request bodies.
    logs: [
      { category: 'kube-apiserver', enabled: true }
      { category: 'kube-controller-manager', enabled: true }
      { category: 'kube-scheduler', enabled: true }
      { category: 'cluster-autoscaler', enabled: true }
      { category: 'guard', enabled: true }
    ]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

var containerInsightsStreams = [
  'Microsoft-ContainerLogV2'
  'Microsoft-KubePodInventory'
  'Microsoft-KubeEvents'
  'Microsoft-KubeNodeInventory'
]

resource containerInsights 'Microsoft.Insights/dataCollectionRules@2023-03-11' = {
  name: 'dcr-${name}-containers'
  location: workspaceLocation
  tags: tags
  kind: 'Linux'
  properties: {
    dataSources: {
      extensions: [{
        name: 'ContainerInsightsExtension'
        extensionName: 'ContainerInsights'
        streams: containerInsightsStreams
        extensionSettings: {
          dataCollectionSettings: {
            interval: '1m'
            namespaceFilteringMode: 'Off'
            enableContainerLogV2: true
          }
        }
      }]
    }
    destinations: {
      logAnalytics: [{ name: 'workspace', workspaceResourceId: workspaceResourceId }]
    }
    dataFlows: [{ streams: containerInsightsStreams, destinations: ['workspace'] }]
  }
}

resource containerInsightsAssociation 'Microsoft.Insights/dataCollectionRuleAssociations@2023-03-11' = {
  name: 'ContainerInsightsExtension'
  scope: cluster
  properties: { dataCollectionRuleId: containerInsights.id }
}

output resourceId string = cluster.id
output name string = cluster.name
output oidcIssuerUrl string = cluster.properties.oidcIssuerProfile.issuerURL
output kubeletPrincipalId string = kubeletIdentity.properties.principalId
output controlPlanePrincipalId string = controlPlaneIdentity.properties.principalId
output nodeResourceGroup string = cluster.properties.nodeResourceGroup
output gatewayClassName string = 'approuting-istio'
output outboundIpAddress string = explicitOutboundIp ? outboundIp!.properties.ipAddress! : ''
output gatewayPublicIpAddress string = privateNetworkingEnabled ? '' : gatewayIp!.properties.ipAddress!
output gatewayPublicIpName string = privateNetworkingEnabled ? '' : gatewayIp!.name
output gatewayPublicIpResourceGroup string = privateNetworkingEnabled ? '' : resourceGroup().name

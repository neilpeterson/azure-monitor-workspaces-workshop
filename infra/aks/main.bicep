import { WorkshopConfig, labTags } from '../config.bicep'

param config WorkshopConfig
@description('The `result` outputs of the components this one depends on.')
param dependencies object = {}

var name = 'aks-${config.deployment.namePrefix}'
var location = config.deployment.location
var tags = labTags(config)
var workspaceResourceId = dependencies.monitoring.workspaceResourceId
var operatorPrincipalId = config.aks.adminGroupObjectIds[0]
// Optional FirstPartyUsage IP allocation tag, not an NSG rule or resource metadata tag.
var publicIpTag = config.network.?publicIpTag ?? ''
var publicIpTagValue = empty(publicIpTag) || startsWith(publicIpTag, '/') ? publicIpTag : '/${publicIpTag}'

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

resource outboundIp 'Microsoft.Network/publicIPAddresses@2025-05-01' = if (!empty(publicIpTag)) {
  name: 'pip-${name}-outbound-${uniqueString(publicIpTag)}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    publicIPAllocationMethod: 'Static'
    ipTags: [{ ipTagType: 'FirstPartyUsage', tag: publicIpTagValue }]
  }
}

resource outboundIpAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(publicIpTag)) {
  name: guid(outboundIp!.id, controlPlaneIdentity.id, 'NetworkContributor')
  scope: outboundIp
  properties: {
    principalId: controlPlaneIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4d97b98b-1d4f-4787-a291-c67834d212e7')
  }
}

// The next two are modules because their role-assignment names use a principal ID known only after the identities exist.
module subnetAccess './subnet-access.bicep' = {
  name: '${name}-subnet-access'
  params: {
    virtualNetworkName: split(dependencies.network.aksSubnetId, '/')[8]
    subnetName: split(dependencies.network.aksSubnetId, '/')[10]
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
  params: {
    registryName: dependencies.acr.registryName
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
    kubernetesVersion: config.aks.kubernetesVersion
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
      authorizedIPRanges: [config.developerAccess.publicIpv4Cidr]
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
      count: config.aks.nodeCount
      vmSize: config.aks.nodeVmSize
      osType: 'Linux'
      osSKU: 'AzureLinux'
      osDiskType: 'Managed'
      osDiskSizeGB: 64
      maxPods: 60
      vnetSubnetID: dependencies.network.aksSubnetId
      enableNodePublicIP: false
      upgradeSettings: { maxSurge: '1' }
    }]
    networkProfile: {
      networkPlugin: 'azure'
      networkPluginMode: 'overlay'
      networkDataplane: 'cilium'
      networkPolicy: 'cilium'
      podCidr: config.network.podCidr
      serviceCidr: config.network.serviceCidr
      dnsServiceIP: config.network.dnsServiceIp
      loadBalancerSku: 'standard'
      outboundType: 'loadBalancer'
      loadBalancerProfile: empty(publicIpTag)
        ? { managedOutboundIPs: { count: 1 } }
        : { outboundIPs: { publicIPs: [{ id: outboundIp!.id }] } }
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
  dependsOn: [subnetAccess, kubeletIdentityAccess, registryPull, outboundIpAccess]
}

resource operatorAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(cluster.id, operatorPrincipalId, 'AksRbacClusterAdmin')
  scope: cluster
  properties: {
    principalId: operatorPrincipalId
    principalType: 'Group'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'b1ff04bb-8a4e-4dc4-8eb5-8693973ce19b')
  }
}

resource operatorCredentials 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(cluster.id, operatorPrincipalId, 'AksClusterUser')
  scope: cluster
  properties: {
    principalId: operatorPrincipalId
    principalType: 'Group'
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
  // The Container Insights DCR must be colocated with its workspace.
  location: dependencies.monitoring.location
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

output result object = {
  clusterName: cluster.name
  resourceId: cluster.id
  oidcIssuerUrl: cluster.properties.oidcIssuerProfile.issuerURL
  gatewayClassName: 'approuting-istio'
}

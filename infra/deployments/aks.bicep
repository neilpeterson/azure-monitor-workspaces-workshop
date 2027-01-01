import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

module aks '../aks/main.bicep' = {
  name: 'aks-resources'
  params: {
    name: 'aks-${config.deployment.namePrefix}'
    location: config.deployment.location
    privateNetworkingEnabled: config.network.?privateNetworkingEnabled ?? true
    publicIpTag: config.network.?publicIpTag ?? ''
    aksSubnetResourceId: dependencies.network.aksSubnetId
    acrResourceId: dependencies.acr.resourceId
    developerIpAddress: split(config.developerAccess.publicIpv4Cidr, '/')[0]
    operatorPrincipalId: config.aks.adminGroupObjectIds[0]
    operatorPrincipalType: 'Group'
    kubernetesVersion: config.aks.kubernetesVersion
    nodeVmSize: config.aks.nodeVmSize
    nodeCount: config.aks.nodeCount
    workspaceResourceId: dependencies.monitoring.workspaceResourceId
    workspaceLocation: dependencies.monitoring.location
    podCidr: config.network.podCidr
    serviceCidr: config.network.serviceCidr
    dnsServiceIp: config.network.dnsServiceIp
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

output result object = {
  clusterName: aks.outputs.name
  resourceId: aks.outputs.resourceId
  oidcIssuerUrl: aks.outputs.oidcIssuerUrl
  kubeletPrincipalId: aks.outputs.kubeletPrincipalId
  controlPlanePrincipalId: aks.outputs.controlPlanePrincipalId
  nodeResourceGroup: aks.outputs.nodeResourceGroup
  gatewayClassName: aks.outputs.gatewayClassName
  outboundIpAddress: aks.outputs.outboundIpAddress
  gatewayPublicIpAddress: aks.outputs.gatewayPublicIpAddress
  gatewayPublicIpName: aks.outputs.gatewayPublicIpName
  gatewayPublicIpResourceGroup: aks.outputs.gatewayPublicIpResourceGroup
}

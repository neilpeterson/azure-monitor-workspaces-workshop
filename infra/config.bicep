@export()
type WorkshopConfig = {
  deployment: {
    subscriptionId: string
    tenantId: string
    location: string
    resourceGroupName: string
    namePrefix: string
    environmentName: string
    protectedResourceGroupNames: string[]?
    protectedClusterNames: string[]?
  }
  tags: {
    *: string
  }
  developerAccess: {
    publicIpv4Cidr: string
    principalObjectId: string
  }
  network: {
    publicIpTag: string?
    publicIpTagAllowedLocations: string[]?
    vnetAddressPrefix: string
    aksSubnetPrefix: string
    apimSubnetPrefix: string
    privateEndpointSubnetPrefix: string
    buildSubnetPrefix: string
    ingressIpAddress: string
    sqlPrivateEndpointIpAddress: string
    serviceCidr: string
    dnsServiceIp: string
    podCidr: string
  }
  aks: {
    @minLength(4)
    kubernetesVersion: string
    adminGroupObjectIds: string[]
    nodeVmSize: string
    @minValue(2)
    @maxValue(10)
    nodeCount: int
  }
  monitoring: {
    @minValue(30)
    @maxValue(730)
    retentionInDays: int
  }
  sqlAdmin: {
    displayName: string
    objectId: string
    principalType: 'User' | 'Group' | 'Application'
  }
  apim: {
    skuName: 'Developer' | 'PremiumV2'
    publisherName: string
    publisherEmail: string
    backendTransport: 'http'
  }
  sreAgent: {
    name: string
    location: string
    @minLength(1)
    modelProvider: string
    operatorObjectId: string
  }
  healthModel: {
    location: string
    settings: {
      errorDegradedPercent: int?
      errorUnhealthyPercent: int?
      latencyDegradedMs: int?
      latencyUnhealthyMs: int?
      capacityDegradedPercent: int?
      capacityUnhealthyPercent: int?
      dtuDegradedPercent: int?
      dtuUnhealthyPercent: int?
      minimumRunningPods: int?
      windowMinutes: int?
      ingestionDelayMinutes: int?
      refreshMinutes: int?
      minimumSamples: int?
      syntheticReadEnabled: bool?
      syntheticLocations: string[]?
    }?
  }
}

@export()
@description('Ownership tags for every lab resource. The launcher checks workshop and environment before changing a resource group.')
func labTags(config WorkshopConfig) object => union(config.tags, {
  workshop: 'aks-health-model-lab'
  environment: config.deployment.environmentName
})

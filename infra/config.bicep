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
    privateNetworkingEnabled: bool?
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
    kubernetesVersion: string
    adminGroupObjectIds: string[]
    nodeVmSize: string
    nodeCount: int
  }
  monitoring: {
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
      windowMinutes: int?
      ingestionDelayMinutes: int?
      refreshMinutes: int?
      minimumSamples: int?
      syntheticReadEnabled: bool?
      syntheticLocations: string[]?
    }?
  }
}

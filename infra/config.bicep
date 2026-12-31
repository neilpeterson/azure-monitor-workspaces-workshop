@export()
type WorkshopConfig = {
  deployment: {
    subscriptionId: string
    tenantId: string
    location: string
    resourceGroupName: string
    namePrefix: string
    environmentName: string
    monthlyBudgetAmount: string
    budgetCurrency: string
  }
  tags: {
    *: string
  }
  developerAccess: {
    publicIpv4Cidr: string
    principalObjectId: string
  }
  network: {
    vnetAddressPrefix: string
    aksSubnetPrefix: string
    apimSubnetPrefix: string
    privateEndpointSubnetPrefix: string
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
  auth: {
    apiAudience: string
    delegatedScope: string
    publicClientAppId: string
    allowedUserObjectIds: string[]
  }
  apim: {
    skuName: 'Developer'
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
  }
}

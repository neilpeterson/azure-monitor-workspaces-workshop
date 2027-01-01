using none

// Copy environment-specific overrides into local.bicepparam. Never add tokens.
param config = {
  deployment: {
    subscriptionId: '<SUBSCRIPTION_ID>'
    tenantId: '<TENANT_ID>'
    location: '<AZURE_REGION>'
    resourceGroupName: '<RESOURCE_GROUP_NAME>'
    namePrefix: '<NAME_PREFIX>'
    environmentName: '<ENVIRONMENT_NAME>'
    // Set existing shared-resource exclusions only in ignored local overrides.
    protectedResourceGroupNames: []
    protectedClusterNames: []
  }
  tags: {
    owner: '<OWNER>'
    project: 'azure-monitor-health-model-workshop'
    environment: '<ENVIRONMENT_NAME>'
  }
  developerAccess: {
    publicIpv4Cidr: '<DEVELOPER_PUBLIC_IPV4>/32'
    principalObjectId: '<DEVELOPER_ENTRA_OBJECT_ID>'
  }
  network: {
    privateNetworkingEnabled: true
    // Optional FirstPartyUsage allocation tag; set the real value only in local overrides.
    publicIpTag: ''
    publicIpTagAllowedLocations: ['centralus', 'eastus', 'eastus2']
    vnetAddressPrefix: '10.42.0.0/16'
    aksSubnetPrefix: '10.42.0.0/22'
    apimSubnetPrefix: '10.42.4.0/24'
    privateEndpointSubnetPrefix: '10.42.5.0/24'
    buildSubnetPrefix: '10.42.6.0/24'
    ingressIpAddress: '10.42.0.20'
    sqlPrivateEndpointIpAddress: '10.42.5.10'
    serviceCidr: '10.43.0.0/16'
    dnsServiceIp: '10.43.0.10'
    podCidr: '10.44.0.0/16'
  }
  aks: {
    kubernetesVersion: '<SUPPORTED_AKS_VERSION>'
    adminGroupObjectIds: [
      '<AKS_ADMIN_ENTRA_GROUP_OBJECT_ID>'
    ]
    nodeVmSize: 'Standard_D4s_v5'
    nodeCount: 2
  }
  monitoring: {
    retentionInDays: 30
  }
  sqlAdmin: {
    displayName: '<SQL_ENTRA_ADMIN_NAME>'
    objectId: '<SQL_ENTRA_ADMIN_OBJECT_ID>'
    principalType: 'User'
  }
  apim: {
    // Public networking requires Developer. Private networking supports Developer or PremiumV2.
    skuName: 'Developer'
    publisherName: '<APIM_PUBLISHER_NAME>'
    publisherEmail: '<APIM_PUBLISHER_EMAIL>'
    backendTransport: 'http'
  }
  sreAgent: {
    name: '<SRE_AGENT_NAME>'
    location: '<SRE_AGENT_REGION>'
    modelProvider: '<SRE_AGENT_MODEL_PROVIDER>'
    operatorObjectId: '<SRE_AGENT_OPERATOR_OBJECT_ID>'
  }
  healthModel: {
    location: '<HEALTH_MODEL_REGION>'
    // Optional overrides; defaults live in infra/health-model/settings.json.
    settings: {}
  }
}

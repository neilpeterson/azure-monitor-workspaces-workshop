using none
extends './base.bicepparam'

// Copy to an ignored local file, fill placeholders, and use a NEW resource group.
param config = {
  ...base.config
  deployment: {
    ...base.config.deployment
    subscriptionId: '<SUBSCRIPTION_ID>'
    tenantId: '<TENANT_ID>'
    location: '<AZURE_REGION>'
    resourceGroupName: '<NEW_PUBLIC_LAB_RESOURCE_GROUP>'
    namePrefix: '<NEW_PUBLIC_LAB_PREFIX>'
    environmentName: '<ENVIRONMENT_NAME>'
  }
  tags: {
    ...base.config.tags
    owner: '<OWNER>'
    environment: '<ENVIRONMENT_NAME>'
  }
  developerAccess: {
    publicIpv4Cidr: '<YOUR_PUBLIC_IPV4>/32'
    principalObjectId: '<DEVELOPER_ENTRA_OBJECT_ID>'
  }
  network: {
    ...base.config.network
    privateNetworkingEnabled: false
  }
  apim: {
    ...base.config.apim
    skuName: 'Developer'
    publisherName: '<PUBLISHER_NAME>'
    publisherEmail: '<PUBLISHER_EMAIL>'
  }
  aks: {
    ...base.config.aks
    kubernetesVersion: '<REGION_SUPPORTED_AKS_VERSION>'
    adminGroupObjectIds: ['<AKS_ADMIN_ENTRA_GROUP_OBJECT_ID>']
  }
  sqlAdmin: {
    displayName: '<SQL_ENTRA_ADMIN_NAME>'
    objectId: '<SQL_ENTRA_ADMIN_OBJECT_ID>'
    principalType: 'User'
  }
  sreAgent: {
    ...base.config.sreAgent
    name: '<SRE_AGENT_NAME>'
    location: '<SRE_AGENT_REGION>'
    operatorObjectId: '<SRE_AGENT_OPERATOR_OBJECT_ID>'
  }
  healthModel: {
    ...base.config.healthModel
    location: '<HEALTH_MODEL_REGION>'
  }
}

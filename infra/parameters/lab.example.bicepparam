using none
extends './base.bicepparam'

param config = {
  ...base.config
  deployment: {
    ...base.config.deployment
    subscriptionId: '<SUBSCRIPTION_ID>'
    tenantId: '<TENANT_ID>'
    location: '<AZURE_REGION>'
    resourceGroupName: '<NEW_WORKSHOP_RESOURCE_GROUP>'
    namePrefix: '<LOWERCASE_UNIQUE_PREFIX>'
    environmentName: 'msft-lab'
  }
  tags: {
    ...base.config.tags
    owner: '<OWNER>'
    environment: 'msft-lab'
  }
  developerAccess: {
    publicIpv4Cidr: '<YOUR_PUBLIC_IPV4>/32'
    principalObjectId: '<DEVELOPER_ENTRA_OBJECT_ID>'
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
  auth: {
    apiAudience: '<API_AUDIENCE>'
    delegatedScope: '<DELEGATED_SCOPE_NAME>'
    publicClientAppId: '<PUBLIC_CLIENT_APP_ID>'
    allowedUserObjectIds: ['<ALLOWED_USER_OBJECT_ID>']
  }
  apim: {
    ...base.config.apim
    publisherName: '<PUBLISHER_NAME>'
    publisherEmail: '<PUBLISHER_EMAIL>'
  }
  sreAgent: {
    ...base.config.sreAgent
    name: '<SRE_AGENT_NAME>'
    location: '<SRE_AGENT_REGION>'
    operatorObjectId: '<SRE_AGENT_OPERATOR_OBJECT_ID>'
  }
}

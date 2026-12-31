using none

// Planning scaffold. Deployment preflight must reject unresolved placeholders.
param config = {
  deployment: {
    subscriptionId: '<SUBSCRIPTION_ID>'
    tenantId: '<TENANT_ID>'
    location: '<AZURE_REGION>'
    resourceGroupName: '<RESOURCE_GROUP_NAME>'
    namePrefix: '<NAME_PREFIX>'
    environmentName: '<ENVIRONMENT_NAME>'
    monthlyBudgetAmount: '<MONTHLY_BUDGET_AMOUNT>'
    budgetCurrency: '<BUDGET_CURRENCY>'
  }
  tags: {
    owner: '<OWNER>'
    project: 'azure-monitor-health-model-workshop'
    environment: '<ENVIRONMENT_NAME>'
  }
  developerAccess: {
    publicIpv4Cidr: '<DEVELOPER_PUBLIC_IPV4>/32'
  }
  sqlAdmin: {
    displayName: '<SQL_ENTRA_ADMIN_NAME>'
    objectId: '<SQL_ENTRA_ADMIN_OBJECT_ID>'
    principalType: 'User'
  }
  auth: {
    apiAudience: '<API_AUDIENCE>'
    delegatedScope: '<DELEGATED_SCOPE>'
    publicClientAppId: '<PUBLIC_CLIENT_APP_ID>'
  }
  apim: {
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
}

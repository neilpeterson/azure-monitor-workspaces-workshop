using none
extends './base.bicepparam'

// Copy to local.bicepparam (ignored by Git) and replace every <PLACEHOLDER>.
// This file is for settings, never tokens or secrets.

// Who you are
var myEmail = '<YOUR_EMAIL>'
// Your user object ID in this tenant, not an application/client ID.
var myObjectId = '<YOUR_ENTRA_OBJECT_ID>'
// Current workstation egress IPv4 address; update it if your network or VPN changes.
var myPublicIp = '<YOUR_PUBLIC_IPV4>'
// A dedicated Entra group containing your user, not your user object ID.
var aksAdminGroupId = '<AKS_ADMIN_ENTRA_GROUP_OBJECT_ID>'

// Where the lab goes: always a new resource group
var subscriptionId = '<SUBSCRIPTION_ID>'
var tenantId = '<TENANT_ID>'
var location = '<AZURE_REGION>'
var resourceGroupName = '<NEW_WORKSHOP_RESOURCE_GROUP>'
// 3-21 lowercase letters, digits or hyphens.
var namePrefix = '<LOWERCASE_UNIQUE_PREFIX>'
var environmentName = '<ENVIRONMENT_NAME>'

// Choices
var kubernetesVersion = '<REGION_SUPPORTED_AKS_VERSION>'
// 'Developer' (external VNet) or 'PremiumV2' (internal VNet, Front Door Private Link).
var apimSku = 'Developer'
var apimPublisher = '<PUBLISHER_NAME>'
var sreAgentModelProvider = '<SRE_AGENT_MODEL_PROVIDER>'
// Optional FirstPartyUsage allocation tag for public IPs; empty disables tagging.
var publicIpTag = ''
// Existing shared resources the lab must refuse to touch.
var protectedResourceGroups = []
var protectedClusters = []

// Wiring: normally no need to edit below. Defaults such as address ranges live in base.bicepparam.
param config = {
  ...base.config
  deployment: {
    subscriptionId: subscriptionId
    tenantId: tenantId
    location: location
    resourceGroupName: resourceGroupName
    namePrefix: namePrefix
    environmentName: environmentName
    protectedResourceGroupNames: protectedResourceGroups
    protectedClusterNames: protectedClusters
  }
  tags: { ...base.config.tags, owner: myEmail, environment: environmentName }
  developerAccess: { publicIpv4Cidr: '${myPublicIp}/32', principalObjectId: myObjectId }
  network: { ...base.config.network, publicIpTag: publicIpTag }
  aks: { ...base.config.aks, kubernetesVersion: kubernetesVersion, adminGroupObjectIds: [aksAdminGroupId] }
  sqlAdmin: { ...base.config.sqlAdmin, displayName: myEmail, objectId: myObjectId }
  apim: { ...base.config.apim, skuName: apimSku, publisherName: apimPublisher, publisherEmail: myEmail }
  sreAgent: {
    name: 'sre-${namePrefix}'
    location: location
    modelProvider: sreAgentModelProvider
    operatorObjectId: myObjectId
  }
  healthModel: { ...base.config.healthModel, location: location }
}

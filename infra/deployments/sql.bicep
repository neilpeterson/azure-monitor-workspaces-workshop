import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

var name = 'sql-${config.deployment.namePrefix}-${uniqueString(resourceGroup().id)}'
module sql '../sql/main.bicep' = {
  name: 'sql-resources'
  params: {
    namePrefix: config.deployment.namePrefix
    location: config.deployment.location
    privateNetworkingEnabled: config.network.?privateNetworkingEnabled ?? true
    aksOutboundIpAddress: (config.network.?privateNetworkingEnabled ?? true) ? '' : dependencies.aks.outboundIpAddress
    sqlServerName: name
    sqlAdminLogin: config.sqlAdmin.displayName
    sqlAdminObjectId: config.sqlAdmin.objectId
    sqlAdminPrincipalType: config.sqlAdmin.principalType
    aksOidcIssuerUrl: dependencies.aks.oidcIssuerUrl
    privateEndpointSubnetResourceId: dependencies.network.privateEndpointSubnetId
    privateDnsZoneResourceId: dependencies.network.sqlPrivateDnsZoneResourceId
    privateEndpointIpAddress: config.network.sqlPrivateEndpointIpAddress
    developerIpAddress: split(config.developerAccess.publicIpv4Cidr, '/')[0]
    workspaceResourceId: dependencies.monitoring.workspaceResourceId
    tags: union(config.tags, {
      workshop: 'aks-health-model-lab'
      environment: config.deployment.environmentName
    })
  }
}

module inventoryPublisher '../monitoring/publisher.bicep' = {
  name: 'inventory-telemetry-publisher'
  params: {
    applicationInsightsName: dependencies.monitoring.applicationInsightsName
    principalId: sql.outputs.inventoryIdentityPrincipalId
  }
}

module catalogPublisher '../monitoring/publisher.bicep' = {
  name: 'catalog-telemetry-publisher'
  params: {
    applicationInsightsName: dependencies.monitoring.applicationInsightsName
    principalId: sql.outputs.catalogIdentityPrincipalId
  }
}

output result object = {
  sqlServerName: name
  resourceId: sql.outputs.resourceId
  sqlServerFqdn: sql.outputs.sqlServerFqdn
  tenantId: sql.outputs.tenantId
  inventoryDatabaseName: sql.outputs.inventoryDatabaseName
  catalogDatabaseName: sql.outputs.catalogDatabaseName
  inventoryIdentityPrincipalId: sql.outputs.inventoryIdentityPrincipalId
  catalogIdentityPrincipalId: sql.outputs.catalogIdentityPrincipalId
  inventoryIdentityClientId: sql.outputs.inventoryIdentityClientId
  catalogIdentityClientId: sql.outputs.catalogIdentityClientId
  sqlPrivateEndpointIp: sql.outputs.sqlPrivateEndpointIp
  services: sql.outputs.services
}

import { WorkshopConfig, labTags } from '../config.bicep'

param config WorkshopConfig

var location = config.deployment.location
var tags = labTags(config)

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${config.deployment.namePrefix}'
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: config.monitoring.retentionInDays
    features: {
      disableLocalAuth: true
      enableLogAccessUsingOnlyResourcePermissions: false
    }
    publicNetworkAccessForIngestion: 'Enabled'
    publicNetworkAccessForQuery: 'Enabled'
  }
}

resource applicationInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${config.deployment.namePrefix}'
  location: location
  kind: 'web'
  tags: tags
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: workspace.id
    IngestionMode: 'LogAnalytics'
    DisableLocalAuth: true
    DisableIpMasking: false
    publicNetworkAccessForIngestion: 'Enabled'
    publicNetworkAccessForQuery: 'Enabled'
  }
}

output result object = {
  workspaceName: workspace.name
  location: location
  workspaceResourceId: workspace.id
  applicationInsightsName: applicationInsights.name
  applicationInsightsAppId: applicationInsights.properties.AppId
  // Routing metadata, not an ingestion credential: local authentication is disabled.
  applicationInsightsConnectionString: applicationInsights.properties.ConnectionString
}

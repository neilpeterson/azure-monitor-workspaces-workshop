import { WorkshopConfig } from '../config.bicep'
param config WorkshopConfig
param dependencies object = {}

module monitoring './monitoring.bicep' = {
  name: 'workshop-monitoring'
  params: { config: config }
}
module network './network.bicep' = {
  name: 'workshop-network'
  params: {
    config: config
    dependencies: { monitoring: monitoring.outputs.result }
  }
}
module acr './acr.bicep' = {
  name: 'workshop-acr'
  params: {
    config: config
    dependencies: {
      monitoring: monitoring.outputs.result
      network: network.outputs.result
    }
  }
}
module aks './aks.bicep' = {
  name: 'workshop-aks'
  params: {
    config: config
    dependencies: {
      monitoring: monitoring.outputs.result
      network: network.outputs.result
      acr: acr.outputs.result
    }
  }
}
module sql './sql.bicep' = {
  name: 'workshop-sql'
  params: {
    config: config
    dependencies: {
      monitoring: monitoring.outputs.result
      network: network.outputs.result
      aks: aks.outputs.result
    }
  }
}
module afd './afd.bicep' = {
  name: 'workshop-afd'
  params: {
    config: config
    dependencies: { monitoring: monitoring.outputs.result }
  }
}
module apim './apim.bicep' = {
  name: 'workshop-apim'
  params: {
    config: config
    dependencies: {
      monitoring: monitoring.outputs.result
      network: network.outputs.result
      aks: aks.outputs.result
      afd: afd.outputs.result
    }
  }
}
module sre './sre-agent.bicep' = {
  name: 'workshop-sre-agent'
  params: {
    config: config
    dependencies: { monitoring: monitoring.outputs.result }
  }
}

module health './health-model.bicep' = {
  name: 'workshop-health-model'
  params: {
    config: config
    enableHealthModel: true
    dependencies: {
      monitoring: monitoring.outputs.result
      aks: aks.outputs.result
      sql: sql.outputs.result
      afd: afd.outputs.result
      apim: apim.outputs.result
    }
  }
}

output result object = {
  monitoring: monitoring.outputs.result
  network: network.outputs.result
  acr: acr.outputs.result
  aks: aks.outputs.result
  sql: sql.outputs.result
  afd: afd.outputs.result
  apim: apim.outputs.result
  sreAgent: sre.outputs.result
  healthModel: health.outputs.result
}

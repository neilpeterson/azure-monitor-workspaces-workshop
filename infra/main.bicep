import { WorkshopConfig } from './config.bicep'
param config WorkshopConfig

module monitoring './monitoring/main.bicep' = {
  name: 'workshop-monitoring'
  params: { config: config }
}
module network './network/main.bicep' = {
  name: 'workshop-network'
  params: {
    config: config
    dependencies: { monitoring: monitoring.outputs.result }
  }
}
module acr './acr/main.bicep' = {
  name: 'workshop-acr'
  params: {
    config: config
    dependencies: {
      monitoring: monitoring.outputs.result
      network: network.outputs.result
    }
  }
}
module aks './aks/main.bicep' = {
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
module sql './sql/main.bicep' = {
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
module afd './afd/main.bicep' = {
  name: 'workshop-afd'
  params: {
    config: config
    dependencies: { monitoring: monitoring.outputs.result }
  }
}
module apim './apim/main.bicep' = {
  name: 'workshop-apim'
  params: {
    config: config
    dependencies: {
      monitoring: monitoring.outputs.result
      network: network.outputs.result
      afd: afd.outputs.result
    }
  }
}
module sre './sre-agent/main.bicep' = {
  name: 'workshop-sre-agent'
  params: { config: config }
}
module health './health-model/main.bicep' = {
  name: 'workshop-health-model'
  params: {
    config: config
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

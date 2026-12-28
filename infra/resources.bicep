// infra/resources.bicep
// Resource-group scoped resources for the Azure Agent Blueprint.
// Invoked from main.bicep with scope: rg so subscription vs RG placement is valid.

param location string
param environment string
param appName string
param openAiEndpoint string
param openAiDeployment string
param foundryProjectEndpoint string
param foundryAgentId string

var lawName = '${appName}-${environment}-law'
var aiName = '${appName}-${environment}-ai'
var caEnvName = '${appName}-${environment}-cae'
var caName = '${appName}-${environment}-ca'
var miName = '${appName}-${environment}-mi'

resource law 'Microsoft.OperationalInsights/workspaces@2026-03-01' = {
  name: lawName
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: aiName
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: law.id
  }
}

resource mi 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: miName
  location: location
}

resource containerEnv 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: caEnvName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: law.properties.customerId
        sharedKey: law.listKeys().primarySharedKey
      }
    }
  }
}

// Container Apps FQDN is {app}.{environment-defaultDomain}. Allow that host
// plus loopback so health probes and the service allow-list both succeed.
var containerAppFqdn = '${caName}.${containerEnv.properties.defaultDomain}'
var allowedHosts = '${containerAppFqdn},localhost,127.0.0.1'

resource containerApp 'Microsoft.App/containerApps@2026-07-01' = {
  name: caName
  location: location
  tags: {
    'azd-env-name': environment
    'azd-service-name': 'agent'
  }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${mi.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      activeRevisionsMode: 'Single'
      secrets: []
      ingress: {
        external: true
        targetPort: 8000
        transport: 'http'
      }
    }
    template: {
      containers: [
        {
          name: 'agent'
          image: 'mcr.microsoft.com/azure-agent-blueprint:latest'
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            { name: 'APPINSIGHTS_CONNECTION_STRING', value: appInsights.properties.ConnectionString }
            { name: 'AZURE_CLIENT_ID', value: mi.properties.clientId }
            { name: 'AZURE_OPENAI_ENDPOINT', value: openAiEndpoint }
            { name: 'AZURE_OPENAI_DEPLOYMENT', value: openAiDeployment }
            { name: 'FOUNDRY_PROJECT_ENDPOINT', value: foundryProjectEndpoint }
            { name: 'FOUNDRY_AGENT_ID', value: foundryAgentId }
            { name: 'ALLOWED_HOSTS', value: allowedHosts }
          ]
        }
      ]
    }
  }
}

output appInsightsConnectionString string = appInsights.properties.ConnectionString
output containerAppUrl string = containerApp.properties.configuration.ingress.fqdn
output containerAppFqdn string = containerAppFqdn
output principalId string = mi.properties.principalId
output clientId string = mi.properties.clientId

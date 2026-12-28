// infra/main.bicep
// Azure Agent Blueprint — production infrastructure (Gold-Path pattern from
// azure-finops-agent / foundry-agent-webapp / get-started-with-ai-agents).
// Deploys: Resource Group, Log Analytics + App Insights, Container App (agent runtime),
// Managed Identity, and Azure OpenAI / Foundry endpoint env wiring.
//
// targetScope is subscription so this template can create the resource group.
// Resource-group resources live in resources.bicep and are invoked with scope: rg.
// azure.yaml points azd at this file; azd detects the subscription scope from Bicep.

targetScope = 'subscription'

param location string = 'eastus'
param environment string = 'dev'
param appName string = 'azure-agent-blueprint'
param resourceGroupName string = ''
param openAiEndpoint string = '' // set via azd env (AZURE_OPENAI_ENDPOINT)
param openAiDeployment string = 'gpt-4.1'
param foundryProjectEndpoint string = '' // Azure AI Foundry project endpoint
param foundryAgentId string = ''

var rgName = empty(resourceGroupName) ? '${appName}-${environment}-rg' : resourceGroupName
var deploymentName = empty(openAiDeployment) ? 'gpt-4.1' : openAiDeployment

resource rg 'Microsoft.Resources/resourceGroups@2025-04-01' = {
  name: rgName
  location: location
  tags: {
    'azd-env-name': environment
  }
}

module resources 'resources.bicep' = {
  name: 'blueprint-resources'
  scope: rg
  params: {
    location: location
    environment: environment
    appName: appName
    openAiEndpoint: openAiEndpoint
    openAiDeployment: deploymentName
    foundryProjectEndpoint: foundryProjectEndpoint
    foundryAgentId: foundryAgentId
  }
}

output appInsightsConnectionString string = resources.outputs.appInsightsConnectionString
output containerAppUrl string = resources.outputs.containerAppUrl
output principalId string = resources.outputs.principalId
output clientId string = resources.outputs.clientId
output resourceGroupName string = rg.name

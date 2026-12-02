targetScope = 'resourceGroup'

@description('Use a region that supports Foundry memory and both chosen model versions.')
param location string = 'swedencentral'

@minLength(2)
@maxLength(32)
@description('Lowercase letters, numbers, and hyphens; used for the globally unique account name.')
param namePrefix string = 'memory-demo'

@description('Foundry project name.')
param projectName string = 'memory-demo'

@description('Object ID, not application/client ID, of the developer or application running Python.')
param principalId string

@allowed([
  'User'
  'ServicePrincipal'
  'Group'
])
param principalType string = 'User'

param chatDeploymentName string = 'chat'
param chatModelName string = 'gpt-4.1'
param chatModelVersion string = '2025-04-14'
param chatSkuName string = 'GlobalStandard'

@minValue(1)
param chatCapacity int = 10

param embeddingDeploymentName string = 'embedding'
param embeddingModelName string = 'text-embedding-3-small'
param embeddingModelVersion string = '1'
param embeddingSkuName string = 'GlobalStandard'

@minValue(1)
param embeddingCapacity int = 10

var accountName = '${namePrefix}-${uniqueString(resourceGroup().id)}'
var foundryUserRoleId = subscriptionResourceId(
  'Microsoft.Authorization/roleDefinitions',
  '53ca6127-db72-4b80-b1b0-d745d6d5456d'
)

resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: accountName
  location: location
  kind: 'AIServices'
  sku: {
    name: 'S0'
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    allowProjectManagement: true
    customSubDomainName: accountName
    disableLocalAuth: true
    // Foundry managed memory does not currently support VNet integration.
    publicNetworkAccess: 'Enabled'
  }
}

resource chatDeployment 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: account
  name: chatDeploymentName
  sku: {
    name: chatSkuName
    capacity: chatCapacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: chatModelName
      version: chatModelVersion
    }
  }
}

resource embeddingDeployment 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: account
  name: embeddingDeploymentName
  sku: {
    name: embeddingSkuName
    capacity: embeddingCapacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: embeddingModelName
      version: embeddingModelVersion
    }
  }
  // Model deployment writes on one account must not run concurrently.
  dependsOn: [
    chatDeployment
  ]
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-06-01' = {
  parent: account
  name: projectName
  location: location
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    displayName: 'Managed memory sample'
    description: 'Prompt agent with user profile, chat summary, and procedural memory.'
  }
  dependsOn: [
    embeddingDeployment
  ]
}

resource projectModelAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, project.id, foundryUserRoleId)
  properties: {
    principalId: project.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: foundryUserRoleId
  }
}

resource developerAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: project
  name: guid(project.id, principalId, foundryUserRoleId)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: foundryUserRoleId
  }
}

output projectEndpoint string = project.properties.endpoints['AI Foundry API']
output accountResourceId string = account.id
output projectResourceId string = project.id
output chatModelDeploymentName string = chatDeployment.name
output embeddingModelDeploymentName string = embeddingDeployment.name

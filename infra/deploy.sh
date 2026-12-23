targetScope = 'resourceGroup'

@description('Region permitted by the subscription policy.')
param location string = resourceGroup().location
@description('Object ID of the person or pipeline that uploads release bundles.')
param deployerObjectId string
@description('Address that receives budget alerts.')
param alertEmail string
@description('SHA-256 of the workload bundle. Containers refuse to start on a mismatch.')
param workloadHash string
@description('Create the workload containers. Requires the bundle to be in the releases container.')
param deployWorkload bool
param budgetAmount int = 15
param budgetStart string = utcNow('yyyy-MM-01')

var suffix = uniqueString(resourceGroup().id)
var pythonImage = 'mcr.microsoft.com/azurelinux/base/python:3.12'

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-separatrix'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    workspaceCapping: { dailyQuotaGb: json('0.15') }
  }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-separatrix'
  location: location
  kind: 'web'
  properties: { Application_Type: 'web', WorkspaceResourceId: logs.id }
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'stsep${suffix}'
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource blobs 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource containers 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = [
  for name in ['experiments', 'results', 'releases', 'function-package']: {
    parent: blobs
    name: name
  }
]

resource queues 'Microsoft.Storage/storageAccounts/queueServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource assessments 'Microsoft.Storage/storageAccounts/queueServices/queues@2023-05-01' = {
  parent: queues
  name: 'assessments'
}

resource analyzerIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-separatrix-analyzer'
  location: location
}

resource workloadIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-separatrix-workload'
  location: location
}

var roles = {
  blobOwner: 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'
  blobContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  queueContributor: '974c5e8b-45b9-4653-ba55-5f855dd0fb88'
  queueSender: 'c6a89b2d-59bc-44d0-9896-0f6e12d7b80a'
  metricsPublisher: '3913510d-42f4-4e42-8a64-420c390055eb'
}

resource analyzerBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: storage
  name: guid(storage.id, analyzerIdentity.id, roles.blobOwner)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.blobOwner)
    principalId: analyzerIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource analyzerQueue 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: storage
  name: guid(storage.id, analyzerIdentity.id, roles.queueContributor)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.queueContributor)
    principalId: analyzerIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource analyzerMetrics 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: insights
  name: guid(insights.id, analyzerIdentity.id, roles.metricsPublisher)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.metricsPublisher)
    principalId: analyzerIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource workloadBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: storage
  name: guid(storage.id, workloadIdentity.id, roles.blobContributor)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.blobContributor)
    principalId: workloadIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource workloadQueue 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: assessments
  name: guid(assessments.id, workloadIdentity.id, roles.queueSender)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.queueSender)
    principalId: workloadIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource deployerBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: storage
  name: guid(storage.id, deployerObjectId, roles.blobContributor)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.blobContributor)
    principalId: deployerObjectId
    principalType: 'User'
  }
}

resource plan 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: 'plan-separatrix'
  location: location
  kind: 'functionapp'
  sku: { tier: 'FlexConsumption', name: 'FC1' }
  properties: { reserved: true }
}

resource analyzer 'Microsoft.Web/sites@2024-04-01' = {
  name: 'func-separatrix-${suffix}'
  location: location
  kind: 'functionapp,linux'
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${analyzerIdentity.id}': {} }
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${storage.properties.primaryEndpoints.blob}function-package'
          authentication: {
            type: 'UserAssignedIdentity'
            userAssignedIdentityResourceId: analyzerIdentity.id
          }
        }
      }
      scaleAndConcurrency: { maximumInstanceCount: 40, instanceMemoryMB: 2048 }
      runtime: { name: 'python', version: '3.12' }
    }
    siteConfig: {
      minTlsVersion: '1.2'
      appSettings: [
        { name: 'AzureWebJobsStorage__accountName', value: storage.name }
        { name: 'AzureWebJobsStorage__credential', value: 'managedidentity' }
        { name: 'AzureWebJobsStorage__clientId', value: analyzerIdentity.properties.clientId }
        { name: 'AzureWebJobsDisableHomepage', value: 'true' }
        { name: 'AZURE_CLIENT_ID', value: analyzerIdentity.properties.clientId }
        { name: 'DATA_ACCOUNT', value: storage.name }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: insights.properties.ConnectionString }
        {
          name: 'APPLICATIONINSIGHTS_AUTHENTICATION_STRING'
          value: 'ClientId=${analyzerIdentity.properties.clientId};Authorization=AAD'
        }
      ]
    }
  }
  dependsOn: [containers, analyzerBlob, analyzerQueue]
}

resource environment 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: 'cae-separatrix'
  location: location
  properties: {
    // Express environments, the default, support neither jobs nor TCP ingress.
    environmentMode: 'WorkloadProfiles'
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

// Fetches the release bundle with the workload identity and verifies its digest.
var bootstrap = '''
import hashlib, io, json, os, runpy, sys, urllib.request, zipfile
e = os.environ
r = urllib.request.Request(e["IDENTITY_ENDPOINT"] + "?api-version=2019-08-01&resource=https://storage.azure.com/&client_id=" + e["AZURE_CLIENT_ID"], headers={"X-IDENTITY-HEADER": e["IDENTITY_HEADER"]})
t = json.load(urllib.request.urlopen(r, timeout=30))["access_token"]
u = e["BLOB_ENDPOINT"] + "releases/" + e["BUNDLE_HASH"] + ".zip"
b = urllib.request.urlopen(urllib.request.Request(u, headers={"Authorization": "Bearer " + t, "x-ms-version": "2023-11-03"}), timeout=60).read()
if hashlib.sha256(b).hexdigest() != e["BUNDLE_HASH"]:
    sys.exit("bundle digest mismatch")
zipfile.ZipFile(io.BytesIO(b)).extractall("/tmp/app")
sys.path.insert(0, "/tmp/app")
runpy.run_path("/tmp/app/" + e["ENTRYPOINT"], run_name="__main__")
'''

var workloadSettings = [
  { name: 'AZURE_CLIENT_ID', value: workloadIdentity.properties.clientId }
  { name: 'STORAGE_ACCOUNT', value: storage.name }
  { name: 'BLOB_ENDPOINT', value: storage.properties.primaryEndpoints.blob }
  { name: 'BUNDLE_HASH', value: workloadHash }
]

resource target 'Microsoft.App/containerApps@2026-07-01' = if (deployWorkload) {
  name: 'target'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${workloadIdentity.id}': {} }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      ingress: { external: false, transport: 'tcp', targetPort: 8080, exposedPort: 8080 }
    }
    template: {
      containers: [
        {
          name: 'target'
          image: pythonImage
          command: ['python3', '-c', bootstrap]
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: concat(workloadSettings, [{ name: 'ENTRYPOINT', value: 'target.py' }])
        }
      ]
      scale: { minReplicas: 0, maxReplicas: 1 }
    }
  }
  dependsOn: [workloadBlob]
}

resource loadgen 'Microsoft.App/jobs@2026-07-01' = if (deployWorkload) {
  name: 'loadgen'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${workloadIdentity.id}': {} }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 5400
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
    }
    template: {
      containers: [
        {
          name: 'loadgen'
          image: pythonImage
          command: ['python3', '-c', bootstrap]
          resources: { cpu: json('1.0'), memory: '2Gi' }
          env: concat(workloadSettings, [
            { name: 'ENTRYPOINT', value: 'loadgen.py' }
            { name: 'TARGET_HOST', value: 'target' }
            { name: 'TARGET_PORT', value: '8080' }
            { name: 'CAMPAIGN', value: loadTextContent('campaign.json') }
          ])
        }
      ]
    }
  }
  dependsOn: [workloadBlob, workloadQueue]
}

resource budget 'Microsoft.Consumption/budgets@2023-11-01' = {
  name: 'budget-separatrix'
  properties: {
    category: 'Cost'
    amount: budgetAmount
    timeGrain: 'Monthly'
    timePeriod: { startDate: budgetStart }
    notifications: {
      actual50: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 50
        contactEmails: [alertEmail]
      }
      actual90: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 90
        contactEmails: [alertEmail]
      }
    }
  }
}

output analyzerName string = analyzer.name
output analyzerUrl string = 'https://${analyzer.properties.defaultHostName}'
output storageName string = storage.name

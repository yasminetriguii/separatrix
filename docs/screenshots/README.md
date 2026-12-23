# Screenshots

Captured from the Azure portal, Cloud Shell and the deployed application on 23 December 2026. Account name,
directory and subscription identifiers are hidden. Nothing else is altered.

### 1. Region policy and prices
Regions allowed by the subscription policy, and retail prices returned by `tools/prices.py`.
![Region policy and prices](01-region-policy-and-prices.jpg)

### 2. First deployment failure
The default express environment rejects both TCP ingress and jobs. The template now requests a standard environment.
![Deployment errors](02-deployment-error-express-environment.jpg)

### 3. Deployed resources
The project resource group after deployment.
![Resource group](03-deployed-resource-group.jpg)

### 4. Test suite
The 32 tests present at the time, passing in Cloud Shell on Python 3.12. Four more were added later.
![Test suite](04-test-suite-cloud-shell.jpg)

### 5. Live application
A 5.5-second surge measured on Azure crosses the predicted boundary near the tipping point.
![Phase portrait](05-live-phase-portrait.jpg)

### 6. Experiment results
Predicted and observed outcomes for the campaign, as shown by the live application.
![Experiment table](06-live-experiment-table.jpg)

### 7. Budget, storage security, roles and job status
The budget is active, storage keys and public access are off, and five narrow roles are assigned. The target has zero
replicas after the campaign, and the load job has completed.
![Configuration checks](07-budget-security-and-job-status.jpg)

### 8. API latency after optimization
Status and response time for twenty uncached analyses once bisection was replaced with a single integration. The slow
request is an instance starting.
![Latency after optimization](08-api-latency-after.jpg)

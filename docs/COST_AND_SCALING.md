# Cost and scaling

Prices are retail, North Central US, from the [Azure Retail Prices API](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices)
on 23 December 2026 ([capture](screenshots/01-region-policy-and-prices.jpg)). Usage is calculated
from run time and configured size. These are estimates, not invoiced amounts.

## One campaign

23 runs of 75 seconds, about 30 minutes, with 1.5 vCPU and 3 GiB across both containers.

| Meter | Usage | Price | Cost | Monthly free grant |
|---|---|---|---|---|
| Container Apps vCPU | 2,700 vCPU-s | 0.000024 | 0.065 USD | 180,000 vCPU-s |
| Container Apps memory | 5,400 GiB-s | 0.000003 | 0.016 USD | 360,000 GiB-s |
| Functions execution | under 500 GB-s | 0.000026 | 0.013 USD | 100,000 GB-s |
| Blob storage | under 1 MB | 0.0208 per GB-month | below 0.01 USD | none assumed |
| Log Analytics | capped at 0.15 GB per day | 2.76 per GB | 0 to 0.41 USD per day | 5 GB |

A campaign costs about 0.10 USD at list price and nothing while usage stays inside the free grants. Roughly
60 campaigns a month fit in the Container Apps grant.

## Idle cost

Both containers and the Function App scale to zero. The remaining charge is storage, well below 0.01 USD
per month.

## Controls

- Monthly budget of 15 USD with email alerts at 50% and 90%.
- Log ingestion cap of 0.15 GB per day.
- `loadgen` runs only when started, for at most 90 minutes.
- `target` is limited to one replica.
- [`infra/teardown.sh`](../infra/teardown.sh) deletes everything.

## Services avoided

| Service | Reason |
|---|---|
| AKS | Node pool bills while idle |
| Container Registry | About 5 USD per month for one small image |
| Event Hubs, Data Explorer | Hourly charges, justified only by continuous telemetry |
| Databricks, Azure Machine Learning | No training workload |

## How each part scales

| Part | Growth | Consequence |
|---|---|---|
| Fluid model | Constant in traffic, workers and queue length | All eight surge sizes take about 0.1 s of compute, at any service size. Warm API responses take about 0.35 s |
| Markov chain | Measured states^1.48 | 88,000 states in 1.7 s. Beyond 120,000, use the fluid model |
| Simulator | Linear in attempts | About 311,000 attempts per second per core |
| API | Stateless, up to 40 instances | Repeated queries are cached per instance |
| Assessment | One queue message per run | Parallel, limited by instance count |
| Load generator | One process | Several hundred requests per second. Larger targets need parallel replicas with split seeds |

The experiment listing reads one blob per run, which suits tens of runs. Thousands would need an index, and that
is the point at which Cosmos DB or Azure SQL would be worth adding.

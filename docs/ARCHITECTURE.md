# Architecture

## Deployed system

Everything in this diagram exists in one resource group in North Central US and is
defined in [`infra/main.bicep`](../infra/main.bicep).

```mermaid
flowchart LR
  user([Browser or API client])
  subgraph aca[Container Apps environment]
    job[loadgen<br/>manual job, 1 vCPU]
    target[target<br/>FIFO queue, 8 workers]
  end
  subgraph st[Storage account, keys disabled]
    rel[(releases)]
    exp[(experiments)]
    q[[assessments queue]]
    res[(results)]
  end
  func[Function App<br/>Flex Consumption, Python 3.12]
  mon[Application Insights<br/>Log Analytics]

  job -- "TCP: requests, timeouts, retries" --> target
  rel -- "bundle, SHA-256 checked" --> job
  rel --> target
  job -- "one JSON document per run" --> exp
  job -- "run id" --> q
  q -- trigger --> func
  exp --> func
  func -- "prediction and outcome" --> res
  user -- HTTPS --> func
  res --> func
  func --> mon
  target --> mon
```

## Data flow for one experiment

```mermaid
sequenceDiagram
  participant L as loadgen job
  participant T as target
  participant B as Blob Storage
  participant Q as Queue
  participant F as Function
  L->>T: POST /reset with safeguards and seed
  loop 75 seconds
    L->>T: GET /work at Poisson times, abandoned after 2 s, retried up to 3 times
    L->>T: GET /state once per second
  end
  L->>B: experiments/{run}.json
  L->>Q: {run}
  Q->>F: trigger
  F->>B: read document
  Note over F: estimate rates, predict limit, compare with outcome
  F->>B: results/{run}.json
```

## Why each service is used

| Service | Role | Why this one |
|---|---|---|
| Container Apps | Runs the service under test | Needs a long-lived process with in-memory state, internal TCP ingress and exactly one replica. Scales to zero between campaigns. |
| Container Apps jobs | Runs the load generator | A campaign takes about 30 minutes, longer than an HTTP-triggered function should run, and must stop on its own. |
| Functions, Flex Consumption | API, interface and assessment | Stateless, bursty work. Queue trigger and HTTP share one code base. No idle cost. |
| Blob Storage | Raw runs, assessments, code bundles | Documents are written once and read whole, so a database would add cost without adding a needed query. |
| Queue Storage | Connects load generation to assessment | Retries failed assessments and isolates a slow analysis from the load generator. |
| Managed identities and RBAC | All service-to-service access | Shared keys are disabled on the storage account, so there is no secret to leak or rotate. |
| Application Insights, Log Analytics | Traces, failures, container logs | Native to both compute services. A 0.15 GB daily cap keeps ingestion inside the free allowance. |
| Consumption budget | Email at 50% and 90% of 15 USD | Early warning. The Azure for Students spending limit is the hard stop. |

The project depends on Azure for its central claim: a prediction about cloud services is
only worth something if it holds on a cloud service, with real networking, scheduling and
container limits between the client and the queue.

## Decisions and alternatives

**No container registry.** ACR Basic costs 0.1666 USD per day whether used or not, and ACR
Tasks are commonly blocked on student subscriptions. The containers run an unmodified Azure
Linux Python image and fetch a bundle named by its SHA-256 digest from private storage. A
digest mismatch stops startup. In production, signed images in a registry would replace this.

**Container Apps instead of AKS.** A single-replica service does not need a cluster. AKS
would add a node pool that bills while idle.

**TCP ingress.** HTTP ingress would put a proxy with its own timeouts and connection limits
between client and queue, which would change the behaviour being measured.

**Workload-profiles environment.** New environments default to the express type, which
supports neither jobs nor TCP ingress. The template asks for the standard type explicitly.

**Two-phase deployment.** Containers fetch code at startup, so `deploy.sh` creates the
platform, uploads the bundle, and only then creates the containers.

**Three models instead of one.** The fluid model answers in milliseconds and gives formulas.
The Markov chain adds probabilities. The simulator makes the fewest assumptions and checks
the other two. See the [technical report](report/separatrix-report.pdf).

## Security

- `allowSharedKeyAccess` is false and public blob access is off.
- The load generator can write blobs and enqueue messages. It cannot read the queue.
- The API accepts only bounded numeric input, limits Markov chains to 120,000 states and
  validates identifiers before they reach storage.
- HTTPS and TLS 1.2 are required.
- API reads are anonymous by design because the data is synthetic. A deployment holding real
  telemetry should require Microsoft Entra ID sign-in.

## Proposed for production, not deployed

```mermaid
flowchart LR
  apps[Customer services<br/>OpenTelemetry] --> eh[Event Hubs]
  eh --> adx[Azure Data Explorer<br/>sliding-window rate estimates]
  adx --> risk[Risk service<br/>Container Apps, autoscaled]
  risk --> cosmos[(Cosmos DB<br/>per-tenant risk tables)]
  risk --> mon[Azure Monitor alerts]
  risk --> ctl[Retry-budget and<br/>admission-control API]
  entra[Microsoft Entra ID] -.-> risk
```

Event Hubs becomes necessary once telemetry arrives from many services continuously. Cosmos
DB becomes useful when controllers need single-digit-millisecond lookups of precomputed
collapse probability. Neither is justified by 23 experiments.

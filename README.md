# Separatrix

**How large a traffic surge can a cloud service absorb before retries keep it down for good?**

[Live application](https://func-separatrix-wjpp3rlavrsh6.azurewebsites.net/) ·
[Technical report (PDF)](docs/report/separatrix-report.pdf) ·
[Architecture](docs/ARCHITECTURE.md) ·
[API](docs/API.md) ·
[Screenshots](docs/screenshots/README.md) ·
[Development log](DEVELOPMENT_LOG.md)

A short surge fills a queue. Clients time out and retry. The server spends its time on requests nobody is
waiting for, and the retries keep the queue full after the surge has ended. The service stays down at a
load it was handling easily a minute earlier.

These are called metastable failures. A study of public incident reports linked them to at least
[4 of 15 major AWS outages](https://www.usenix.org/conference/osdi22/presentation/huang-lexiang) over a
decade. Dashboards show utilization, latency and errors. None of them shows how close the service is to the
point of no return. Separatrix computes that point from six measurable parameters.

## Result

A service was deployed to Azure Container Apps and hit with doubled traffic for different lengths of time.
The predicted limit, computed from each run's own telemetry, was 4.7 to 5.6 seconds. Every surge of 4.5 seconds or less
was survived, and every surge of 5.5 seconds or more caused permanent collapse.

![Measured outcomes on Azure](docs/figures/azure_outcomes.svg)

| Check | Outcome |
|---|---|
| Azure runs without safeguards | 19 of 19 predicted correctly |
| Azure runs with a safeguard | 4 of 4 predicted correctly |
| Twelve simulated configurations | Predicted limit within 8.7% of the simulated one |

Near the limit the outcome is partly chance. Simulated rates put the odds of all six near-limit runs matching at
about 0.12, so a larger campaign would include some misses. See the [report](docs/report/separatrix-report.pdf).

## How it works

The service has two long-run states: healthy, and collapsed. Between them is a saddle point, and the curve through
it, the *separatrix*, divides situations that recover from those that do not.

![Phase portrait](docs/figures/phase_portrait.svg)

With arrival rate λ, `c` workers of rate μ, load ρ = λ/cμ, timeout τ and `r` retries:

| Question | Answer |
|---|---|
| Can the service get stuck? | Yes, if 1/(r+1) < ρ < 1 |
| At what backlog q\*? | P(a request arriving at q\* times out) = (1 − ρ)(r + 1)/r |
| How many retrying clients? | Enough that their retries equal the spare capacity, cμ − λ |
| Which retry budget prevents it? | Fewer than 1/ρ − 1 retries per fresh request |
| How much load must be shed to escape? | Traffic must fall below cμ/(r + 1) |

Three models check one another: a fluid model that gives these formulas, a Markov chain that gives probabilities,
and an event-driven simulator that makes the fewest assumptions.

![Prediction accuracy](docs/figures/accuracy.svg)

## A common safeguard that does not work

Dropping requests that have already expired seems enough to break the cycle. It is not. The queue settles
where the head has waited almost exactly the timeout, so every request is served just in time to be late.
Dropping them half a second earlier restores the service. Both were measured on Azure. The figure also shows
that a retry budget prevents permanent collapse but leaves a 25-second outage while the old queue drains, which a
queue limit avoids.

![Safeguards on Azure](docs/figures/safeguards_azure.svg)

## Existing approaches

| Approach | What it provides | What is missing |
|---|---|---|
| Load testing | Whether a given load passes | Distance to collapse, and behavior after the load ends |
| Chaos engineering | Whether a given fault is survived | A limit that generalizes beyond the tested fault |
| Retry and admission-control libraries | Mechanisms | The settings a particular service needs |
| [Markov-chain analysis](https://arxiv.org/abs/2510.03551) | Qualitative maps and recovery times | A surge limit in seconds |

## Architecture

```mermaid
flowchart LR
  job[Container Apps job<br/>load generator] -- surge --> target[Container App<br/>service under test]
  job --> blob[(Blob Storage)]
  job --> queue[[Queue]]
  queue --> func[Function App<br/>API, interface, assessment]
  blob --> func
  user([Browser]) --> func
  func --> mon[Application Insights]
```

Azure is part of the experiment and not only its host: the claim is about cloud services, so it is tested on one,
with real networking and scheduling. Storage keys are disabled and every connection uses a managed identity.
[ARCHITECTURE.md](docs/ARCHITECTURE.md) covers service selection, rejected alternatives, security, and what is
deployed versus proposed.

## Run it

```bash
pip install -r analyzer/requirements.txt pytest matplotlib
python -m pytest                       # 36 tests, about 35 s
python tools/dev_server.py             # interface at http://localhost:8000
python benchmarks/run_benchmarks.py    # about 2.5 min
python benchmarks/figures.py
```

Run an experiment locally:

```bash
python workload/target.py &
mkdir -p results/experiments
CAMPAIGN='[{"surge_duration": 8}]' python workload/loadgen.py results/experiments
```

Deploy with an Azure subscription, for example in Cloud Shell:

```bash
ALERT_EMAIL=you@example.com ./infra/deploy.sh
az containerapp job start -g rg-separatrix-dev -n loadgen
./infra/teardown.sh
```

A 30-minute campaign costs about 0.10 USD at list price and fits in the monthly free grants
([cost analysis](docs/COST_AND_SCALING.md)).

## Repository

| Path | Contents |
|---|---|
| [`analyzer/`](analyzer) | Function App: models, API, assessment, interface |
| [`workload/`](workload) | Service under test and load generator, standard library only |
| [`infra/`](infra) | Bicep template, deployment scripts, experiment campaign |
| [`benchmarks/`](benchmarks), [`results/`](results) | Benchmark code, raw results, figure generation |
| [`tests/`](tests) | Test suite, described in [TESTING.md](docs/TESTING.md) |
| [`docs/`](docs) | Report, architecture, API, cost, screenshots |

The data dictionary for experiment files is in [API.md](docs/API.md#get-apiexperimentsid). All data is generated by
the experiments; no external dataset is used.

## Limitations

- One service and one queue. Call graphs are not modeled.
- Exponential service times and Poisson arrivals.
- The deployed service waits instead of computing, so capacity loss under CPU pressure is not covered.
- The Azure campaign covers one configuration, with one run per safeguard.

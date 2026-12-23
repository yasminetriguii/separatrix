# Development log

All work was done on 23 December 2026. Times are UTC where the platform recorded them. Commits
were made through the GitHub website, usually one file at a time once that file had been tested, so commit times
trail the work they describe.

## 1. Subscription checks

- Subscription: Azure for Students, Owner role, no existing resources.
- Policy allows five regions: Spain Central, North Central US, West US 3, Chile Central,
  Austria East. North Central US was chosen.
- Current prices came from the Azure Retail Prices API through [`tools/prices.py`](tools/prices.py).
- A container registry was ruled out: 0.1666 USD per day at idle, and ACR Tasks are commonly
  blocked on student subscriptions.

Evidence: [region policy and prices](docs/screenshots/01-region-policy-and-prices.jpg)

## 2. Choosing the problem

The criteria were a costly problem without a standard tool, a mathematical core, and a reason to run on
a cloud platform. Metastable failures met all three. Published work classifies them and models
them as Markov chains. A surge limit in seconds, checked against a live service, was missing from the
sources reviewed.

## 3. Mathematical core

1. Derived the timeout probability in closed form and checked it by sampling.
2. Reduced per-attempt retry tracking to one variable by matching offered load at both extremes.
3. Found that the second equilibrium satisfies a one-dimensional equation and is always a saddle, and that
   retries there equal the spare capacity exactly. That identity later gave a cheap recovery certificate.
4. Added a Markov chain for probabilities and an event-driven simulator as an independent check.

The first comparison predicted a limit of 5.02 s for a doubled load. Simulated collapse frequency crossed
50% at about the same point.

**Rewritten:** the first simulator draft mixed attempt outcomes into the event loop and was hard to
verify. The second version gives each attempt its own deadline event.

**Corrected:** the Markov module first described its solver as banded. It is a general sparse LU. The
documented complexity was replaced with the measured exponent, about 1.5.

## 4. A safeguard that does not work

A test asserted that discarding expired requests would restore the service. It failed, and the test was
wrong, not the code. Under overload the queue settles where the head has waited almost the full timeout, so
served requests still finish late. The option became a configurable maximum wait, the failing case
was kept as a regression test, and both settings were added to the Azure campaign.

## 5. Workload

The target and load generator use only the standard library. A first local run over real sockets
reproduced both outcomes: a 2 s surge recovered and a 9 s surge left goodput at zero.

## 6. Deployment

| Problem | Cause | Change |
|---|---|---|
| Provider registration took over ten minutes | Providers were registered one after another | Register all, then wait |
| `ExpressTcpIngressNotSupported` and `ExpressEnvironmentResourceNotSupported` | New Container Apps environments default to the express type | Request `WorkloadProfiles` mode and recreate the environment |
| Containers could start before their code existed | Bundle was uploaded after the containers were created | Deploy in two phases |
| Site root returned 204 | An empty route is not served at the root | Use an optional zero-length route segment |

During the second attempt the script was interrupted on the assumption that it had stalled. The deployment had in
fact succeeded and the script was at a later step. It now prints its progress.

Evidence: [deployment error](docs/screenshots/02-deployment-error-express-environment.jpg),
[deployed resources](docs/screenshots/03-deployed-resource-group.jpg)

## 7. Experiments

- Benchmarks: twelve configurations, 6,480 simulated runs, plus 200 for safeguards. Repeated on the final code.
- Azure campaign: 23 runs in one job started at 16:08 UTC. Results are in
  [`results/azure_campaign.json`](results/azure_campaign.json).

All 23 outcomes matched. Surges of 4.5 s or less recovered, surges of 5.5 s or more did not, and the predicted
limits were 4.7 to 5.6 s. The setting expected to fail, a maximum wait equal to the timeout, did fail: goodput ended
at 3%. The campaign also showed something that had not been anticipated. A retry budget prevents permanent collapse but
leaves about 25 s with no goodput while the old queue drains, whereas a queue limit has no such gap.

## 8. Performance

Twenty uncached requests to the deployed API took 1.8 to 8.4 s. Profiling showed that bisection
integrated the system dozens of times for every surge size. The surged trajectory crosses the separatrix at most once, so
a single integration that stops at the crossing gives the same answer. Limits agree with the earlier method to within
0.05%, and a full analysis went from about 1.7 s to 0.1 s of compute. Warm responses fell to about 0.35 s. One of twenty took 4.7 s while an instance started. Four tests
were added that check each limit from both sides.

The content check before release also found that `infra/deploy.sh` had been committed with the template's contents. It was
restored, and every file was compared with its tested source by hash.

## 9. Not done

- No machine learning is used. The parameters are few and measurable, and maximum-likelihood estimates suffice.
- The production architecture in [ARCHITECTURE.md](docs/ARCHITECTURE.md) is a proposal.
- No billed cost is reported, because Azure billing data was not yet available.

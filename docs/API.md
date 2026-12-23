# API reference

Base URL: `https://func-separatrix-wjpp3rlavrsh6.azurewebsites.net`

Requests and responses are JSON. Errors return `{"error": "..."}` with status 400 or 404.
The first request after an idle period can take several seconds while an instance starts.

## Service parameters

| Field | Unit | Range | Meaning |
|---|---|---|---|
| `arrival_rate` | requests/s | 0.1 to 500 | Fresh requests, excluding retries |
| `service_rate` | requests/s | 0.1 to 1000 | Completions per busy worker |
| `workers` | count | 1 to 64 | Requests served at once |
| `timeout` | s | 0.05 to 30 | How long a client waits per attempt |
| `max_retries` | count | 0 to 10 | Attempts after the first |
| `backoff` | s | 0 to 60 | Mean wait before a retry |

## POST /api/analyze

```bash
curl -X POST "$BASE/api/analyze" -H "Content-Type: application/json" \
  -d '{"arrival_rate":56,"service_rate":10,"workers":8,"timeout":2,"max_retries":3,"backoff":0.5}'
```

| Response field | Meaning |
|---|---|
| `regime` | `stable`, `vulnerable` or `overloaded` |
| `healthy`, `saddle` | Equilibria as `[backlog, retrying clients]`, or null |
| `tolerance` | Longest survivable surge in seconds for each surge factor, capped at 120 |
| `separatrix` | Points on the boundary (vulnerable regime only) |
| `safeguards.max_retry_budget` | Retries per fresh request below which collapse cannot persist |
| `safeguards.max_safe_arrival_rate` | Traffic at which the service is stable without safeguards |
| `safeguards.queue_limit` | Suggested bound: half the critical backlog |
| `safeguards.shed_fraction_to_recover` | Share of traffic to drop to escape a collapse |

## POST /api/risk

Takes the same fields plus the current `backlog` and `orbit` (clients waiting to retry).
Returns `collapse_probability` and `mean_time_to_collapse_seconds`, which is capped at 1e12.
Only valid in the vulnerable regime.

## GET /api/experiments

Assessments of every run: estimated parameters, predicted limit, predicted and observed outcome.

## GET /api/experiments/{id}

The raw run. Series hold one value per second.

| Field | Meaning |
|---|---|
| `config` | Experiment settings, including safeguards and random seed |
| `fresh`, `offered` | First attempts, and all attempts including retries |
| `goodput` | Responses received before the client's timeout |
| `backlog` | Requests queued or in service, sampled from the server |
| `orbit` | Clients whose current attempt fails and who will retry |
| `errors` | Connection-level failures |
| `server` | Final counters: completed, rejected, dropped, busy seconds |

## GET /api/health

Returns `{"status": "ok"}`.

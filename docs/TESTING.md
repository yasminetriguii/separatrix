# Testing and validation

```bash
pip install -r analyzer/requirements.txt pytest matplotlib
python -m pytest
```

36 tests, about 35 seconds.

| File | What it establishes |
|---|---|
| [`tests/test_core.py`](../tests/test_core.py) | Formulas agree with sampling. The saddle is an equilibrium and uses exactly the spare capacity. The regime changes at capacity / attempts. States 3% either side of the separatrix have opposite fates, as do surges 2% either side of the predicted limit. The Markov chain agrees with simulated collapse times. Safeguards work, except discarding at the timeout, which must fail. |
| [`tests/test_api.py`](../tests/test_api.py) | API returns complete results and rejects out-of-range, missing and wrongly typed input. |
| [`tests/test_workload.py`](../tests/test_workload.py) | Load generator and target behave correctly over real sockets, including abandoned requests staying queued. |

## Validation levels

| Level | Compared with | Result |
|---|---|---|
| Timeout probability | 200,000 samples per case | Within 0.005 |
| Fluid surge limit | 6,480 simulated runs, 12 configurations | Within 8.7% |
| Markov collapse time | 40 simulated runs of a small service | Within the 50% tolerance set by sampling noise. Two spot checks were within 11%. |
| Whole method | 23 runs on Azure | All 23 outcomes predicted correctly. Six were close enough to the limit for chance to matter |

## Reproduce the figures

```bash
python benchmarks/run_benchmarks.py   # about 2.5 minutes on two cores
python benchmarks/figures.py
```

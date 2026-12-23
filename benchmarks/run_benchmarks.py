"""Accuracy and performance benchmarks. Writes results/benchmarks.json.

Accuracy: the fluid model's surge tolerance is compared with the duration at which
half of the simulated runs collapse, over configurations the model was not tuned on.
"""

from __future__ import annotations

import json
import platform
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analyzer"))

from separatrix.fluid import equilibria, separatrix, surge_tolerance  # noqa: E402
from separatrix.markov import grid_size, risk_surface  # noqa: E402
from separatrix.model import ServiceParams  # noqa: E402
from separatrix.simulate import Safeguard, simulate  # noqa: E402

SCALES = (0.4, 0.6, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 2.0)
SEEDS = 60
FACTORS = (1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0, 5.0)
START = 10

# arrival rate, service rate, workers, timeout, retries, backoff, surge factor
CASES = [
    (56, 10, 8, 2.0, 3, 0.5, 2.0), (56, 10, 8, 2.0, 3, 0.5, 3.0),
    (48, 10, 8, 2.0, 3, 0.5, 2.0), (64, 10, 8, 2.0, 3, 0.5, 1.5),
    (56, 10, 8, 2.0, 1, 0.5, 2.0), (56, 10, 8, 2.0, 5, 0.5, 2.0),
    (56, 10, 8, 1.0, 3, 0.5, 2.0), (56, 10, 8, 4.0, 3, 0.5, 2.0),
    (56, 10, 8, 2.0, 3, 3.0, 2.0), (28, 10, 4, 2.0, 3, 0.5, 2.0),
    (112, 10, 16, 2.0, 3, 0.5, 2.0), (70, 5, 20, 2.0, 3, 0.5, 2.5),
]


def run_once(job) -> bool:
    values, factor, duration, seed = job
    params = ServiceParams(*values)
    horizon = int(START + duration + 60)
    return simulate(params, horizon, seed, (START, duration, factor)).collapsed(params)


def median_collapse_duration(durations: np.ndarray, rates: np.ndarray) -> float:
    """Duration with 50% collapse probability under a logistic fit in log duration."""
    x = np.log(durations)

    def loss(theta):
        z = np.clip(np.exp(theta[1]) * (x - theta[0]), -30, 30)
        p = 1 / (1 + np.exp(-z))
        return -np.sum(rates * np.log(p + 1e-12) + (1 - rates) * np.log(1 - p + 1e-12))

    guess = [x[int(np.argmin(np.abs(rates - 0.5)))], 1.5]
    return float(np.exp(minimize(loss, guess, method="Nelder-Mead").x[0]))


def accuracy(pool) -> list[dict]:
    rows = []
    for *values, factor in CASES:
        params = ServiceParams(*values)
        predicted = surge_tolerance(params, factor)
        durations = np.array(SCALES) * predicted
        jobs = [(values, factor, d, s) for d in durations for s in range(SEEDS)]
        outcome = np.array(list(pool.map(run_once, jobs, chunksize=15)))
        rates = outcome.reshape(len(SCALES), SEEDS).mean(axis=1)
        median = median_collapse_duration(durations, rates)
        rows.append({**params.to_dict(), "surge_factor": factor, "predicted": predicted,
                     "simulated_median": median, "relative_error": predicted / median - 1,
                     "durations": durations.tolist(), "collapse_rates": rates.tolist()})
        print(f"{values} x{factor}: predicted {predicted:.2f} s, simulated {median:.2f} s")
    return rows


def timed(function, repeats: int = 3) -> float:
    best = float("inf")
    for _ in range(repeats):
        start = time.perf_counter()
        function()
        best = min(best, time.perf_counter() - start)
    return best


def uncached(function):
    separatrix.cache_clear()
    return function()


def performance() -> dict:
    base = ServiceParams(56, 10, 8, 2.0, 3, 0.5)
    run = simulate(base, 300, 0)
    solver = []
    for workers in (2, 4, 6, 8, 10):
        params = ServiceParams(7.0 * workers, 10, workers, 2.0, 3, 0.5)
        solver.append({"states": int(np.prod(grid_size(params))),
                       "seconds": timed(lambda: risk_surface(params), 2)})
    return {
        "equilibria_ms": 1e3 * timed(lambda: equilibria(base)),
        "separatrix_ms": 1e3 * timed(lambda: uncached(lambda: separatrix(base))),
        "tolerance_ms": 1e3 * timed(lambda: uncached(lambda: surge_tolerance(base, 2.0))),
        "eight_tolerances_ms": 1e3 * timed(lambda: uncached(lambda: [
            surge_tolerance(base, factor) for factor in FACTORS])),
        "simulated_attempts_per_second": float(run.offered.sum()
                                               / timed(lambda: simulate(base, 300, 0))),
        "markov": solver,
    }


def safeguard_study(pool) -> list[dict]:
    options = {"None": {}, "Retry budget 20%": {"retry_budget": 0.2},
               "Queue limit 78": {"queue_limit": 78},
               "Max wait 2.0 s": {"max_wait": 2.0}, "Max wait 1.5 s": {"max_wait": 1.5}}
    rows = []
    for name, option in options.items():
        ratios = list(pool.map(guarded_goodput, [(option, seed) for seed in range(40)]))
        rows.append({"safeguard": name, "goodput_ratio": float(np.mean(ratios)),
                     "collapse_rate": float(np.mean(np.array(ratios) < 0.5))})
    return rows


def guarded_goodput(job) -> float:
    option, seed = job
    params = ServiceParams(56, 10, 8, 2.0, 3, 0.5)
    run = simulate(params, 90, seed, (START, 10.0, 2.0), Safeguard(**option))
    return float(run.goodput[-20:].mean() / params.arrival_rate)


if __name__ == "__main__":
    with ProcessPoolExecutor() as workers:
        document = {"machine": f"{platform.machine()}, Python {platform.python_version()}",
                    "accuracy": accuracy(workers), "safeguards": safeguard_study(workers)}
    document["performance"] = performance()
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "benchmarks.json").write_text(json.dumps(document, indent=1))
    print(json.dumps({k: document[k] for k in ("safeguards", "performance")}, indent=1))

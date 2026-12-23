"""Compare a measured experiment with the prediction made from its own telemetry."""

from __future__ import annotations

import numpy as np

from .fluid import VULNERABLE, equilibria, surge_tolerance
from .model import ServiceParams
from .simulate import Safeguard, simulate

TAIL_SECONDS = 15
SIMULATION_SEEDS = 5


def estimate_params(document: dict) -> ServiceParams:
    """Calibrate rates from telemetry; protocol settings come from the configuration.

    Both rates are maximum-likelihood estimates: events divided by exposure time.
    The service rate uses total worker-busy time, so idle workers do not bias it.
    """
    config, server = document["config"], document["server"]
    fresh = np.asarray(document["fresh"], dtype=float)
    start = int(config["surge_start"])
    end = int(np.ceil(start + config["surge_duration"]))
    steady = np.concatenate([fresh[:start], fresh[end:]])
    return ServiceParams(
        arrival_rate=float(steady.mean()),
        service_rate=server["completed"] / server["busy_seconds"],
        workers=int(config["workers"]),
        timeout=float(config["timeout"]),
        max_retries=int(config["max_retries"]),
        backoff=float(config["backoff"]),
    )


def assess(document: dict) -> dict:
    """Prediction, observation and whether they agree for one experiment."""
    config = document["config"]
    params = estimate_params(document)
    goodput = np.asarray(document["goodput"], dtype=float)
    fresh = np.asarray(document["fresh"], dtype=float)
    start = int(config["surge_start"])
    safeguard = Safeguard(config["retry_budget"], config["queue_limit"], config["max_wait"])
    protected = safeguard != Safeguard()
    tail_ratio = float(goodput[-TAIL_SECONDS:].sum() / max(fresh[-TAIL_SECONDS:].sum(), 1.0))
    eq = equilibria(params)
    tolerance = surge_tolerance(params, float(config["surge_factor"]))
    observed = tail_ratio < 0.5
    if protected:
        # The fluid model has no safeguards, so take the majority vote of simulations.
        surge = (start, config["surge_duration"], config["surge_factor"])
        votes = [simulate(params, int(config["horizon"]), seed, surge, safeguard)
                 .collapsed(params, TAIL_SECONDS) for seed in range(SIMULATION_SEEDS)]
        predicted = sum(votes) * 2 > SIMULATION_SEEDS
    else:
        predicted = eq.regime != "stable" and config["surge_duration"] > tolerance
    return {
        "id": document["id"],
        "parameters": params.to_dict(),
        "regime": eq.regime,
        "critical_backlog": eq.saddle[0] if eq.regime == VULNERABLE else None,
        "surge_factor": config["surge_factor"],
        "surge_duration": config["surge_duration"],
        "predicted_tolerance": tolerance,
        "safeguards": {key: config[key] for key in
                       ("retry_budget", "queue_limit", "max_wait")},
        "protected": protected,
        "goodput_before": float(goodput[2:start].mean()),
        "tail_goodput_ratio": tail_ratio,
        "peak_backlog": int(max(document["backlog"])),
        "predicted_collapse": bool(predicted),
        "observed_collapse": bool(observed),
        "agrees": bool(predicted) == bool(observed),
    }

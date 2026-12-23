"""Fluid limit: equilibria, separatrix and trigger tolerance.

State (q, o): q requests in the system, o clients waiting to retry.

    a  = lambda + theta * o
    q' = a - mu * min(q, c)
    o' = gamma * p(q) * a - theta * o

In the vulnerable regime 1/(r+1) < rho < 1 there is a stable healthy state and
exactly one saddle, at the critical backlog q* where p(q*) = (1 - rho) / gamma.
Beyond the saddle's stable manifold the backlog grows without bound.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from .model import ServiceParams, timeout_probability

STABLE, VULNERABLE, OVERLOADED = "stable", "vulnerable", "overloaded"


@dataclass(frozen=True)
class Equilibria:
    regime: str
    healthy: tuple[float, float] | None
    saddle: tuple[float, float] | None


def _p(params: ServiceParams, q: float) -> float:
    if q <= params.workers - 1:
        return math.exp(-params.service_rate * params.timeout)
    return float(timeout_probability(params, np.array([q]))[0])


def rhs(params: ServiceParams, q: float, o: float) -> tuple[float, float]:
    offered = params.arrival_rate + params.orbit_rate * o
    dq = offered - params.service_rate * min(max(q, 0.0), params.workers)
    do = params.retry_fraction * _p(params, q) * offered - params.orbit_rate * o
    return dq, do


def equilibria(params: ServiceParams) -> Equilibria:
    rho, gamma = params.utilization, params.retry_fraction

    def surplus(q: float) -> float:
        offered = params.arrival_rate / (1.0 - gamma * _p(params, q))
        return offered - params.service_rate * min(q, params.workers)

    if surplus(params.workers) >= 0:
        return Equilibria(OVERLOADED, None, None)
    healthy_q = brentq(surplus, 0.0, params.workers)
    healthy = (healthy_q, _orbit_at(params, healthy_q))
    if rho * (params.max_retries + 1) <= 1.0:
        return Equilibria(STABLE, healthy, None)
    target = (1.0 - rho) / gamma
    upper = params.workers + 1.0
    while _p(params, upper) < target:
        upper *= 2.0
    q_star = brentq(lambda q: _p(params, q) - target, params.workers, upper)
    return Equilibria(VULNERABLE, healthy, (q_star, _orbit_at(params, q_star)))


def _orbit_at(params: ServiceParams, q: float) -> float:
    p, gamma = _p(params, q), params.retry_fraction
    return gamma * p * params.arrival_rate / (1.0 - gamma * p) / params.orbit_rate


@lru_cache(maxsize=64)
def separatrix(params: ServiceParams, span: float = 60.0) -> np.ndarray:
    """Stable manifold of the saddle as an (n, 2) array sorted by backlog."""
    eq = equilibria(params)
    if eq.saddle is None:
        raise ValueError(f"no separatrix in the {eq.regime} regime")
    q0, o0 = eq.saddle
    h = 1e-4 * max(q0, 1.0)
    offered = params.arrival_rate + params.orbit_rate * o0
    slope = (_p(params, q0 + h) - _p(params, q0 - h)) / (2 * h)
    theta, gamma = params.orbit_rate, params.retry_fraction
    jacobian = np.array(
        [[0.0, theta],
         [gamma * slope * offered, gamma * _p(params, q0) * theta - theta]]
    )
    values, vectors = np.linalg.eig(jacobian)
    direction = np.real(vectors[:, int(np.argmin(np.real(values)))])
    q_max = 4.0 * q0

    def outside(_t, y):
        return min(y[0] + 1.0, y[1] + 1e-6, q_max - y[0], 50.0 * (o0 + q0) - y[1])

    outside.terminal = True
    branches = []
    for sign in (-1.0, 1.0):
        start = np.array([q0, o0]) + sign * 1e-3 * q0 * direction
        sol = solve_ivp(
            lambda _t, y: [-v for v in rhs(params, y[0], y[1])],
            (0.0, span), start, events=outside, rtol=1e-8, atol=1e-8, max_step=0.05,
        )
        branches.append(sol.y.T)
    points = np.vstack([branches[0][::-1], [[q0, o0]], branches[1]])
    points = points[(points[:, 0] >= 0) & (points[:, 1] >= 0)]
    return points[np.argsort(points[:, 0])]


def collapses(params: ServiceParams, q: float, o: float, horizon: float = 600.0) -> bool:
    """Whether the fluid trajectory from (q, o) escapes instead of recovering.

    At the saddle, retries supply exactly the spare capacity: theta * o* = c*mu - lambda.
    With q <= c and o <= o*/2 offered load is therefore below capacity, so entering
    that box certifies recovery.
    """
    eq = equilibria(params)
    if eq.saddle is None:
        return eq.regime == OVERLOADED
    ceiling = 6.0 * eq.saddle[0] + 2.0 * q

    def recovered(_t, y):
        return max(y[0] - params.workers, y[1] - 0.5 * eq.saddle[1])

    def escaped(_t, y):
        return ceiling - y[0]

    if recovered(0.0, (q, o)) <= 0:
        return False
    recovered.terminal = escaped.terminal = True
    sol = solve_ivp(lambda _t, y: rhs(params, y[0], y[1]), (0.0, horizon), [q, o],
                    events=(recovered, escaped), rtol=1e-7, atol=1e-7)
    if sol.t_events[0].size:
        return False
    return bool(sol.t_events[1].size) or sol.y[0, -1] > eq.saddle[0]


def surge_state(params: ServiceParams, factor: float, duration: float) -> tuple[float, float]:
    """State after the arrival rate is multiplied by `factor` for `duration` seconds."""
    eq = equilibria(params)
    if eq.healthy is None:
        raise ValueError("service has no healthy state")
    surged = params.with_arrival_rate(params.arrival_rate * factor)
    sol = solve_ivp(lambda _t, y: rhs(surged, y[0], y[1]), (0.0, duration),
                    list(eq.healthy), rtol=1e-7, atol=1e-7)
    return float(sol.y[0, -1]), float(sol.y[1, -1])


def surge_tolerance(params: ServiceParams, factor: float, limit: float = 600.0) -> float:
    """Longest surge (seconds) from which the service still recovers unaided.

    The surged trajectory is integrated once and stopped where it crosses the
    separatrix of the service at its normal load. Both state variables increase during
    a surge and the separatrix is decreasing, so there is at most one crossing.
    Returns `limit` when there is none.
    """
    eq = equilibria(params)
    if eq.saddle is None:
        return limit if eq.regime == STABLE else 0.0
    surged = params.with_arrival_rate(params.arrival_rate * factor)
    if equilibria(surged).healthy is not None:
        return limit  # The surge fits within capacity, so no backlog builds up.
    curve = separatrix(params)

    def crossing(_t, y):
        return y[1] - np.interp(y[0], curve[:, 0], curve[:, 1], right=0.0)

    crossing.terminal = True
    crossing.direction = 1
    sol = solve_ivp(lambda _t, y: rhs(surged, y[0], y[1]), (0.0, limit), list(eq.healthy),
                    events=crossing, rtol=1e-7, atol=1e-7)
    return float(sol.t_events[0][0]) if sol.t_events[0].size else limit


def safeguards(params: ServiceParams) -> dict:
    """Settings that remove the collapsed state, derived from the equilibrium conditions."""
    rho = params.utilization
    eq = equilibria(params)
    return {
        "max_retry_budget": max(0.0, 1.0 / rho - 1.0),
        "max_safe_arrival_rate": params.capacity / (params.max_retries + 1),
        "queue_limit": int(np.floor(eq.saddle[0] / 2.0)) if eq.saddle else None,
        "shed_fraction_to_recover": max(0.0, 1.0 - 1.0 / (rho * (params.max_retries + 1))),
    }

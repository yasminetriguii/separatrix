"""Finite Markov chain on (q, o): collapse probability and expected time to collapse.

The generator couples each state to at most five neighbours, so both systems are
solved with a sparse LU factorisation. Measured solve time grows as about
states^1.5 (see results/benchmarks.json); a dense factorisation would grow as states^3.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.sparse import coo_matrix, csc_matrix, diags
from scipy.sparse.linalg import splu

from .fluid import equilibria
from .model import ServiceParams, timeout_probability

MAX_STATES = 120_000

# Beyond this the linear system is too ill-conditioned for double precision.
MAX_MEAN_TIME = 1e12


@dataclass
class RiskSurface:
    """`probability[q, o]` is P(collapse before recovery).

    `mean_time_to_collapse` is in seconds without any surge, capped at MAX_MEAN_TIME.
    """

    probability: np.ndarray
    mean_time_to_collapse: float

    def at(self, q: float, o: float) -> float:
        i = int(np.clip(round(q), 0, self.probability.shape[0] - 1))
        j = int(np.clip(round(o), 0, self.probability.shape[1] - 1))
        return float(self.probability[i, j])


def grid_size(params: ServiceParams) -> tuple[int, int]:
    eq = equilibria(params)
    if eq.saddle is None:
        raise ValueError(f"risk surface requires the vulnerable regime, not {eq.regime}")
    q_star, o_star = eq.saddle
    q_cells = int(np.ceil(1.8 * q_star)) + 2
    peak_orbit = params.arrival_rate * params.max_retries / params.orbit_rate
    o_cells = int(np.ceil(min(3.0 * o_star + 20.0, 1.2 * peak_orbit + 20.0))) + 1
    return q_cells, o_cells


def generator(params: ServiceParams, q_cells: int, o_cells: int) -> csc_matrix:
    """Transition-rate matrix. Moves that would leave the grid are clipped to its edge."""
    q, o = np.meshgrid(np.arange(q_cells), np.arange(o_cells), indexing="ij")
    q, o = q.ravel(), o.ravel()
    fails = params.retry_fraction * timeout_probability(params, q)
    fresh = np.full(q.shape, params.arrival_rate)
    retry = params.orbit_rate * o
    moves = [
        (1, 0, fresh * (1 - fails)),
        (1, 1, fresh * fails),
        (1, -1, retry * (1 - fails)),
        (1, 0, retry * fails),
        (-1, 0, params.service_rate * np.minimum(q, params.workers)),
    ]
    rows, cols, rates = [], [], []
    source = q * o_cells + o
    for dq, do, rate in moves:
        target = (np.clip(q + dq, 0, q_cells - 1) * o_cells
                  + np.clip(o + do, 0, o_cells - 1))
        keep = (rate > 0) & (target != source)
        rows.append(source[keep])
        cols.append(target[keep])
        rates.append(rate[keep])
    size = q_cells * o_cells
    off = coo_matrix(
        (np.concatenate(rates), (np.concatenate(rows), np.concatenate(cols))),
        shape=(size, size),
    ).tocsc()
    return (off - diags(np.asarray(off.sum(axis=1)).ravel())).tocsc()


def risk_surface(params: ServiceParams) -> RiskSurface:
    q_cells, o_cells = grid_size(params)
    size = q_cells * o_cells
    if size > MAX_STATES:
        raise ValueError(f"{size} states exceeds the limit of {MAX_STATES}")
    rates = generator(params, q_cells, o_cells)
    index = np.arange(size)
    q, o = index // o_cells, index % o_cells
    eq = equilibria(params)
    collapsed = q == q_cells - 1
    recovered = (q <= params.workers) & (o <= max(1.0, 0.1 * eq.saddle[1]))

    inner = ~(collapsed | recovered)
    system = rates[inner][:, inner].tocsc()
    boundary = np.asarray(rates[inner][:, collapsed].sum(axis=1)).ravel()
    probability = np.zeros(size)
    probability[collapsed] = 1.0
    probability[inner] = splu(system).solve(-boundary)

    alive = ~collapsed
    times = np.zeros(size)
    times[alive] = splu(rates[alive][:, alive].tocsc()).solve(-np.ones(alive.sum()))
    start = int(round(eq.healthy[0])) * o_cells + int(round(eq.healthy[1]))
    return RiskSurface(np.clip(probability, 0, 1).reshape(q_cells, o_cells),
                       min(float(times[start]), MAX_MEAN_TIME))

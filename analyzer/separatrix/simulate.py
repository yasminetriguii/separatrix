"""Event-driven simulation with exact per-client attempt counts.

The simulator does not use the retry closure or the exponential retry delay assumed
by the fluid and Markov models, so it serves as an independent check on both.
"""

from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass
from itertools import count

import numpy as np

from .model import ServiceParams


@dataclass(frozen=True)
class Safeguard:
    """Optional protections. None leaves the corresponding one disabled.

    retry_budget: retries allowed per fresh request (token bucket).
    queue_limit: requests in the system beyond which new ones are rejected.
    max_wait: seconds in the queue after which a request is discarded unserved.
    """

    retry_budget: float | None = None
    queue_limit: int | None = None
    max_wait: float | None = None


@dataclass
class SimulationResult:
    """Per-second series. `orbit` counts clients whose current attempt fails and who retry."""

    time: np.ndarray
    backlog: np.ndarray
    orbit: np.ndarray
    goodput: np.ndarray
    offered: np.ndarray

    def collapsed(self, params: ServiceParams, tail: int = 20) -> bool:
        """Goodput over the final `tail` seconds is below half the arrival rate."""
        return float(self.goodput[-tail:].mean()) < 0.5 * params.arrival_rate


class _Attempt:
    __slots__ = ("arrived", "number", "answered")

    def __init__(self, arrived: float, number: int) -> None:
        self.arrived, self.number, self.answered = arrived, number, False


def simulate(params: ServiceParams, horizon: int, seed: int = 0,
             surge: tuple[float, float, float] | None = None,
             safeguard: Safeguard = Safeguard()) -> SimulationResult:
    """Simulate `horizon` seconds. `surge` is (start, duration, arrival-rate factor)."""
    rng = np.random.default_rng(seed)
    order = count()
    peak = params.arrival_rate * (max(1.0, surge[2]) if surge else 1.0)
    goodput, offered, backlog = (np.zeros(horizon) for _ in range(3))
    orbit_change = np.zeros(horizon + 1)
    events: list[tuple] = []
    queue: deque[_Attempt] = deque()
    busy, tokens, sampled = 0, 0.0, 0

    def schedule(when: float, kind: str, attempt: _Attempt | None = None, number: int = 0):
        heapq.heappush(events, (when, next(order), kind, attempt, number))

    def fail(attempt: _Attempt, now: float) -> None:
        nonlocal tokens
        if attempt.number >= params.max_retries:
            return
        if safeguard.retry_budget is not None:
            if tokens < 1.0:
                return
            tokens -= 1.0
        retry_at = now + (rng.exponential(params.backoff) if params.backoff else 0.0)
        schedule(retry_at, "retry", number=attempt.number + 1)
        orbit_change[min(int(attempt.arrived) + 1, horizon)] += 1
        orbit_change[min(int(retry_at) + 1, horizon)] -= 1

    def submit(now: float, number: int) -> None:
        offered[int(now)] += 1
        attempt = _Attempt(now, number)
        limit = safeguard.queue_limit
        if limit is not None and busy + len(queue) >= limit:
            fail(attempt, now)
            return
        queue.append(attempt)
        schedule(now + params.timeout, "deadline", attempt)

    schedule(rng.exponential(1.0 / peak), "arrive")
    while events:
        now, _, kind, attempt, number = heapq.heappop(events)
        while sampled < horizon and sampled <= now:
            backlog[sampled] = busy + len(queue)
            sampled += 1
        if now >= horizon:
            break
        if kind == "arrive":
            schedule(now + rng.exponential(1.0 / peak), "arrive")
            surging = surge and surge[0] <= now < surge[0] + surge[1]
            rate = params.arrival_rate * (surge[2] if surging else 1.0)
            if rng.random() < rate / peak:
                if safeguard.retry_budget is not None:
                    tokens = min(tokens + safeguard.retry_budget, 10.0)
                submit(now, 0)
        elif kind == "retry":
            submit(now, number)
        elif kind == "deadline":
            if not attempt.answered:
                fail(attempt, now)
        else:
            busy -= 1
            if now - attempt.arrived <= params.timeout:
                attempt.answered = True
                goodput[int(now)] += 1
        while queue and busy < params.workers:
            head = queue.popleft()
            if safeguard.max_wait is not None and now - head.arrived > safeguard.max_wait:
                continue
            busy += 1
            schedule(now + rng.exponential(1.0 / params.service_rate), "finish", head)
    return SimulationResult(np.arange(horizon, dtype=float), backlog,
                            np.cumsum(orbit_change[:horizon]), goodput, offered)

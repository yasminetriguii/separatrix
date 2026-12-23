"""Open-loop load generator that runs a campaign of surge experiments.

Clients arrive as a Poisson process regardless of how the service is responding,
abandon each attempt after a timeout, and retry after an exponential backoff. Each
experiment is uploaded as one JSON document and announced on a queue for assessment.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import time

import storage

HOST = os.environ.get("TARGET_HOST", "localhost")
PORT = int(os.environ.get("TARGET_PORT", "8080"))

DEFAULTS = {
    "arrival_rate": 56.0, "service_rate": 10.0, "workers": 8, "timeout": 2.0,
    "max_retries": 3, "backoff": 0.5, "surge_factor": 2.0, "surge_start": 15,
    "surge_duration": 5.0, "horizon": 75, "seed": 1,
    "retry_budget": None, "queue_limit": None, "max_wait": None,
}


async def call(method: str, path: str, document: dict | None = None) -> tuple[int, dict]:
    reader, writer = await asyncio.open_connection(HOST, PORT)
    try:
        body = json.dumps(document).encode() if document is not None else b""
        writer.write(f"{method} {path} HTTP/1.1\r\nHost: {HOST}\r\n"
                     f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        await writer.drain()
        raw = await reader.read()
        head, _, payload = raw.partition(b"\r\n\r\n")
        return int(head.split(b" ")[1]), json.loads(payload)
    finally:
        writer.close()


class Experiment:
    def __init__(self, config: dict) -> None:
        self.config = {**DEFAULTS, **config}
        horizon = int(self.config["horizon"])
        self.offered, self.goodput, self.fresh, self.errors = ([0] * horizon for _ in range(4))
        self.orbit_change = [0] * (horizon + 1)
        self.backlog = [0] * horizon
        self.tokens = 0.0
        self.random = random.Random(self.config["seed"])
        self.start = 0.0

    def second(self) -> int:
        return int(time.monotonic() - self.start)

    def add(self, series: list, amount: int = 1) -> None:
        index = self.second()
        if 0 <= index < len(series):
            series[index] += amount

    def may_retry(self, number: int) -> bool:
        if number >= self.config["max_retries"]:
            return False
        if self.config["retry_budget"] is None:
            return True
        if self.tokens < 1.0:
            return False
        self.tokens -= 1.0
        return True

    async def client(self) -> None:
        for number in range(self.config["max_retries"] + 1):
            began = self.second()
            self.add(self.offered)
            try:
                status, _ = await asyncio.wait_for(call("GET", "/work"), self.config["timeout"])
                if status == 200:
                    self.add(self.goodput)
                    return
            except asyncio.TimeoutError:
                pass
            except (OSError, IndexError, ValueError):
                self.add(self.errors)
            if not self.may_retry(number):
                return
            await asyncio.sleep(self.random.expovariate(1.0 / self.config["backoff"]))
            last = len(self.orbit_change) - 1
            self.orbit_change[min(began + 1, last)] += 1
            self.orbit_change[min(self.second() + 1, last)] -= 1

    async def sample_backlog(self) -> None:
        for index in range(len(self.backlog)):
            await asyncio.sleep(max(0.0, self.start + index - time.monotonic()))
            _, state = await call("GET", "/state")
            self.backlog[index] = state["backlog"]

    async def run(self) -> dict:
        cfg = self.config
        await call("POST", "/reset", {k: cfg[k] for k in (
            "workers", "service_rate", "queue_limit", "max_wait", "seed")})
        self.start = time.monotonic()
        sampler = asyncio.ensure_future(self.sample_backlog())
        tasks: set[asyncio.Task] = set()
        due = 0.0
        while True:
            surging = cfg["surge_start"] <= due < cfg["surge_start"] + cfg["surge_duration"]
            rate = cfg["arrival_rate"] * (cfg["surge_factor"] if surging else 1.0)
            due += self.random.expovariate(rate)
            if due >= cfg["horizon"]:
                break
            await asyncio.sleep(max(0.0, self.start + due - time.monotonic()))
            self.add(self.fresh)
            if cfg["retry_budget"] is not None:
                self.tokens = min(self.tokens + cfg["retry_budget"], 10.0)
            task = asyncio.ensure_future(self.client())
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        await sampler
        _, final = await call("GET", "/state")
        for task in list(tasks):
            task.cancel()
        orbit, level = [], 0
        for change in self.orbit_change[:-1]:
            level += change
            orbit.append(level)
        return {"config": cfg, "fresh": self.fresh, "offered": self.offered,
                "goodput": self.goodput, "backlog": self.backlog, "orbit": orbit,
                "errors": self.errors, "server": final}


async def main() -> None:
    campaign = json.loads(os.environ.get("CAMPAIGN", "[{}]"))
    run_id = os.environ.get("RUN_ID") or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    for index, config in enumerate(campaign):
        document = await Experiment(config).run()
        name = f"{run_id}-{index:02d}"
        document["id"] = name
        tail = sum(document["goodput"][-15:]) / 15
        print(json.dumps({"event": "experiment", "id": name, "tail_goodput": round(tail, 1),
                          "surge_duration": document["config"]["surge_duration"],
                          "errors": sum(document["errors"])}), flush=True)
        if os.environ.get("STORAGE_ACCOUNT"):
            storage.upload_json("experiments", f"{name}.json", document)
            storage.enqueue("assessments", {"id": name})
        else:
            with open(os.path.join(sys.argv[1] if len(sys.argv) > 1 else ".",
                                   f"{name}.json"), "w", encoding="utf-8") as handle:
                json.dump(document, handle)


if __name__ == "__main__":
    asyncio.run(main())

"""Service under test: a FIFO queue in front of a fixed pool of workers.

Service times are exponential waits, which models a pool of connections to a slow
dependency and keeps capacity independent of CPU throttling. As in most RPC servers,
queued work is not cancelled when its client disconnects.

    GET  /work    queue one request and return when it has been served
    GET  /state   counters and current backlog
    POST /reset   clear the queue and apply a new configuration
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
from collections import deque


class Service:
    def __init__(self) -> None:
        self.generation = 0
        self.configure({})

    def configure(self, options: dict) -> None:
        self.generation += 1
        self.workers = int(options.get("workers", 8))
        self.service_rate = float(options.get("service_rate", 10.0))
        self.queue_limit = options.get("queue_limit")
        self.max_wait = options.get("max_wait")
        self.random = random.Random(options.get("seed"))
        self.queue: deque = deque()
        self.busy = self.completed = self.rejected = self.dropped = 0
        self.busy_seconds = 0.0

    def submit(self) -> asyncio.Future | None:
        if self.queue_limit is not None and self.busy + len(self.queue) >= self.queue_limit:
            self.rejected += 1
            return None
        future = asyncio.get_running_loop().create_future()
        self.queue.append((time.monotonic(), future))
        self._dispatch()
        return future

    def _dispatch(self) -> None:
        while self.queue and self.busy < self.workers:
            arrived, future = self.queue.popleft()
            if self.max_wait is not None and time.monotonic() - arrived > self.max_wait:
                self.dropped += 1
                if not future.done():
                    future.set_result(False)
                continue
            self.busy += 1
            asyncio.ensure_future(self._serve(future, self.generation))

    async def _serve(self, future: asyncio.Future, generation: int) -> None:
        started = time.monotonic()
        await asyncio.sleep(self.random.expovariate(self.service_rate))
        if generation != self.generation:
            return
        self.busy -= 1
        self.completed += 1
        self.busy_seconds += time.monotonic() - started
        if not future.done():
            future.set_result(True)
        self._dispatch()

    def state(self) -> dict:
        return {"backlog": self.busy + len(self.queue), "completed": self.completed,
                "rejected": self.rejected, "dropped": self.dropped,
                "busy_seconds": self.busy_seconds}


SERVICE = Service()


async def route(method: str, path: str, body: bytes, reader: asyncio.StreamReader):
    if path == "/work":
        future = SERVICE.submit()
        if future is None:
            return 503, {"error": "queue full"}
        hangup = asyncio.ensure_future(reader.read(1))
        await asyncio.wait({future, hangup}, return_when=asyncio.FIRST_COMPLETED)
        if not future.done():
            return None  # Client left; its request stays in the queue.
        hangup.cancel()
        return (200, {"ok": True}) if future.result() else (503, {"error": "expired"})
    if path == "/state":
        return 200, SERVICE.state()
    if path == "/reset" and method == "POST":
        SERVICE.configure(json.loads(body or b"{}"))
        return 200, SERVICE.state()
    return 404, {"error": "not found"}


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
        lines = head.split("\r\n")
        method, path, _ = lines[0].split(" ", 2)
        length = next((int(line.split(":")[1]) for line in lines[1:]
                       if line.lower().startswith("content-length:")), 0)
        body = await reader.readexactly(length) if length else b""
        answer = await route(method, path, body, reader)
        if answer is not None:
            payload = json.dumps(answer[1]).encode()
            writer.write(f"HTTP/1.1 {answer[0]} -\r\nContent-Type: application/json\r\n"
                         f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode()
                         + payload)
            await writer.drain()
    except (asyncio.IncompleteReadError, ConnectionError, ValueError):
        pass
    finally:
        writer.close()


async def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    server = await asyncio.start_server(handle, "0.0.0.0", port, backlog=4096)
    print(json.dumps({"event": "listening", "port": port}), flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())

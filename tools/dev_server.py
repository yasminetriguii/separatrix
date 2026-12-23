"""Serve the analyzer locally without the Functions host.

Reads experiment documents from a directory instead of Blob Storage:

    python tools/dev_server.py results/experiments
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analyzer"))

import azure.functions as func  # noqa: E402
import function_app  # noqa: E402
from separatrix.assess import assess  # noqa: E402

DATA = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "results" / "experiments")
POST = {"/api/analyze": function_app.analyze, "/api/risk": function_app.risk}


class Handler(BaseHTTPRequestHandler):
    def send(self, body: bytes, kind: str = "application/json", status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/":
            page = ROOT / "analyzer" / "ui" / "index.html"
            self.send(page.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/experiments":
            documents = [json.loads(p.read_text()) for p in sorted(DATA.glob("*.json"))]
            self.send(json.dumps([assess(d) for d in documents]).encode())
        else:
            match = {f"/api/experiments/{p.stem}": p for p in DATA.glob("*.json")}
            path = match.get(self.path)
            self.send(path.read_bytes() if path else b"{}", status=200 if path else 404)

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        handler = POST[self.path].build().get_user_function()
        response = handler(func.HttpRequest("POST", self.path, body=body))
        self.send(response.get_body(), status=response.status_code)

    def log_message(self, *_args) -> None:
        pass


if __name__ == "__main__":
    print("http://localhost:8000")
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()

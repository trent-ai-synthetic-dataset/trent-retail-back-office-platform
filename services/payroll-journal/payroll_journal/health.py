"""Tiny /healthz for the compose healthcheck while the loop runs."""

import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class RunStatus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.last_run_at: str | None = None
        self.last_ok: bool | None = None
        self.last_error: str | None = None
        self.posted_total = 0

    def finished(self, ok: bool, posted: int = 0, error: str | None = None) -> None:
        with self._lock:
            self.last_run_at = datetime.now(UTC).isoformat(timespec="seconds")
            self.last_ok = ok
            self.last_error = error
            self.posted_total += posted

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "status": "ok" if self.last_ok is not False else "degraded",
                "last_run_at": self.last_run_at,
                "last_ok": self.last_ok,
                "last_error": self.last_error,
                "posted_total": self.posted_total,
            }


def serve(status: RunStatus, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/healthz":
                self.send_error(404)
                return
            body = json.dumps(status.snapshot()).encode()
            self.send_response(200 if status.last_ok is not False else 503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: object) -> None:
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, name="healthz", daemon=True).start()
    return server

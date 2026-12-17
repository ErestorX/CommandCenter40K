"""The bridge's HTTP server: on 127.0.0.1 only, on a free port, in a thread of its own.

Every request needs `Authorization: Bearer <token>` (401 otherwise). A request whose Host isn't
127.0.0.1:<port> or localhost:<port>, or that has an Origin header, is refused (403): the bridge is not for
browsers (DNS rebinding). Paths start with /v1; a route is (method, pattern) -> handler(match, query, body),
which returns a dict (the envelope's fields are the handler's: as_of, source, saved), or (status, dict) for
another status than 200 (202: an action asked), or raises BridgeError.

    server = BridgeServer(routes, token)
    server.start()          # server.port
    server.stop()"""
from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

MAX_BODY = 1 << 20                  # bytes: an action's request is small


class BridgeError(Exception):
    """An error as the contract writes it: {"error": {code, message, names?}}, with its HTTP status."""

    def __init__(self, status: int, code: str, message: str, names: list[str] | None = None,
                 retry_after: float | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.names, self.retry_after = status, code, message, names, retry_after

    def body(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.names is not None:
            err["names"] = self.names
        if self.retry_after is not None:
            err["retry_after"] = self.retry_after
        return {"error": err}


Handler = Callable[[re.Match, dict[str, str], dict | None], dict]


class BridgeServer:
    def __init__(self, routes: list[tuple[str, str, Handler]], token: str):
        self.routes = [(method, re.compile(f"^{pattern}$"), handler) for method, pattern, handler in routes]
        self.token = token
        self.last_request = time.monotonic()            # for the headless bridge's idle time
        self._http: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._http.server_address[1] if self._http else 0

    def start(self) -> int:
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):              # no console: the packaged app has none
                pass

            def do_GET(self):
                bridge._serve(self, "GET")

            def do_POST(self):
                bridge._serve(self, "POST")

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._http.daemon_threads = True
        self._thread = threading.Thread(target=self._http.serve_forever, name="servitor-bridge", daemon=True)
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._http:
            self._http.shutdown()
            self._http.server_close()
            self._http = None

    # ---------------- one request
    def _serve(self, req: BaseHTTPRequestHandler, method: str) -> None:
        self.last_request = time.monotonic()
        try:
            body = self._answer(req, method)
            status, body = body if isinstance(body, tuple) else (200, body)
        except BridgeError as e:
            status, body = e.status, e.body()
        except Exception as e:  # noqa: BLE001 - a bug of a handler: said, the bridge keeps serving
            status, body = 500, BridgeError(500, "internal", f"{type(e).__name__}: {e}").body()
        data = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        req.send_response(status)
        req.send_header("Content-Type", "application/json; charset=utf-8")
        req.send_header("Content-Length", str(len(data)))
        req.end_headers()
        req.wfile.write(data)

    def _answer(self, req: BaseHTTPRequestHandler, method: str) -> dict:
        host = req.headers.get("Host", "")
        if req.headers.get("Origin") is not None or host not in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            raise BridgeError(403, "forbidden", "The bridge answers local tools only")
        if req.headers.get("Authorization", "") != f"Bearer {self.token}":
            raise BridgeError(401, "unauthorized", "Missing or wrong token")
        url = urlsplit(req.path)
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        body = None
        if method == "POST":
            length = int(req.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise BridgeError(400, "bad_request", "Request too large")
            try:
                body = json.loads(req.rfile.read(length) or b"{}")
            except ValueError:
                raise BridgeError(400, "bad_request", "The body isn't JSON") from None
        path = unquote(url.path)
        for m, pattern, handler in self.routes:
            match = pattern.match(path)
            if match and m == method:
                return handler(match, query, body)
        raise BridgeError(404, "not_found", f"No such endpoint: {method} {path}")

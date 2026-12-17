"""The bridge without windows: `python main.py --bridge-only` (or `python -m command_center bridge`, or the
packaged app with --bridge-only), which the Servitor starts when the app isn't running. It serves the saved
work and the meta (its PostgreSQL started as the app starts it); what only a window knows is 409 not_live.
It stops after IDLE seconds without a request, when the app starts (the app stops it: its pid is in the
discovery file), or when the file names another bridge."""
from __future__ import annotations

import os
import secrets
import signal
import time

from command_center.bridge import discovery
from command_center.bridge.provider import Provider
from command_center.bridge.server import BridgeServer

IDLE = 600                      # seconds
CHECK = 5                       # seconds between two looks at the idle time and the discovery file


def main() -> int:
    from command_center import uwur_key
    from command_center.context import AppContext
    uwur_key.use_saved_key()
    problem = uwur_key.database_problem()
    if problem:                                 # no key: nothing UWUr knows can be read
        print(problem)
        return 1
    ctx = AppContext()
    server = BridgeServer(Provider(ctx, "headless").routes(), secrets.token_urlsafe(32))
    stopping = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.append(True))
    port = server.start()
    discovery.write({"port": port, "token": server.token, "pid": os.getpid(), "mode": "headless"})
    try:
        while not stopping:
            time.sleep(CHECK)
            ours = ((discovery.read() or {}).get("live") or {}).get("pid") == os.getpid()
            if not ours or time.monotonic() - server.last_request > IDLE:
                break
    finally:
        server.stop()
        discovery.clear(os.getpid())
        ctx.close()
    return 0

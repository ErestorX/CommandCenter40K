"""The Servitor's actions: asked by POST, done only once the user accepts them in the app.

An action is pending (the app shows its prompt), then accepted (being done), declined, done, failed or
expired (no answer within EXPIRY seconds). The registry is shared by the bridge's thread, which creates and
reads actions, and the windows' thread, which answers them."""
from __future__ import annotations

import threading
import time

EXPIRY = 120                    # seconds a pending action waits for the user
KINDS = ("open_auspex", "show_in_faction_review", "add_optimizer_test", "place_unit")
FINAL = ("declined", "done", "failed", "expired")


class Actions:
    def __init__(self):
        self._lock = threading.Lock()
        self._items: dict[str, dict] = {}
        self._n = 0

    def new(self, kind: str, request: dict, description: str) -> dict:
        with self._lock:
            self._n += 1
            a = {"id": f"act-{self._n}", "kind": kind, "status": "pending", "message": "", "description": description,
                 "request": request, "created": time.time()}
            self._items[a["id"]] = a
            return dict(a)

    def get(self, action_id: str) -> dict | None:
        with self._lock:
            a = self._items.get(action_id)
            if a is None:
                return None
            if a["status"] == "pending" and time.time() - a["created"] > EXPIRY:
                a["status"], a["message"] = "expired", "Not answered in the app within two minutes"
            return dict(a)

    def set(self, action_id: str, status: str, message: str = "") -> bool:
        """Move an action on; False when it has already ended (expired before the user answered)."""
        with self._lock:
            a = self._items.get(action_id)
            if a is None or a["status"] in FINAL:
                return False
            if a["status"] == "pending" and time.time() - a["created"] > EXPIRY:
                a["status"], a["message"] = "expired", "Not answered in the app within two minutes"
                return False
            a["status"], a["message"] = status, message
            return True

    def ids(self) -> list[str]:
        with self._lock:
            return list(self._items)

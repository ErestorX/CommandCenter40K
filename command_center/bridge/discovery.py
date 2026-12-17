"""The discovery file: where the Servitor finds the bridge, whatever folder the app is installed in.

    %LOCALAPPDATA%\\CommandCenter40K\\servitor_bridge.json           Windows
    ~/Library/Application Support/CommandCenter40K/...              macOS
    $XDG_STATE_HOME/CommandCenter40K/... (~/.local/state)           elsewhere

{"api", "app_version", "user_data", "live": {port, token, pid, mode, started_at} | null, "headless": argv}.
The app writes `live` when its bridge starts, and `null` when it stops: the file stays, to say where the app
is and how to start its bridge without windows (`headless`). The token is new at every start."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

from command_center import config

API = 1
FOLDER = "CommandCenter40K"
FILE = "servitor_bridge.json"


def folder() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / FOLDER


def path() -> Path:
    return Path(os.environ.get("CC40K_BRIDGE_FILE") or folder() / FILE)      # the tests' own


def app_version() -> str:
    from command_center.release import current_version
    return current_version() or "dev"


def headless_command() -> list[str]:
    """How to start the bridge without windows: the packaged app with --bridge-only, or the source's main.py."""
    if config.FROZEN:
        return [sys.executable, "--bridge-only"]
    return [sys.executable, str(config.APP_DIR / "main.py"), "--bridge-only"]


def read() -> dict | None:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write(live: dict | None) -> None:
    """Say where the bridge is (live: {port, token, pid, mode}), or that it isn't running (None)."""
    if live is not None:
        live = {**live, "started_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    data = {"api": API, "app_version": app_version(), "user_data": str(config.USER_DATA_DIR), "live": live,
            "headless": headless_command()}
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    part = p.with_suffix(".part")
    part.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(part, p)                                     # never half written
    if sys.platform != "win32":
        os.chmod(p, 0o600)                                  # the token: the user's alone


def clear(pid: int) -> None:
    """The bridge of process `pid` stops: `live` goes null, unless another process wrote it since."""
    data = read()
    if data and (data.get("live") or {}).get("pid") == pid:
        write(None)

"""Ask the Servitor: open a Claude Code session on the Servitor (WarhammerServitor), with one short line saying
where the user is in the app; the Servitor reads the rest through the bridge (/v1/context).

The Servitor knows how to launch itself on this computer: `servitor setup --launch "<prompt>"` prints the
command (Windows Terminal, else cmd). The app finds `servitor` in the file `servitor setup` writes next to the
bridge's discovery file (servitor.json: {"command": [...]}), else on the PATH."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

from command_center.bridge import discovery

SERVITOR_FILE = "servitor.json"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0         # CREATE_NO_WINDOW
WINDOWS = {"launcher": "the launcher", "auspex": "the Armies Auspex", "optimizer": "the Engagement Optimizer",
           "optimizer_results": "the Engagement Optimizer's results", "holomap": "the Field Holomap",
           "score_oracle": "the Score Oracle", "cogitator": "the Disposition Cogitator",
           "faction_review": "the Faction Review"}
NOT_SET_UP = ("The Servitor isn't set up on this computer: in the WarhammerServitor folder, run  servitor setup  once "
              "(it registers the Servitor with Claude Code and tells Command Center where it is).")


def servitor_command() -> list[str] | None:
    """How to run `servitor`: as its setup recorded it, else from the PATH; None when it is nowhere."""
    try:
        data = json.loads((discovery.path().parent / SERVITOR_FILE).read_text(encoding="utf-8"))
        command = data.get("command") if isinstance(data, dict) else None
        if isinstance(command, list) and command and all(isinstance(c, str) for c in command):
            return command
    except (OSError, ValueError):
        pass
    found = shutil.which("servitor")
    return [found] if found else None


def context_prompt(context: dict) -> str:
    """One line for Claude: the window, the lists and the units (bridge_host.describe's names)."""
    where = WINDOWS.get(context.get("window", ""), "Command Center")
    units = [u["name"] for u in context.get("units", []) if u.get("name")]
    lists = [n for n in context.get("lists", []) if n]
    detail = " vs ".join(units) if units else " vs ".join(lists)
    extra = context.get("faction") or ""
    what = ": ".join(x for x in (f"I'm in Command Center's {where.removeprefix('the ')}", detail or extra) if x)
    return f"{what}. Read the app context first."


def launch(prompt: str) -> str | None:
    """Open the Servitor's session with that prompt. None when it went; else what went wrong, in a sentence."""
    command = servitor_command()
    if command is None:
        return NOT_SET_UP
    try:
        done = subprocess.run([*command, "setup", "--launch", prompt], capture_output=True, text=True, timeout=30,
                              stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"The Servitor couldn't be asked how to start: {e}"
    line = (done.stdout or "").strip().splitlines()[-1:] if done.returncode == 0 else []
    if not line:
        return f"The Servitor couldn't say how to start: {(done.stderr or done.stdout or '').strip()[-300:]}"
    try:
        open_session(line[0])
    except OSError as e:
        return f"The Servitor's session couldn't be opened: {e}"
    return None


def open_session(command_line: str) -> None:
    """Run the command `servitor setup --launch` printed (a terminal with Claude Code), and let it go."""
    subprocess.Popen(command_line, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)

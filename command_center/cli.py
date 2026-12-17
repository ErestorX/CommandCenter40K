"""
Command line:

    python -m command_center                    # graphical app (same as: python main.py)
    python -m command_center fetch [--force]    # download / refresh the missions and the layouts
    python -m command_center bridge             # the Servitor's bridge, without windows

Unit stats and duels are UWUr's: see its own tools (https://github.com/ErestorX/UWUr, docs/api.md).
Rules: UWUr, from Wahapedia (https://wahapedia.ru). Rules, names and stats are (c) Games Workshop.
"""
from __future__ import annotations

import argparse
import sys


def cmd_ui(a):
    from command_center.ui.app import main as ui_main
    ui_main()


def cmd_bridge(a):
    from command_center.bridge.headless import main as bridge_main
    raise SystemExit(bridge_main())


def cmd_fetch(rest: list[str]):
    from command_center.data import fetch
    fetch.main(rest)


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "fetch":            # fetch owns its own argument parser
        cmd_fetch(argv[1:])
        return
    ap = argparse.ArgumentParser(prog="python -m command_center", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("ui", help="graphical app (default)").set_defaults(fn=cmd_ui)
    sub.add_parser("bridge", help="the Servitor's bridge, without windows").set_defaults(fn=cmd_bridge)
    sub.add_parser("fetch", help="download / refresh the missions and layouts (see: python -m command_center fetch -h)")
    a = ap.parse_args(argv)
    if not a.cmd:
        a = ap.parse_args(["ui"])
    a.fn(a)

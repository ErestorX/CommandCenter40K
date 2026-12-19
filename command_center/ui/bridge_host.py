"""The bridge in the running app (command_center.bridge): started with the app, stopped when it quits.

The bridge serves on a thread of its own; what only the windows know (which one the user looks at, what is
selected in it) is read on the windows' thread (MainThread.run). The window the user looks at is the last
of the app's windows to have had the focus: while the user talks to Claude, Command Center isn't active."""
from __future__ import annotations

import os
import secrets
import signal
import time
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget

from command_center.bridge.actions import EXPIRY

from command_center.bridge import discovery
from command_center.bridge.provider import Provider
from command_center.bridge.server import BridgeServer
from command_center.ui.widgets import button, label

if TYPE_CHECKING:
    from command_center.ui.app import App

# a window's class -> its name in the contract
KINDS = {"App": "launcher", "AuspexWindow": "auspex", "OptimizerWindow": "optimizer", "ResultsWindow": "optimizer_results",
         "HolomapWindow": "holomap", "ScoreOracle": "score_oracle", "CogitatorWindow": "cogitator",
         "FactionReviewWindow": "faction_review"}


class MainThread(QObject):
    """Runs a function on the windows' thread and hands back what it returns (or raises)."""

    _call = Signal(object)

    def __init__(self):
        super().__init__()
        self._call.connect(self._run, Qt.BlockingQueuedConnection)

    @staticmethod
    def _run(job):
        job()

    def run(self, fn):
        if QThread.currentThread() is self.thread():
            return fn()
        box: dict = {}

        def job():
            try:
                box["value"] = fn()
            except BaseException as e:  # noqa: BLE001 - raised again on the caller's thread
                box["error"] = e
        self._call.emit(job)
        if "error" in box:
            raise box["error"]
        return box["value"]


def kind(w) -> str:
    return KINDS.get(type(w).__name__, type(w).__name__)


kind_of = kind


def unit_row(army, index, role: str) -> dict | None:
    if index is None or army is None or not 0 <= index < len(army.labels):
        return None
    return {"path": str(army.path), "index": index, "name": army.labels[index], "role": role}


def describe(w) -> dict:
    """What the user looks at in a window: {window, list_paths, unit_paths, and what is particular to it}."""
    out = {"window": kind(w), "list_paths": [], "unit_paths": []}
    sel = getattr(w, "selection", None)
    if sel is not None:
        out["list_paths"] = [str(sel.attacker.path), str(sel.defender.path)]
    k = out["window"]
    if k == "launcher":
        out["list_paths"] = [str(p) if p else None for p in (w.launcher.att.selected_path, w.launcher.dfn.selected_path)]
    elif k == "auspex":
        out["phase"] = w.phase
        out["unit_paths"] = [r for r in (unit_row(p.army, p.units_tree.selected_key(), p.role) for p in (w.left, w.right))
                             if r]
    elif k == "optimizer":
        out["swing"] = w.swing
        out["unit_paths"] = [r for r in (unit_row(p.army, p.units_tree.selected_key(), p.role) for p in (w.left, w.right))
                             if r]
    elif k == "holomap":
        if w.selected:
            m, key = w.selected
            role, _, row = key.partition(":")
            army = w.armies.get(role)
            index = int(row[1:]) if row[1:].isdigit() else None
            r = unit_row(army, index, role)
            out["unit_paths"] = [r] if r else []
            out["board"] = (m.layout_data or {}).get("id")
        out["boards"] = [(m.layout_data or {}).get("id") for m, t in zip(w.maps, w.shown) if t.isChecked()]
    elif k == "faction_review":
        out["faction"] = w.view
    elif k == "cogitator":
        out["pairing"] = list(w.pair) if w.pair else None
    return out


class ActionPrompt(QWidget):
    """The Servitor asks to do something: a small window above the others, Accept or Decline, gone after
    EXPIRY seconds. It doesn't block the app."""

    def __init__(self, description: str, on_answer):
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("Command Center 40K — the Servitor asks")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.on_answer = on_answer
        self.answered = False
        col = QVBoxLayout(self)
        col.addWidget(label("The Servitor asks to", "muted"))
        text = label(description[:1].upper() + description[1:] + ".", wrap=True)
        text.setMinimumWidth(420)
        col.addWidget(text)
        row = QHBoxLayout()
        row.addStretch(1)
        self.decline_btn = button("Decline", lambda: self.answer(False))
        self.accept_btn = button("Accept", lambda: self.answer(True), "accent")
        row.addWidget(self.decline_btn)
        row.addWidget(self.accept_btn)
        col.addLayout(row)
        QTimer.singleShot(EXPIRY * 1000, self.close)

    def answer(self, accepted: bool):
        if not self.answered:
            self.answered = True
            self.on_answer(accepted)
        self.close()

    def closeEvent(self, event):
        if not self.answered:                                   # closed, or out of time: not accepted
            self.answered = True
            self.on_answer(None)
        super().closeEvent(event)


class BridgeHost:
    def __init__(self, app: "App"):
        self.app = app
        self.main = MainThread()
        self.last_window = app                          # the window the user last had the focus in
        QApplication.instance().focusWindowChanged.connect(self._focused)
        self.provider = Provider(app.ctx, "app", live=lambda what, **kw: self.main.run(lambda: self.answer(what, **kw)),
                                 open_lists=lambda: self.main.run(self.open_lists))
        self.server = BridgeServer(self.provider.routes(), secrets.token_urlsafe(32))
        self.prompts: dict[str, ActionPrompt] = {}              # the actions waiting for the user, by id

    def start(self) -> None:
        stop_headless()
        port = self.server.start()
        discovery.write({"port": port, "token": self.server.token, "pid": os.getpid(), "mode": "app"})

    def stop(self) -> None:
        self.server.stop()
        discovery.clear(os.getpid())

    def _focused(self, window):
        if window is None:
            return
        for w in QApplication.topLevelWidgets():
            if w.windowHandle() is window and kind(w) in KINDS.values():
                self.last_window = w
                return

    def windows(self) -> list:
        return [self.app, *self.app.open_windows]

    def answer(self, what: str, **kw) -> dict | None:
        alive = [w for w in self.windows() if _visible(w)]
        if what == "windows":
            return {"windows": [kind(w) for w in alive]}
        if what == "context":
            return describe(self.last_window if _visible(self.last_window) else (alive[-1] if alive else self.app))
        return getattr(self, f"_{what}")(alive, **kw)

    # ---------------- actions
    def _prompt(self, alive, action: dict) -> dict:
        """Ask the user (the window shows; this returns at once)."""
        aid = action["id"]

        def answered(accepted):
            self.prompts.pop(aid, None)
            actions = self.provider.actions
            if accepted is None:
                actions.set(aid, "declined", "Closed without accepting")
            elif not accepted:
                actions.set(aid, "declined", "Declined in the app")
            elif actions.set(aid, "accepted"):
                try:
                    actions.set(aid, "done", getattr(self, f"_do_{action['kind']}")(**action["request"]) or "")
                except Exception as e:  # noqa: BLE001 - said to the Servitor, the app goes on
                    actions.set(aid, "failed", f"{type(e).__name__}: {e}")
        w = self.prompts[aid] = ActionPrompt(action["description"], answered)
        w.show()
        w.raise_()
        return {}

    def _do_open_auspex(self, attacker: str, attacker_index: int, defender: str, defender_index: int, phase: str,
                        flags: list, distance, stratagems: list) -> str:
        from command_center.lists.store import load_list
        from command_center.ui.tools.auspex.window import open_duel
        _, missing = open_duel(self.app, load_list(attacker), attacker_index, load_list(defender), defender_index,
                               phase, flags, distance, stratagems)
        return "Opened" + (f"; not offered in this matchup: {', '.join(missing)}" if missing else "")

    def _do_show_in_faction_review(self, view: str, kind: str, name: str) -> str:
        from command_center.ui.tools.faction_review.window import ARMY_RULES
        win = next((w for w in self.app.open_windows if kind_of(w) == "faction_review"), None) \
            or self.app.open_tool("faction_review", None)
        family = next(f["name"] for f in win.families if any(v["view"] == view for v in f["views"]))
        win.set_faction(family, view)
        win.raise_()
        if kind == "datasheet":
            return "Shown" if win.show_datasheet(name) else f"{name} isn't a datasheet of this faction"
        if kind == "detachment":
            return "Shown" if win.show_detachment(name) else f"{name} isn't a detachment of this faction"
        if kind == "rule":
            win.tabs.setCurrentIndex(0)
            win.rules_list.select(ARMY_RULES)
            win._show_rules()
            return "The army rules are shown"
        for d in win.faction.detachments:                       # a stratagem or an enhancement: its detachment
            names = [x.name for x in (d.stratagems if kind == "stratagem" else d.enhancements)]
            if name in names and win.show_detachment(d.name):
                return f"Shown in {d.name}"
        return f"No detachment of this faction has the {kind} {name}"

    def _do_add_optimizer_test(self, list: str, index: int, role: str, test: dict) -> str:
        from command_center.analysis.plan import PlanStore, TestPackage
        from command_center.lists.store import load_list
        army = load_list(list)
        win = next((w for w in self.app.open_windows if kind_of(w) == "optimizer"
                    and any(same(p.army.path, list) for pair in w.panels.values() for p in pair)), None)
        store = win.store if win else PlanStore(self.app.ctx.test_plans_path)
        plan = store.get(army, role, army.labels[index])
        if not plan.included:
            plan.set_included(True, role)
        added = plan.add_test(TestPackage(**test))
        if win:
            for pair in win.panels.values():
                for panel in pair:
                    if same(panel.army.path, list) and panel.role == role:
                        panel._refresh_row(index)
                        if panel.index == index:
                            panel._refresh_tests()
            win.plans_changed()
        else:
            store.save()
        return "Added" if added else "That unit already has that test"

    def _do_place_unit(self, a: str, b: str, board: str, key: str, x: float, y: float, angle) -> str:
        from command_center.lists.store import load_list
        from command_center.ui.registry import Selection
        alive = [w for w in self.windows() if _visible(w)]
        win = self._holomap(alive, a, b) or self.app.open_tool("holomap", Selection(load_list(a), load_list(b)))
        m = next((m for m in win.maps if (m.layout_data or {}).get("id") == board), None)
        if m is None:
            return f"Layout {board} isn't one of this pairing's"
        role, _, row = key.partition(":")
        if key not in win.placed:
            if row not in win.side.rows.get(role, {}):
                return "That unit can't be put on the board"
            win.side.toggle(role, row)
        m.move_token(key, x, y)
        if angle is not None:
            m.rotate(key, angle - m.tokens[key].angle)
        win.raise_()
        t = m.tokens[key]
        return f"Placed at ({t.x:.1f}, {t.y:.1f})"

    def _of_kind(self, alive: list, name: str) -> list:
        """The open windows of a kind, the one the user last looked at first."""
        found = [w for w in alive if kind(w) == name]
        found.sort(key=lambda w: w is not self.last_window)
        return found

    @staticmethod
    def _same_pair(w, a: str, b: str) -> bool:
        sel = getattr(w, "selection", None)
        return sel is not None and same(sel.attacker.path, a) and same(sel.defender.path, b)

    def _auspex(self, alive) -> dict | None:
        for w in self._of_kind(alive, "auspex"):
            d = w.last_duel
            if d:
                return {**d, "attacker_path": str(d["attacker_list"].path), "attacker_labels": d["attacker_list"].labels,
                        "defender_path": str(d["defender_list"].path), "defender_labels": d["defender_list"].labels}
        return None

    def _results_windows(self, alive, a: str, b: str) -> list:
        return [r for w in self._of_kind(alive, "optimizer") if self._same_pair(w, a, b)
                for r in reversed(w.result_windows) if _visible(r)]

    def _optimizer_plan(self, alive, a: str, b: str) -> dict | None:
        for r in self._results_windows(alive, a, b):
            if r.plan is not None:
                return {"report": r.plan.report, "settings": asdict(r.plan.settings), "card": r.card_text(),
                        "at": r.plan_at}
        return None

    def _optimizer_results(self, alive, a: str, b: str) -> dict | None:
        for r in self._results_windows(alive, a, b):
            return {"records": list(r.all_records), "at": r.made_at}
        return None

    def _holomap(self, alive, a: str, b: str):
        return next((w for w in self._of_kind(alive, "holomap") if self._same_pair(w, a, b)), None)

    def _holomap_game(self, alive, a: str, b: str) -> dict | None:
        w = self._holomap(alive, a, b)
        if w is None:
            return None
        boards = {}
        for m in w.maps:
            if m.layout_data:
                units = m.units_state()
                for key, t in m.tokens.items():
                    units[key].update(models_left=t.models, strength=t.strength)
                boards[m.layout_data["id"]] = units
        return {"game": {"shown": [t.isChecked() for t in w.shown], "units": sorted(w.placed), "boards": boards,
                         "splits": w._splits_json(), "score": w.game.get("score")}, "at": time.time()}

    def _holomap_relations(self, alive, a: str, b: str, board: str, key: str) -> dict | None:
        from command_center.deploy.objectives import distance_to_region, overlap
        from command_center.deploy.sight import cast, sees
        w = self._holomap(alive, a, b)
        m = next((m for m in (w.maps if w else []) if (m.layout_data or {}).get("id") == board), None)
        t = m.tokens.get(key) if m else None
        if t is None or t.reserve or t.destroyed:
            return None
        rays = cast(t.outline(72), SIGHT_RANGE, m.obstacles) if m.obstacles else None
        terrain = m.obstacles.footprints if m.obstacles else []
        rows = []
        for o in m.tokens.values():
            if o.key == key or o.reserve or o.destroyed:
                continue
            d = distance_to_region(t.outline(), [o.outline()])[0]
            rows.append({"key": o.key, "distance": round(d, 2), "visible": bool(sees(rays, o.outline())),
                         "cover": any(overlap(o.outline(), f) for f in terrain), "engaged": d <= ENGAGEMENT,
                         "in_range": {f'{r:g}"': d <= r for r in t.ranges}})
        return {"rows": rows}

    def open_lists(self) -> list[Path]:
        paths = []
        for w in self.windows():
            sel = getattr(w, "selection", None)
            if sel is not None:
                paths += [sel.attacker.path, sel.defender.path]
        launcher = self.app.launcher
        paths += [p for p in (launcher.att.selected_path, launcher.dfn.selected_path) if p]
        return paths


SIGHT_RANGE = 120.0         # inches: more than any board, so that what is seen doesn't depend on a weapon
ENGAGEMENT = 2.0            # inches: engagement range


def same(path, other: str) -> bool:
    try:
        return Path(path).resolve() == Path(other).resolve()
    except OSError:
        return False


def _visible(w) -> bool:
    try:
        return w.isVisible()
    except RuntimeError:                                # a window Qt has already deleted
        return False


def stop_headless() -> None:
    """A bridge running without windows gives way to the app's."""
    live = (discovery.read() or {}).get("live") or {}
    pid = live.get("pid")
    if live.get("mode") == "headless" and isinstance(pid, int) and pid != os.getpid():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


ASK_SHORTCUT = "Ctrl+Shift+S"
ASK_TIP = ("Ask the Servitor (" + ASK_SHORTCUT + " in any window): a Claude Code session on the rules, your lists, "
           "the meta and what this window shows, which it reads through Command Center")


def ask_servitor(window) -> str | None:
    """Open the Servitor's Claude Code session, told where the user is (command_center.bridge.launch). What went
    wrong, if anything, is said in a message box and returned."""
    from PySide6.QtWidgets import QMessageBox

    from command_center.bridge.launch import context_prompt, launch
    d = describe(window)
    problem = launch(context_prompt({"window": d["window"], "units": d["unit_paths"], "faction": d.get("faction"),
                                     "lists": [Path(p).stem for p in d["list_paths"] if p]}))
    if problem:
        QMessageBox.information(window, "Ask the Servitor", problem)
    return problem


def servitor_button(window):
    """The "Ask the Servitor" button of a window, and its shortcut (ASK_SHORTCUT) there: the button is returned,
    to be put where the window's top bar wants it."""
    from PySide6.QtGui import QKeySequence, QShortcut
    if not getattr(window, "_ask_shortcut", None):       # a tool window has it already (ToolWindow)
        window._ask_shortcut = QShortcut(QKeySequence(ASK_SHORTCUT), window, lambda: ask_servitor(window))
    return button("Ask the Servitor", lambda: ask_servitor(window), tip=ASK_TIP)

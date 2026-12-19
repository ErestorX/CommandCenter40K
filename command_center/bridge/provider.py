"""What the bridge's endpoints answer (the contract: WarhammerServitor's docs/command-center-bridge.md).

A list is named by its file's stem when it is in the lists folder, else by its absolute path; the lists
offered are the lists folder's and those the app's windows have open (`open_lists`), and any list file can be
named by its absolute path (UWUr's test corpus...). A unit is its index in
the list's units. Every read carries the envelope's fields: as_of (when that state last changed), source,
saved (read from saved work, not a live window).

What only a live window knows (the context, the Armies Auspex...) is asked of `live(what)`, which the app
answers on its windows' thread; headless there is none: 409 not_live."""
from __future__ import annotations

import math
import os
from collections.abc import Callable
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path

from command_center import config
from command_center.bridge.actions import KINDS, Actions
from command_center.bridge.discovery import API, app_version
from command_center.bridge.server import BridgeError
from command_center.lists.library import SUFFIX, is_demo
from command_center.lists.store import faction_name, load_list


def stamp(t: float | None = None) -> str:
    """A time as the contract writes it: ISO 8601 with its offset."""
    return datetime.fromtimestamp(t if t is not None else datetime.now().timestamp()).astimezone() \
        .isoformat(timespec="seconds")


class Provider:
    def __init__(self, ctx, mode: str = "app", live: Callable[[str], dict] | None = None,
                 open_lists: Callable[[], list[Path]] | None = None):
        self.ctx = ctx
        self.mode = mode                                    # "app" | "headless"
        self.live = live
        self.open_lists = open_lists or (lambda: [])
        self.started = stamp()
        self.actions = Actions()

    def routes(self) -> list:
        return [("GET", r"/v1/health", self.health),
                ("GET", r"/v1/context", self.context),
                ("GET", r"/v1/lists", self.lists),
                ("GET", r"/v1/lists/(?P<name>.+)", self.list_detail),
                ("GET", r"/v1/auspex", self.auspex),
                ("GET", r"/v1/optimizer/tests", self.optimizer_tests),
                ("GET", r"/v1/optimizer/plan", self.optimizer_plan),
                ("GET", r"/v1/optimizer/results", self.optimizer_results),
                ("GET", r"/v1/holomap/game", self.holomap_game),
                ("GET", r"/v1/holomap/relations", self.holomap_relations),
                ("GET", r"/v1/holomap/score", self.holomap_score),
                ("GET", r"/v1/cogitator/estimate", self.cogitator_estimate),
                ("GET", r"/v1/meta/factions", self.meta_factions),
                ("GET", r"/v1/meta/factions/(?P<view>[^?]+?)/(?P<what>standings|archetypes|trends|lists)",
                 self.meta_faction_part),
                ("GET", r"/v1/meta/factions/(?P<view>[^?]+)", self.meta_faction),
                ("POST", r"/v1/actions/(?P<kind>[a-z_]+)", self.post_action),
                ("GET", r"/v1/actions/(?P<id>act-\d+)", self.get_action)]

    # ---------------- the app
    def health(self, _m, _q, _b) -> dict:
        windows = self._live("windows")["windows"] if self.live else []
        return {"api": API, "app_version": app_version(), "pid": os.getpid(), "mode": self.mode,
                "windows_open": windows, "as_of": self.started, "source": "Command Center", "saved": False}

    def context(self, _m, _q, _b) -> dict:
        """What the user is looking at: the active window, its lists, the units selected in it."""
        out = self._live("context")
        lists = [self.name_of(Path(p)) if p else None for p in out.pop("list_paths", [])]
        units = [{**u, "list": self.name_of(Path(u.pop("path")))} for u in out.pop("unit_paths", [])]
        return {**out, "lists": lists, "units": units, "as_of": stamp(), "source": out.get("window", "Command Center"),
                "saved": False}

    def _live(self, what: str, **kw) -> dict:
        if self.live is None:
            raise BridgeError(409, "not_live", "Command Center runs without windows: only saved work can be read")
        return self.live(what, **kw)

    def _maybe_live(self, what: str, **kw) -> dict | None:
        """What a window shows, if the app runs and has it open; None otherwise."""
        return self.live(what, **kw) if self.live is not None else None

    def pair(self, query: dict) -> tuple[Path, Path]:
        """The lists `a` (the attacker's) and `b` of a query."""
        if not query.get("a") or not query.get("b"):
            raise BridgeError(400, "bad_request", "Give the pair of lists: a=<attacker's list>&b=<defender's>")
        return self.resolve(query["a"]), self.resolve(query["b"])

    def unit_ref(self, path: Path, index: int | None, labels: list[str] | None = None) -> dict:
        name = labels[index] if labels and index is not None and 0 <= index < len(labels) else None
        return {"list": self.name_of(path), "index": index, "name": name}

    # ---------------- Armies Auspex (live)
    def auspex(self, _m, _q, _b) -> dict:
        d = self._live("auspex")
        if not d:
            raise BridgeError(409, "no_state", "No duel on show in the Armies Auspex")
        r = d["result"]
        result = {"damage": r.damage, "kills": r.kills, "points_removed": r.points_removed,
                  "wounds_fraction": r.wounds_fraction, "p_wipe": (r.sim or {}).get("p_wipe"),
                  "kills_dist": (r.sim or {}).get("kills_dist"), "expected": r.expected,
                  "defender": {k: r.defender.get(k) for k in ("name", "points", "models", "wounds", "notes")},
                  "pools": [{k: p.get(k) for k in ("id", "weapon", "count", "attacks", "skill", "S", "T", "AP", "D",
                                                   "save", "hit_reroll", "wound_reroll", "lethal", "sustained",
                                                   "devastating", "applied", "expected")} for p in r.pools]}
        return {"attacker": {**self.unit_ref(Path(d["attacker_path"]), d["attacker_index"], d["attacker_labels"]),
                             "side": d["attacker"].to_dict()},
                "defender": {**self.unit_ref(Path(d["defender_path"]), d["defender_index"], d["defender_labels"]),
                             "side": d["defender"].to_dict()},
                "phase": d["conditions"].phase, "conditions": d["conditions"].to_dict(), "weapons": list(d["weapons"]),
                "trials": d["trials"], "result": result, "as_of": stamp(d["at"]), "source": "Armies Auspex",
                "saved": False}

    # ---------------- Engagement Optimizer
    def optimizer_tests(self, _m, q, _b) -> dict:
        from command_center.analysis.plan import PlanStore
        p = self.resolve(q.get("list", ""))
        store = PlanStore(self.ctx.test_plans_path)
        plans = {k: v for k, v in store._plans.items() if k.split("|")[0] == p.name}
        out = []
        for k, plan in plans.items():
            _, role, label = (k.split("|") + ["", ""])[:3]
            if is_dataclass(plan):
                out.append({"role": role, "unit": label, "plan": asdict(plan)})
        return {"list": self.name_of(p), "tests": out, "as_of": stamp(_mtime(store.path)), "source": "Engagement Optimizer",
                "saved": True}

    def optimizer_plan(self, _m, q, _b) -> dict:
        a, b = self.pair(q)
        live = self._maybe_live("optimizer_plan", a=str(a), b=str(b))
        if live:
            return {"a": self.name_of(a), "b": self.name_of(b), "swings": live["report"], "settings": live["settings"],
                    "turn_card": live.get("card", ""), "as_of": stamp(live["at"]), "source": "Engagement Optimizer",
                    "saved": False}
        saved = self.ctx.army_plans.get(a, b)
        if saved is None:
            raise BridgeError(409, "no_state", "No army plan for these two lists yet: Cogitate in the Engagement Optimizer")
        return {"a": self.name_of(a), "b": self.name_of(b), "saved_plan": saved.to_dict(),
                "note": "Saved plans keep each attacker's 1st and 2nd targets; the full two-swing report is live only.",
                "as_of": saved.updated or stamp(), "source": "Engagement Optimizer", "saved": True}

    def optimizer_results(self, _m, q, _b) -> dict:
        a, b = self.pair(q)
        live = self._live("optimizer_results", a=str(a), b=str(b))
        if not live:
            raise BridgeError(409, "no_state", "No Engagement Optimizer results open for these two lists")
        cells = []
        for r in live["records"]:
            if r.error or r.implicit:
                continue
            if q.get("phase") and r.phase.lower() != q["phase"].lower():
                continue
            if q.get("attacker") and q["attacker"] != r.attacker or q.get("defender") and q["defender"] != r.defender:
                continue
            cells.append({"direction": r.direction, "attacker": r.attacker, "defender": r.defender,
                          "phase": r.phase.lower(), "test": {"key": r.att_key, "label": r.att_test},
                          "defender_test": {"key": r.def_key, "label": r.def_test}, "damage": r.dmg_mean,
                          "kills": r.slain_mean, "wounds_fraction": r.frac_wounds, "p_wipe": r.p_wipe,
                          "points_removed": r.pts_removed, "points_per_100": r.pts_per_100})
        limit = int(q.get("limit") or 500)
        return {"a": self.name_of(a), "b": self.name_of(b), "cells": cells[:limit], "total": len(cells),
                "as_of": stamp(live["at"]), "source": "Engagement Optimizer", "saved": False}

    # ---------------- Field Holomap and Score Oracle
    def _game(self, a: Path, b: Path) -> tuple[dict, bool, float]:
        """The pair's game: the open Holomap's, else the saved one; whether it is saved, and when it changed."""
        live = self._maybe_live("holomap_game", a=str(a), b=str(b))
        if live:
            return live["game"], False, live["at"]
        game = self.ctx.games.load(a, b)
        if not game:
            raise BridgeError(409, "no_state", "No game on the Field Holomap for these two lists")
        return game, True, _mtime(self.ctx.games.path(a, b))

    def holomap_game(self, _m, q, _b) -> dict:
        a, b = self.pair(q)
        game, saved, at = self._game(a, b)
        armies = {"attacker": load_list(a), "defender": load_list(b)}
        fd = {role: army.force_disposition for role, army in armies.items()}
        layouts = self.ctx.missions.layouts_for(fd["attacker"], fd["defender"]) if all(fd.values()) else []
        boards = []
        for lay in layouts:
            units = []
            for key, s in ((game.get("boards") or {}).get(lay["id"]) or {}).items():
                role, _, row = key.partition(":")
                index = int(row[1:]) if row[1:].isdigit() else None
                path = a if role == "attacker" else b
                units.append({**self.unit_ref(path, index, armies[role].labels), "role": role,
                              **{k: s.get(k) for k in ("x", "y", "angle", "reserve", "formation", "lost", "destroyed",
                                                       "models_left", "strength")}})
            boards.append({"layout_id": lay["id"], "variant": lay.get("variant"), "attacker_edge": lay.get("attacker_edge"),
                           "defender_edge": lay.get("defender_edge"),
                           "objectives": [{"id": o.get("number"), "kind": o.get("type"), "owner": o.get("owner"),
                                           "x": o["position"][0], "y": o["position"][1]} for o in lay.get("objectives", [])],
                           "units": units})
        return {"a": self.name_of(a), "b": self.name_of(b),
                "pairing": {"a_disposition": fd["attacker"], "b_disposition": fd["defender"]},
                "shown": game.get("shown"), "boards": boards, "splits": game.get("splits") or {},
                "as_of": stamp(at), "source": "Field Holomap", "saved": saved}

    def holomap_relations(self, _m, q, _b) -> dict:
        a, b = self.pair(q)
        unit, board = q.get("unit", ""), q.get("board", "")
        if not unit or not board:
            raise BridgeError(400, "bad_request", "Give unit=<list>:<index> and board=<layout id>")
        name, _, index = unit.rpartition(":")
        if not index.isdigit() or self.resolve(name) not in (a, b):
            raise BridgeError(400, "bad_request", "unit is <list>:<index>, of one of the pair's lists")
        role = "attacker" if self.resolve(name) == a and (self.resolve(name) != b or q.get("role") != "defender") \
            else "defender"
        live = self._live("holomap_relations", a=str(a), b=str(b), board=board, key=f"{role}:u{index}")
        if live is None:
            raise BridgeError(409, "no_state", "That unit isn't on that board of the open Field Holomap")
        rows = []
        for r in live["rows"]:
            other_role, _, row = r.pop("key").partition(":")
            rows.append({"to": {**self.unit_ref(a if other_role == "attacker" else b, int(row[1:])), "role": other_role},
                         **r})
        return {"a": self.name_of(a), "b": self.name_of(b), "board": board, "unit": unit, "relations": rows,
                "as_of": stamp(), "source": "Field Holomap", "saved": False}

    def holomap_score(self, _m, q, _b) -> dict:
        a, b = self.pair(q)
        game, saved, at = self._game(a, b)
        if not game.get("score"):
            raise BridgeError(409, "no_state", "No score sheet for these two lists yet")
        return {"a": self.name_of(a), "b": self.name_of(b), "score": game["score"], "as_of": stamp(at),
                "source": "Score Oracle", "saved": saved}

    # ---------------- Disposition Cogitator
    def cogitator_estimate(self, _m, q, _b) -> dict:
        first, second = q.get("a", ""), q.get("b", "")
        if not first or not second:
            raise BridgeError(400, "bad_request", "Give the pairing of Force Dispositions: a=<Player 1's>&b=<Player 2's>")
        store = self.ctx.estimates
        found = {}
        for goes_first in (0, 1):
            key, swapped = store._slot(first, second, goes_first)
            data = store._data.get(key)
            if data:
                players = data[::-1] if swapped else data
                found["player_1_first" if goes_first == 0 else "player_2_first"] = players
        if not found:
            raise BridgeError(409, "no_state", f"No Estimate saved for {first} vs {second}")
        return {"pairing": {"player_1": first, "player_2": second}, "estimates": found,
                "as_of": stamp(_mtime(store.path)), "source": "Disposition Cogitator", "saved": True}

    # ---------------- actions: the user accepts them in the app
    def post_action(self, m, _q, body) -> tuple[int, dict]:
        kind = m.group("kind")
        if kind not in KINDS:
            raise BridgeError(404, "not_found", f"No action {kind!r}", names=list(KINDS))
        if self.live is None:
            raise BridgeError(409, "not_live", "Actions need Command Center open: it asks the user first")
        request, description = getattr(self, f"_check_{kind}")(body or {})
        a = self.actions.new(kind, request, description)
        self._live("prompt", action=a)
        return 202, {"id": a["id"], "status": "pending", "description": description, "as_of": stamp(),
                     "source": "Command Center", "saved": False}

    def get_action(self, m, _q, _b) -> dict:
        a = self.actions.get(m.group("id"))
        if a is None:
            raise BridgeError(404, "not_found", f"No action {m.group('id')}", names=self.actions.ids())
        return {"id": a["id"], "kind": a["kind"], "status": a["status"], "message": a["message"],
                "description": a["description"], "as_of": stamp(), "source": "Command Center", "saved": False}

    def _unit(self, ref, what: str) -> tuple[Path, int, str]:
        """{list, index} -> (the list's path, the index, the unit's label), checked."""
        if not isinstance(ref, dict) or not isinstance(ref.get("index"), int):
            raise BridgeError(400, "bad_request", f"{what} is {{list, index}}")
        path = self.resolve(str(ref.get("list", "")))
        labels = load_list(path).labels
        if not 0 <= ref["index"] < len(labels):
            raise BridgeError(404, "not_found", f"{what}: no unit {ref['index']} in {self.name_of(path)}",
                              names=[f"{i}: {lab}" for i, lab in enumerate(labels)])
        return path, ref["index"], labels[ref["index"]]

    def _check_open_auspex(self, body: dict) -> tuple[dict, str]:
        a, ai, an = self._unit(body.get("attacker"), "attacker")
        d, di, dn = self._unit(body.get("defender"), "defender")
        cond = body.get("conditions") or {}
        phase = body.get("phase") or cond.get("phase") or "shooting"
        if phase not in ("shooting", "fight"):
            raise BridgeError(400, "bad_request", "phase is shooting or fight")
        flags = [str(f) for f in cond.get("flags") or []]
        distance = cond.get("distance")
        what = [phase] + ([f'at {distance:g}"'] if isinstance(distance, (int, float)) else []) + flags
        return ({"attacker": str(a), "attacker_index": ai, "defender": str(d), "defender_index": di, "phase": phase,
                 "flags": flags, "distance": distance if isinstance(distance, (int, float)) else None,
                 "stratagems": [str(x) for x in body.get("stratagems") or []]},
                f"open the Armies Auspex: {an} ({self.name_of(a)}) → {dn} ({self.name_of(d)}), {', '.join(what)}")

    def _check_show_in_faction_review(self, body: dict) -> tuple[dict, str]:
        view = self._view(str(body.get("view", "")))
        item = body.get("item") or {}
        kind, name = item.get("kind"), item.get("name")
        if kind not in ("datasheet", "detachment", "stratagem", "enhancement", "rule") or not name:
            raise BridgeError(400, "bad_request", "item is {kind: datasheet|detachment|stratagem|enhancement|rule, name}")
        return {"view": view, "kind": kind, "name": str(name)}, \
            f"show {name} ({kind}) in the Faction Review: {self._view_name(view)}"

    def _check_add_optimizer_test(self, body: dict) -> tuple[dict, str]:
        path, index, label = self._unit({"list": body.get("list"), "index": body.get("index")}, "unit")
        role = body.get("role", "attacker")
        if role not in ("attacker", "defender"):
            raise BridgeError(400, "bad_request", "role is attacker or defender")
        t = body.get("test") or {}
        test = {"flags": [str(x) for x in t.get("flags") or []], "rules": [str(x) for x in t.get("activated") or []],
                "stratagems": [str(x) for x in t.get("stratagems") or []], "choices": dict(t.get("selections") or {}),
                "distance": t.get("distance") if isinstance(t.get("distance"), (int, float)) else None,
                "phases": [p for p in (t.get("phases") or ["shooting", "fight"]) if p in ("shooting", "fight")]
                if role == "attacker" else []}
        parts = test["flags"] + test["rules"] + test["stratagems"] + [f"{k}: {v}" for k, v in test["choices"].items()]
        return {"list": str(path), "index": index, "role": role, "test": test}, \
            f"add an Engagement Optimizer test to {label} ({self.name_of(path)}, {role}): " \
            f"{', '.join(parts) or 'nothing selected'}"

    def _check_place_unit(self, body: dict) -> tuple[dict, str]:
        a, b = self.pair({"a": body.get("a"), "b": body.get("b")})
        unit, board = str(body.get("unit", "")), str(body.get("board", ""))
        pos = body.get("position") or body                      # {position: {x, y, angle?}} or x, y, angle? alone
        name, _, index = unit.rpartition(":")
        if not index.isdigit() or not board or not all(isinstance(pos.get(k), (int, float)) for k in ("x", "y")):
            raise BridgeError(400, "bad_request", "unit is <list>:<index>, board a layout id, position {x, y, angle?}")
        path = self.resolve(name)
        role = body.get("role") or ("attacker" if path == a else "defender")
        if path not in (a, b) or role not in ("attacker", "defender"):
            raise BridgeError(400, "bad_request", "the unit is of one of the pair's lists")
        label = self._unit({"list": name, "index": int(index)}, "unit")[2]
        angle = pos.get("angle") if isinstance(pos.get("angle"), (int, float)) else None
        return ({"a": str(a), "b": str(b), "board": board, "key": f"{role}:u{index}", "x": float(pos["x"]),
                 "y": float(pos["y"]), "angle": angle},
                f"place {label} on layout {board} of the Field Holomap at ({pos['x']:g}, {pos['y']:g})"
                + (f", turned {angle:g}°" if angle is not None else ""))

    # ---------------- the meta database
    def _meta(self):
        db = self.ctx.meta
        if not db.exists:
            raise BridgeError(409, "no_state", "No meta database yet: the Faction Review's Update creates it")
        return db

    def _view(self, view: str) -> str:
        views = [v["view"] for f in self.ctx.engine.factions() for v in f["views"]]
        if view not in views:
            raise BridgeError(404, "not_found", f"No faction view {view!r}", names=views)
        return view

    def meta_factions(self, _m, q, _b) -> dict:
        db = self._meta()
        rows = [{"view": f.view, "name": self._view_name(f.view), "n": f.results, "lists": f.lists, "share": f.share,
                 **_sample(f.sample)} for f in db.factions(q.get("since"))]
        return {"since": q.get("since"), "factions": rows, **self._meta_envelope(db)}

    def meta_faction(self, m, q, _b) -> dict:
        db, view = self._meta(), self._view(m.group("view"))
        return {"view": view, "name": self._view_name(view), "since": q.get("since"),
                "sample": _sample(db.sample(view, q.get("since"))), **self._meta_envelope(db)}

    def meta_faction_part(self, m, q, _b) -> dict:
        from command_center.meta import archetypes
        from command_center.meta.db import KINDS
        from command_center.meta.lists import catalogue
        db, view, what, since = self._meta(), self._view(m.group("view")), m.group("what"), q.get("since")
        out = {"view": view, "since": since}
        if what == "standings":
            kind = q.get("kind", "detachments")
            if kind not in KINDS:
                raise BridgeError(400, "bad_request", f"kind is one of {', '.join(KINDS)}", names=list(KINDS))
            dp = catalogue(self.ctx.engine, view).dp if kind == "combinations" else None
            out.update(kind=kind, rows=[_standing(s) for s in db.standings(view, kind, since, dp=dp)])
        elif what == "archetypes":
            out["archetypes"] = [{"detachment": x.detachment, "disposition": x.disposition, "n": len(x.lists),
                                  "points": x.points, "core": x.core, "flex": x.flex, "inclusion": x.inclusion,
                                  **_standing(x.standing)} for x in archetypes.archetypes(db.lists(view, since))]
        elif what == "trends":
            out["months"] = [{"month": mo.month, "lists": mo.lists, "detachments": mo.detachments, **_sample(mo.sample)}
                             for mo in db.months(view)]
        else:
            rows = db.lists(view, since)
            for field, test in (("detachment", lambda e, v: v in e.detachments),
                                ("disposition", lambda e, v: e.disposition == v), ("record", lambda e, v: e.record == v)):
                if q.get(field):
                    rows = [e for e in rows if test(e, q[field])]
            limit = int(q.get("limit") or 50)
            out["lists"] = [{"id": e.id, "event": e.event, "date": e.date, "player": e.player, "title": e.title,
                             "record": e.record, "detachments": e.detachments, "disposition": e.disposition,
                             "points": e.points, "units": e.units, "source": e.source, "url": e.url}
                            for e in rows[:limit]]
            out["total"] = len(rows)
        return {**out, **self._meta_envelope(db)}

    def _view_name(self, view: str) -> str:
        try:
            return self.ctx.engine.faction(view).name
        except ValueError:
            return view

    @staticmethod
    def _meta_envelope(db) -> dict:
        return {"as_of": stamp(), "source": "Meta database", "saved": True, "status": db.status()}

    # ---------------- lists
    def known_lists(self) -> list[Path]:
        found = sorted(config.LISTS_DIR.glob(f"*{SUFFIX}")) if config.LISTS_DIR.is_dir() else []
        seen = {p.resolve() for p in found}
        for p in self.open_lists():
            p = Path(p)
            if p.is_file() and p.resolve() not in seen:
                found.append(p)
                seen.add(p.resolve())
        return found

    @staticmethod
    def name_of(path: Path) -> str:
        try:
            if path.resolve().parent == config.LISTS_DIR.resolve():
                return path.stem
        except OSError:
            pass
        return str(path.resolve())

    def resolve(self, name: str) -> Path:
        known = self.known_lists()
        for p in known:
            if self.name_of(p) == name:
                return p
        p = Path(name)
        if p.is_absolute() and p.suffix.lower() == SUFFIX and p.is_file():  # a list file anywhere (the test corpus)
            try:
                load_list(p)
                return p
            except ValueError:
                pass
        raise BridgeError(404, "not_found", f"No list named {name!r}", names=[self.name_of(p) for p in known])

    def lists(self, _m, _q, _b) -> dict:
        rows, latest = [], 0.0
        for p in self.known_lists():
            try:
                army = load_list(p)
            except ValueError:                              # not a list the app reads: not offered
                continue
            mtime = p.stat().st_mtime
            latest = max(latest, mtime)
            spec = army.spec
            rows.append({"name": self.name_of(p), "path": str(p.resolve()), "title": army.title,
                         "faction": faction_name(self.ctx.engine, army), "view": spec.view,
                         "detachments": list(spec.detachments), "points": spec.points, "units": len(spec.units),
                         "modified": stamp(mtime), "demo": is_demo(p, config.LISTS_DIR)})
        return {"lists": rows, "as_of": stamp(latest or None), "source": "Lists", "saved": True}

    def list_detail(self, m, _q, _b) -> dict:
        p = self.resolve(m.group("name"))
        army = load_list(p)
        engine = self.ctx.engine
        with engine.lock:
            report = engine.validate(army.spec)
        return {"name": self.name_of(p), "path": str(p.resolve()), "army": army.spec.to_dict(),
                "labels": army.labels, "source_link": army.source,
                "report": {"points": report.points, "ok": report.ok, "warnings": list(report.warnings),
                           "units": [{"name": u.name, "points": u.points, "notes": list(u.notes)} for u in report.units]},
                "as_of": stamp(p.stat().st_mtime), "source": "Lists", "saved": True}


def _mtime(path) -> float | None:
    try:
        return Path(path).stat().st_mtime
    except (OSError, TypeError):
        return None


def _margin(win_rate: float, games: float) -> float:
    """Half the 95% confidence interval of a win rate over so many games."""
    return 1.96 * math.sqrt(max(win_rate * (1 - win_rate), 0.0) / games) if games else 1.0


def _sample(s) -> dict:
    return {"n": s.lists, "games": s.games, "win_rate": s.win_rate, "margin": s.margin, "relevant": s.relevant}


def _standing(s) -> dict:
    return {"name": s.name, "n": s.lists, "games": s.games, "popularity": s.popularity, "win_rate": s.win_rate,
            "margin": _margin(s.win_rate, s.games), "smoothed": s.smoothed, "success": s.success, "copies": s.copies,
            "few": s.few}

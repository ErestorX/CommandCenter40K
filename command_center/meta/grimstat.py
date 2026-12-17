"""Grimstat's corpus of tournament results (https://github.com/N041M/grimstat-corpus), a month at a time.

The corpus republishes, every Monday, the 40k events Listhammer (listhammer.info) collects from Best
Coast Pairings and Tabletop Herald: for each month, every player's result (results-YYYY-MM.json: faction,
detachments when known, Force Disposition, W-L-D) and the lists of those who went undefeated or lost
once (lists-YYYY-MM.json, with their text). Both are read from GitHub, never from Listhammer.

update() stores each month in the meta database (a player's list joined to their result), reading the
months it lacks, those whose count of lists changed, and the last RECENT months (still growing)."""
from __future__ import annotations

import json
from collections.abc import Callable

from command_center.meta import sources

NAME = "grimstat"
LABEL = "Grimstat"
HOME = "https://github.com/N041M/grimstat-corpus"
RAW = "https://raw.githubusercontent.com/N041M/grimstat-corpus/main/"
PART = "listhammer/"
ATTRIBUTION = ("Results and lists of Best Coast Pairings and Tabletop Herald events, collected by Listhammer "
               "(listhammer.info), published by Grimstat's corpus")
WHAT = "Every player's result; the lists of those who went undefeated or lost once. A few seconds."
UNIT = "month"
RECENT = 2                                  # the last months, downloaded again at every update


def _json(url: str) -> dict:
    raw = sources.get(url)
    if raw is None:
        return {}
    data = json.loads(raw.decode("utf-8"))
    return data if isinstance(data, dict) else {}


def _record(x: dict) -> tuple[int, int, int]:
    r = x.get("record") or x
    return int(r.get("wins") or 0), int(r.get("losses") or 0), int(r.get("draws") or 0)


def merge(results: dict, lists: dict) -> list[dict]:
    """A month's events (sources' format): each event's standings, a player's list in place of their result
    (same faction, record and Force Disposition, the detachments the same when the result says)."""
    events: dict[str, dict] = {}
    for e in results.get("events") or []:
        events[e.get("url") or e.get("slug")] = {
            "name": e.get("name") or "", "date": e.get("date") or "", "url": e.get("url") or "",
            "rounds": e.get("rounds") or 0, "players": e.get("players") or 0,
            "standings": [{"faction": s.get("faction") or "", "detachments": list(s.get("detachments") or []),
                           "disposition": s.get("disposition") or "", "wins": s.get("wins") or 0,
                           "losses": s.get("losses") or 0, "draws": s.get("draws") or 0}
                          for s in e.get("standings") or []]}
    for x in lists.get("lists") or []:
        src = x.get("source") or {}
        url = src.get("url") or ""
        event = events.setdefault(url, {"name": src.get("title") or "", "date": src.get("published") or "",
                                        "url": url, "rounds": 0, "players": 0, "standings": []})
        w, lo, d = _record(x)
        entry = {"faction": x.get("faction") or "", "detachments": list(x.get("detachments") or []),
                 "disposition": x.get("forceDisposition") or "", "wins": w, "losses": lo, "draws": d,
                 "title": x.get("listName") or "", "text": x.get("listText") or ""}
        for i, s in enumerate(event["standings"]):
            if (not s.get("text") and s["faction"] == entry["faction"] and _record(s) == (w, lo, d)
                    and s["disposition"] == entry["disposition"]
                    and (not s["detachments"] or sorted(s["detachments"]) == sorted(entry["detachments"]))):
                event["standings"][i] = entry
                break
        else:
            event["standings"].append(entry)
    return sorted(events.values(), key=lambda e: e["date"])


def update(db, conn, cats: dict, progress: Callable[[str], None] = lambda _m: None) -> int:
    """Store in the meta database (db.MetaDB, on `conn`) the months it lacks, those whose count of lists changed
    and the last RECENT ones, each in one go; for the faction views of `cats` (view -> Catalogue). The number of
    months read."""
    index = _json(RAW + PART + "index.json")
    files = sorted((f for f in index.get("files") or [] if f.get("month")), key=lambda f: f["month"])
    if not files:
        raise RuntimeError("Grimstat's corpus lists no month.")
    recent = {f["month"] for f in files[-RECENT:]}
    months = dict(db.state(conn, NAME).get("months") or {})
    done = 0
    for f in files:
        month = f["month"]
        if month in months and month not in recent and months[month] == f.get("lists"):
            continue
        progress(f"{LABEL}: {month}…")
        events = merge(_json(RAW + PART + f"results-{month}.json"), _json(RAW + PART + f["name"]))
        with conn.transaction():
            for e in events:
                db.put_event(conn, NAME, e["url"] or e["name"], e, True, cats)
            months[month] = f.get("lists")
            db.set_state(conn, NAME, {"months": months})
        done += 1
    return done

"""MiniHeadQuarters (https://miniheadquarters.com), a tournament platform: the results and army lists of its
ended Warhammer 40,000 solo events.

For each event (since SINCE, the 11th edition's), its results page gives every player's handle, faction
and result in each round (W / L / D), its army-lists page the lists, headed "handle - faction": a list
is joined to its player's result by handle (case aside). Events of fewer points (Incursion, 1000
points) are left out.

update() reads the site politely: under the app's name, one page a second (DELAY), only when the user
asks, and each event once (in the meta database); an event without results yet is read again while it
is recent (RECHECK days). Its robots.txt disallows nothing,
and its terms say nothing of automated reading."""
from __future__ import annotations

import html
import re
import time
from collections.abc import Callable
from datetime import date, timedelta

from command_center.meta import sources

NAME = "miniheadquarters"
LABEL = "MiniHeadQuarters"
HOME = "https://miniheadquarters.com"
ATTRIBUTION = "Results and army lists of the Warhammer 40,000 solo events run on MiniHeadQuarters"
WHAT = ("Every player's result and, at most events, every list (mostly French events). Read a page a second: "
        "the first update takes several minutes.")
SITE = "https://miniheadquarters.com/tournaments/individual/"
INDEX = SITE + "?game_system=1&status=STATUS_ENDED&page={}&page_size=48"
UNIT = "event"
SINCE = "2026-06-01"                        # the 11th edition's events
DELAY = 1.0                                 # seconds between two pages
RECHECK = 45                                # days an event without results is read again
SMALL = re.compile(r"\b1\s?000\b|incursion|combat patrol", re.I)

EVENT = re.compile(r'href="(?:https://miniheadquarters\.com)?/tournaments/individual/details/([^"/?#]+)"')
DATED = re.compile(r"(\d{4}-\d\d-\d\d)$")
TITLE = re.compile(r"<title>\s*(.*?)\s*(?:\|[^<]*)?</title>", re.S)
ROUND = re.compile(r'/results/[^"/]+/round/(\d+)"')
H2 = re.compile(r"<h2[^>]*>\s*(.*?)\s*</h2>", re.S)
FACTION = re.compile(r'<p class="mt-1 text-sm[^"]*">\s*(.*?)\s*</p>', re.S)
RESULT = re.compile(r'<span class="font-semibold text-[a-z]+-\d+">\s*([WLD])\s*</span>')
HEAD = re.compile(r'<span class="text-base font-semibold[^"]*">\s*(.*?)\s*</span>', re.S)
BODY = re.compile(r'<div class="whitespace-pre-line[^"]*">\s*(.*?)\s*</div>', re.S)

_last = 0.0


def _page(url: str) -> str:
    """A page of the site, DELAY after the last one; "" when it isn't there."""
    global _last
    time.sleep(max(0.0, _last + DELAY - time.monotonic()))
    try:
        raw = sources.get(url)
    finally:
        _last = time.monotonic()
    return raw.decode("utf-8", "replace") if raw else ""


def _text(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def dated(slug: str) -> str:
    """An event's date, from its slug ("...-2026-12-12"); "" when it has none."""
    m = DATED.search(slug)
    return m.group(1) if m else ""


def events_listed(page: str) -> list[str]:
    """The events (slugs) a page of the index lists, in its order."""
    return list(dict.fromkeys(EVENT.findall(page)))


def standings(page: str) -> list[dict]:
    """A results page's players: handle, faction, and their record from their rounds' W / L / D."""
    out = []
    for article in page.split("<article")[1:]:
        name = H2.search(article)
        if not name:
            continue
        faction = FACTION.search(article)
        rounds = RESULT.findall(article)
        out.append({"player": _text(name.group(1)), "faction": _text(faction.group(1)) if faction else "",
                    "detachments": [], "disposition": "", "wins": rounds.count("W"),
                    "losses": rounds.count("L"), "draws": rounds.count("D")})
    return out


def army_lists(page: str) -> dict[str, tuple[str, str]]:
    """An army-lists page's lists: lowercased handle -> (faction, text)."""
    out = {}
    for article in page.split("<article")[1:]:
        head, body = HEAD.search(article), BODY.search(article)
        if not head or not body:
            continue
        player, _, faction = _text(head.group(1)).partition(" - ")
        text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", body.group(1))))
        out[player.strip().lower()] = (faction.strip(), text.strip())
    return out


def read_event(slug: str) -> dict:
    """An event (sources' format), each player's list in their standing."""
    results = _page(SITE + "results/" + slug)
    players = standings(results)
    title = TITLE.search(results)
    event = {"name": _text(title.group(1)) if title else slug, "date": dated(slug), "url": SITE + "details/" + slug,
             "rounds": max(map(int, ROUND.findall(results)), default=0), "players": len(players),
             "standings": players}
    if players:
        lists = army_lists(_page(SITE + "army-lists/" + slug))
        for s in players:
            faction, text = lists.get(s["player"].lower(), ("", ""))
            if text:
                s["text"] = text
                s["faction"] = s["faction"] or faction
    return event


def update(db, conn, cats: dict, progress: Callable[[str], None] = lambda _m: None, since: str | None = None) -> int:
    """Store in the meta database (db.MetaDB, on `conn`) the ended 40k events since `since` not read yet (index
    pages until one lists none so recent), and those read without results while recent; for the faction
    views of `cats`. The number of events read."""
    since = since or SINCE
    slugs, page = [], 1
    while True:
        progress(f"{LABEL}: looking for events (page {page})…")
        found = events_listed(_page(INDEX.format(page)))
        recent = [s for s in found if dated(s) >= since]
        slugs += [s for s in recent if s not in slugs]
        if not recent:
            break
        page += 1
    again = (date.today() - timedelta(days=RECHECK)).isoformat()
    todo = [s for s in slugs if db.event_read(conn, NAME, s) is None
            or (db.event_read(conn, NAME, s) is False and dated(s) >= again)]
    for n, slug in enumerate(todo, 1):
        progress(f"{LABEL}: event {n} of {len(todo)}…")
        event = {"name": slug, "date": dated(slug), "standings": []} if SMALL.search(slug) else read_event(slug)
        if SMALL.search(event["name"]) or SMALL.search(slug):
            event["standings"] = []                 # not a 2000-point game: kept, so as not to read it again
            complete = True
        else:
            complete = bool(event["standings"])
        with conn.transaction():
            db.put_event(conn, NAME, slug, event, complete, cats)
    db.set_state(conn, NAME, {"since": since})          # when it was last updated
    return len(todo)

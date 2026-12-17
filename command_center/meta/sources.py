"""Tournament results imported from sites, beside the lists the user pastes: what they have in common.

Each source (grimstat, mhq) reads its site into events in one format, which the meta database
(command_center.meta.db) stores:

    {"name", "date", "url", "rounds", "players",
     "standings": [{"faction", "detachments", "disposition", "wins", "losses", "draws",
                    "player", "title", "text"}, ...]}

A standing is a player's result; it has its list ("text") when the source publishes it. Which faction
views a standing is of (views_of) and what it is for each (entry: UWUr's names of its detachments, its
Force Disposition, its units read from its list) are worked out when it is stored. Factions are matched by
name ("Genestealer Cult", "Tyranids - Genestealers Cult" are the Genestealer Cults; "Space Marines
(Astartes)", "Imperium - Adeptus Astartes - Ultramarines" are Space Marines). A Space Marine chapter UWUr
has a view for, but tournament sites count as Space Marines (Ultramarines...), gets the lists naming it."""
from __future__ import annotations

import hashlib
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from functools import lru_cache

from command_center.meta.lists import Catalogue
from command_center.meta.reader import norm, read_list

USER_AGENT = "CommandCenter40K (meta analysis; https://github.com/ErestorX/CommandCenter40K)"
TIMEOUT, RETRIES = 60, 3
SPACE_MARINES = "space marines"
ASTARTES = {"space marines", "adeptus astartes", "astartes"}
# Chapters tournament sites count as Space Marines, though UWUr has a view for each.
CODEX_CHAPTERS = {"ultramarines", "imperial fists", "iron hands", "raven guard", "salamanders", "white scars"}


def get(url: str, retries: int = RETRIES) -> bytes | None:
    """The bytes at url (None: not found), under the app's name; tried `retries` times."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    err = ""
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            err = str(getattr(e, "reason", e))
        if attempt < retries:
            time.sleep(2 * attempt)
    raise RuntimeError(f"Couldn't read {url}: {err}")


def _singular(s: str) -> str:
    """Each word without its plural: "genestealers cult" and "genestealer cults" -> "genestealer cult"."""
    return " ".join(w[:-1] if w.endswith("s") and len(w) > 3 else w for w in s.split())


@lru_cache(maxsize=None)
def _parts(faction: str) -> tuple[str, ...]:
    """A site's faction as its parts, the most specific last: "Imperium - Adeptus Astartes - Black Templars"
    -> ("imperium", "adeptus astartes", "black templars"); "Space Marines (Astartes)" -> ("space marines",)."""
    return tuple(norm(p) for p in re.sub(r"\([^)]*\)", "", faction).split(" - ") if norm(p))


def is_space_marines(faction: str) -> bool:
    """A Space Marine list as tournament sites count them: the codex, or a chapter without a codex of its own."""
    parts = _parts(faction)
    return bool(parts) and (parts[-1] in ASTARTES or parts[-1] in CODEX_CHAPTERS)


@lru_cache(maxsize=None)
def _by_name(faction: str, name: str) -> bool:
    want, parts = norm(name), _parts(faction)
    if not parts:
        return False
    if want == SPACE_MARINES:
        return is_space_marines(faction)
    return _singular(parts[-1]) == _singular(want)


def matches(faction: str, text: str, name: str) -> bool:
    """Whether a standing of `faction` (and list `text`) is of the faction view named `name`."""
    if _by_name(faction, name):
        return True
    want = norm(name)
    return (bool(text) and want in CODEX_CHAPTERS and is_space_marines(faction)    # Ultramarines: naming it
            and any(norm(line) == want for line in text.splitlines()[:12]))


def _named(value: str, names: list[str]) -> str:
    """The name of `names` value is, by norm(); value itself when none."""
    key = norm(value)
    return next((n for n in names if norm(n) == key), value)


@dataclass
class Entry:
    """A standing as one faction view sees it: UWUr's names."""
    detachments: list[str]
    disposition: str
    points: int = 0
    units: dict[str, int] = field(default_factory=dict)


def entry(s: dict, cat: Catalogue) -> Entry:
    """A standing for the view (cat), its list read for units and points (and for its detachments and Force
    Disposition when the source doesn't give them: only names UWUr knows, a list in another language naming
    none)."""
    text = s.get("text") or ""
    dets = [_named(d, cat.detachments) for d in s.get("detachments") or []]
    disp = _named(s.get("disposition") or "", cat.dispositions)
    if not text:
        return Entry(dets, disp)
    r = read_list(text, cat)
    return Entry(dets or [d for d in r.detachments if d in cat.detachments],
                 disp or (r.disposition if r.disposition in cat.dispositions else ""), r.points, r.units)


def views_of(s: dict, cats: dict[str, Catalogue]) -> list[str]:
    """The faction views (of `cats`: view -> its names) a standing is of."""
    faction, text = s.get("faction") or "", s.get("text") or ""
    return [view for view, cat in cats.items() if matches(faction, text, cat.name)]


def text_key(text: str) -> str:
    """A list's text, to find it again from another source."""
    return hashlib.sha1(norm(text).encode("utf-8")).hexdigest()

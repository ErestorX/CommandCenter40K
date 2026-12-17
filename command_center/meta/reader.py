"""A tournament list pasted as text, read against a faction's names (lists.Catalogue).

What is read: each unit line ("Intercessor Squad (80 Points)", "Captain [80pts]: Bolt pistol", "2x
Boyz (170 pts)") whose name is a datasheet's, the detachments (a "Detachment...: A, B" line, or lines
naming one), the Force Disposition (a "Force Disposition: ..." line, or a line naming one) and the
list's points (the first line of ARMY_POINTS or more that names no datasheet). Headings ("##
Battleline [355 pts]") and indented or bulleted lines (wargear, models, enhancements) are skipped. A
unit line naming no datasheet is reported as unknown, for the user to see what was left out."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from command_center.meta.lists import Catalogue

PREFIX = r"^(?:[A-Za-z]{1,6}\d+\s*:\s*)?(?:(?P<copies>\d+)\s*x\s+)?"       # "Char1: 1x ", "2x "
UNIT = re.compile(PREFIX + r"(?P<name>[^\[\(]+?)\s*[\(\[]\s*(?P<pts>\d[\d,]*)\s*(?:pts?|points)\b[^\)\]]*[\)\]]",
                  re.I)
DASH = re.compile(PREFIX + r"(?P<name>.+?)\s*[-–:]\s*(?P<pts>\d[\d,]*)\s*(?:pts?|points)\b", re.I)
BULLET = "•◦‣▪-*+>·└├│"
# "Detachment: X", "Detachments: X, Y", "Detachment [3 Detachment Points]: X [2 ...], Y [1 ...]", "Force Disposition: Z"
LABELLED = re.compile(r"^\W*(?P<key>detachments?|force disposition|disposition)\b[^:]*:\s*(?P<value>.+)$", re.I)
BRACKETS = re.compile(r"\s*[\[\(][^\]\)]*[\]\)]")
MODELS = re.compile(r"\s*[×x]\s*\d+$")         # "Jakhals ×10": its models, not copies
# NewRecruit's compact exports ("+ FACTION KEYWORD: ...", "Char1: 1x Captain"): their "Nx" counts models
MODELS_FIRST = re.compile(r"^(?:\W*FACTION KEYWORD\s*:|Char\d+\s*:)", re.M | re.I)
TOTAL = re.compile(r"^\W*total army points\s*:\s*(\d[\d,]*)", re.I)    # "+ TOTAL ARMY POINTS: 2000pts"
ARMY_POINTS = 500                           # a line of at least this many points that is no unit: the list's total
CLOSE = 0.86                                # how close a name must be to a datasheet's to be taken for it


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", s.lower().replace("’", "'").replace("'", ""))).strip()


@dataclass
class ReadList:
    detachments: list[str] = field(default_factory=list)
    disposition: str = ""
    units: dict[str, int] = field(default_factory=dict)
    points: int = 0
    unknown: list[str] = field(default_factory=list)       # unit lines naming no datasheet


def _named(line: str, names: list[str]) -> str:
    """The name of `names` the line is (or contains as whole words), the longest such; "" when none."""
    n = f" {norm(line)} "
    hits = [x for x in names if f" {norm(x)} " in n]
    return max(hits, key=len) if hits else ""


def _all_named(line: str, names: list[str]) -> list[str]:
    """Every name of `names` the line names as whole words, in its order, none inside a longer one:
    "Da Big Hunt, Green Tide, and Madcap Meks (3 Detachment Points)" -> the three."""
    n = f" {norm(line)} "
    hits = [x for x in names if f" {norm(x)} " in n]
    hits = [x for x in hits if not any(x != y and f" {norm(x)} " in f" {norm(y)} " for y in hits)]
    return sorted(hits, key=lambda x: n.index(f" {norm(x)} "))


def _datasheet(name: str, by_norm: dict[str, str]) -> str:
    key = norm(name)
    if key in by_norm:
        return by_norm[key]
    if key.endswith("s") and key[:-1] in by_norm:           # "Intercessor Squads"
        return by_norm[key[:-1]]
    close = difflib.get_close_matches(key, list(by_norm), n=1, cutoff=CLOSE)
    return by_norm[close[0]] if close else ""


def read_list(text: str, cat: Catalogue) -> ReadList:
    out = ReadList()
    by_norm = {norm(n): n for n in cat.datasheets}
    models = bool(MODELS_FIRST.search(text))            # "10x Hearthkyn Warriors (100 pts)": 10 models, 1 unit

    def detachment(name: str):
        if name and name not in out.detachments:
            out.detachments.append(name)

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        total = TOTAL.match(line)
        if total:
            out.points = out.points or int(total.group(1).replace(",", ""))
            continue
        labelled = LABELLED.match(line)
        if labelled:
            value = BRACKETS.sub("", labelled.group("value"))
            if labelled.group("key").lower().startswith("detachment"):
                for part in value.split(","):
                    detachment(_named(part, cat.detachments) or part.strip())
            else:
                out.disposition = out.disposition or _named(value, cat.dispositions) or value.strip()
            continue
        if line.startswith("#") or raw[:1].isspace() or line[0] in BULLET:     # headings, wargear, models
            continue
        found = UNIT.match(line) or DASH.match(line)
        if found:
            name, pts = found.group("name").strip(" -–:"), int(found.group("pts").replace(",", ""))
            name = MODELS.sub("", name)
            sheets = [_datasheet(part, by_norm) for part in name.split(" + ")]     # "Leader + Bodyguard"
            if all(sheets):
                for sheet in sheets:
                    out.units[sheet] = out.units.get(sheet, 0) + (1 if models else int(found.group("copies") or 1))
                continue
            if pts >= ARMY_POINTS:
                out.points = out.points or pts
                continue
            if not _named(line, cat.detachments) and not _named(line, cat.dispositions):
                out.unknown.append(name)
                continue
        named = _all_named(line, cat.detachments)
        for name in named:
            detachment(name)
        if not named and not out.disposition:
            out.disposition = _named(line, cat.dispositions)
    return out

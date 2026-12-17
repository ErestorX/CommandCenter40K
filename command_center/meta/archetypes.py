"""Archetypes: the faction's lists grouped by detachment and units, each group summed up as one list.

Lists are taken from the best record down. A list joins the group of its detachment whose core it is
most like (Jaccard similarity of their sets of datasheets, SIMILAR at least), or starts a group of its
own. A group's core is the units at least CORE of its lists include; its flex picks, those at least
FLEX of them include. A group's success is reckoned as a choice's (metric.standing): the share of the
faction's wins its lists earned, smoothed. The synthesised list is the core, each unit with the copies
most of its lists have, and the group's most played Force Disposition."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from command_center.meta import metric
from command_center.meta.lists import EventList

SIMILAR = 0.5
CORE = 0.5
FLEX = 0.25


@dataclass
class Archetype:
    detachment: str
    disposition: str
    lists: list[EventList]
    standing: metric.Standing
    core: dict[str, int] = field(default_factory=dict)     # datasheet -> copies, most included first
    flex: dict[str, int] = field(default_factory=dict)
    inclusion: dict[str, float] = field(default_factory=dict)      # datasheet -> share of the lists with it

    @property
    def points(self) -> int:
        """The lists' points on average (those that say)."""
        known = [e.points for e in self.lists if e.points]
        return round(sum(known) / len(known)) if known else 0

    @property
    def best(self) -> EventList:
        return max(self.lists, key=lambda e: (e.score / e.games if e.games else 0, e.games))


def similarity(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def _core(group: list[EventList], share: float) -> set[str]:
    counts = Counter(name for e in group for name in e.units)
    return {name for name, n in counts.items() if n / len(group) >= share}


def _copies(group: list[EventList], name: str) -> int:
    """The copies of a unit most of the group's lists with it have (the fewest on a tie)."""
    counts = Counter(e.units[name] for e in group if name in e.units)
    return min(counts, key=lambda c: (-counts[c], c))


def groups(lists: list[EventList]) -> list[list[EventList]]:
    order = sorted(lists, key=lambda e: (-(e.score / e.games if e.games else 0), -e.games))
    out: list[tuple[str, list[EventList]]] = []
    for e in order:
        mine = set(e.units)
        fits = [(similarity(mine, _core(g, CORE) or set(g[0].units)), i) for i, (det, g) in enumerate(out)
                if det == e.detachment]
        best = max(fits, default=(0.0, -1))
        if best[0] >= SIMILAR:
            out[best[1]][1].append(e)
        else:
            out.append((e.detachment, [e]))
    return [g for _, g in out]


def summarise(group: list[EventList], every: list[EventList]) -> Archetype:
    counts = Counter(name for e in group for name in e.units)
    inclusion = {name: n / len(group) for name, n in counts.most_common()}
    disposition = Counter(e.disposition for e in group if e.disposition).most_common(1)
    a = Archetype(group[0].detachment, disposition[0][0] if disposition else "", group,
                  metric.standing(group[0].detachment, group, every), inclusion=inclusion)
    for name, share in inclusion.items():
        if share >= CORE:
            a.core[name] = _copies(group, name)
        elif share >= FLEX:
            a.flex[name] = _copies(group, name)
    return a


def archetypes(lists: list[EventList], count: int = 2) -> list[Archetype]:
    """The `count` most successful archetypes; groups of several lists before single lists."""
    lists = [e for e in lists if e.units]           # the results without their list: nothing to group
    found = [summarise(g, lists) for g in groups(lists)]
    found.sort(key=lambda a: (len(a.lists) < 2, -a.standing.success, -len(a.lists)))
    return found[:count]

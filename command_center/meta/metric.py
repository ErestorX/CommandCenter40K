"""How successful a choice is (a detachment, a Force Disposition, a unit) in a faction's tournament lists.

Success is the share of the faction's wins earned by the lists with it:

    success = popularity x relative win rate
    popularity        = lists with it / the faction's lists     (players who chose it, whatever they scored)
    relative win rate = its win rate, smoothed / the faction's win rate

Unsmoothed, popularity x relative win rate is exactly the share of the faction's wins those lists
earned: a choice everyone plays and that wins as often as the rest scores its popularity; one few play
but that wins far more can still rank high. The win rate is smoothed towards the faction's (as if
SMOOTHING more games had been played at the faction's rate), so that a list going 5-0 once doesn't top
the table: the fewer its games, the closer to the faction's rate. A draw counts as half a win.

Results imported without their list, or without their detachments, say nothing of what they leave out:
each table counts only the lists that say (detachments: those naming theirs; units: those with units),
the faction's win rate all of them. Sites publish the lists of the best results (undefeated or one loss)
more than the others': among the results that say, those of each record weigh as much as among all the
faction's results (saying()), so that the winners don't stand for everyone. The units as well; but a
record none of whose lists is known is left out of them: with only the best results' lists, the units
tell what the winners play."""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from command_center.meta.lists import EventList

SMOOTHING = 10                              # games at the faction's win rate added to each choice's
FEW_LISTS = 3                               # a choice in fewer lists: shown, but not to be trusted
RELEVANT_LISTS = 30                         # a faction sample of fewer lists says little
Z95 = 1.96


@dataclass
class Standing:
    """A choice's numbers among a faction's lists."""
    name: str
    lists: int                              # lists with it
    popularity: float                       # their share of the faction's lists
    games: int
    win_rate: float                         # as played (wins + draws / 2) / games
    smoothed: float                         # towards the faction's win rate (SMOOTHING)
    relative: float                         # smoothed / the faction's win rate
    success: float                          # popularity x relative: its share of the faction's wins
    copies: float = 1.0                     # units: copies on average in the lists with it

    @property
    def few(self) -> bool:
        return self.lists < FEW_LISTS


@dataclass
class Sample:
    """The faction's lists as a whole."""
    lists: int
    games: int
    win_rate: float
    margin: float                           # half the 95% confidence interval of win_rate

    @property
    def relevant(self) -> bool:
        return self.lists >= RELEVANT_LISTS


Weight = Callable[[EventList], float]


def one(_e: EventList) -> float:
    return 1.0


def win_rate(lists: Iterable[EventList], weight: Weight = one) -> float:
    lists = list(lists)
    games = sum(weight(e) * e.games for e in lists)
    return sum(weight(e) * e.score for e in lists) / games if games else 0.0


def sample(lists: list[EventList]) -> Sample:
    games = sum(e.games for e in lists)
    p = win_rate(lists)
    margin = Z95 * math.sqrt(p * (1 - p) / games) if games else 1.0
    return Sample(len(lists), games, p, margin)


def standing(name: str, chosen: list[EventList], every: list[EventList], baseline: float | None = None,
             weight: Weight = one) -> Standing:
    """`chosen`: the lists with it, among `every` (the faction's). baseline: the faction's win rate. weight:
    how much each list counts (saying())."""
    p0 = win_rate(every, weight) if baseline is None else baseline
    return totals(name, len(chosen), sum(weight(e) for e in chosen), sum(weight(e) * e.games for e in chosen),
                  sum(weight(e) * e.score for e in chosen), sum(e.games for e in chosen),
                  sum(weight(e) for e in every), p0)


def totals(name: str, lists: int, weight: float, games: float, score: float, played: int, every: float,
           p0: float) -> Standing:
    """A choice's standing from its totals (what the meta database sums up): its lists, their weight, games
    and score (weighed), its games as played; the weight of all the lists, the faction's win rate."""
    smoothed = (score + SMOOTHING * p0) / (games + SMOOTHING)
    relative = smoothed / p0 if p0 > 0 else 1.0
    popularity = weight / every if every else 0.0
    return Standing(name, lists, popularity, played, score / games if games else 0.0, smoothed, relative,
                    popularity * relative)


def rank(lists: list[EventList], choices: Callable[[EventList], Iterable[str]], weight: Weight = one) -> list[Standing]:
    """Every choice of the lists (`choices`: what a list chose, e.g. its detachment), the most successful
    first."""
    p0 = win_rate(lists, weight)
    by: dict[str, list[EventList]] = {}
    for e in lists:
        for c in dict.fromkeys(choices(e)):
            if c:
                by.setdefault(c, []).append(e)
    return sorted((standing(name, chosen, lists, p0, weight) for name, chosen in by.items()),
                  key=lambda s: (-s.success, -s.lists, s.name))


def saying(lists: list[EventList], what: Callable[[EventList], object]) -> tuple[list[EventList], Weight]:
    """The lists that say `what` (their detachments, disposition), and how much each counts: the lists of
    each record (4-1-0...) weigh as much among them as among all `lists`, the weights averaging 1. A
    record none of whose lists says is left out."""
    known = [e for e in lists if what(e)]
    every = Counter(e.record for e in lists)
    said = Counter(e.record for e in known)
    weights = {r: every[r] / n for r, n in said.items()}
    norm = len(known) / sum(weights[e.record] for e in known) if known else 1.0
    return known, lambda e: weights[e.record] * norm


def detachments(lists: list[EventList]) -> list[Standing]:
    """Each detachment on its own: a list with two counts for both."""
    known, weight = saying(lists, lambda e: e.detachments)
    return rank(known, lambda e: e.detachments, weight)


ARMY_DP = 3                                 # the Detachment Points of an army (11th edition)


def combinations(lists: list[EventList], dp: dict[str, int], total: int = ARMY_DP, top: int = 5) -> list[Standing]:
    """The `top` most played combinations of detachments whose Detachment Points (`dp`) add up to `total`, a
    single detachment of that many among them; the lists with another total (or a detachment of unknown
    DP) are left out of them, but not out of their popularity's base."""
    def combo(e: EventList) -> list[str]:
        if e.detachments and all(d in dp for d in e.detachments) and sum(dp[d] for d in e.detachments) == total:
            return [" + ".join(sorted(e.detachments))]
        return []
    known, weight = saying(lists, lambda e: e.detachments)
    return sorted(rank(known, combo, weight), key=lambda s: (-s.lists, -s.success, s.name))[:top]


def dispositions(lists: list[EventList]) -> list[Standing]:
    known, weight = saying(lists, lambda e: e.disposition)
    return rank(known, lambda e: [e.disposition], weight)


def units(lists: list[EventList]) -> list[Standing]:
    lists, weight = saying(lists, lambda e: e.units)    # the lists published: mostly the best results'
    out = rank(lists, lambda e: e.units, weight)
    for s in out:
        having = [e.units[s.name] for e in lists if s.name in e.units]
        s.copies = sum(having) / len(having)
    return out

"""Army plan: what each army does to the other, made from the Engagement Optimizer's tests
(docs/optimizer-rework.md).

Each side swings twice, the sides independent of each other (no timeline): your units into his (your attacker
tests against his defender tests), then his units into yours, as if you had never struck first (his attacker
tests against your defender tests; when they aren't set, his units with nothing selected, only those better in
melee than at shooting charging, against yours with nothing selected: `chargers`).

A side's 2nd swing is at what its 1st left of the other army (each unit's chance to be there, and what is
left of it: its tests capped at the models or wounds left, played by UWUr from its most likely state), and
counts for Settings.second (two thirds) of the 1st. The 2nd swing brings 1 CP more on each side (EXTRA_CP) and
one more use of each stratagem (EXTRA_USES), still at most Settings.uses (2) in a swing. Both players spend all
they can on the 1st swing (the most it can do now, the safer course); the 2nd has what is left.

In a swing:
  - each attacking unit gets a target to shoot and one to charge (a slot per phase it has tests in);
  - the attacker buys offensive stratagems within its CP (Settings.cp_attack), each at most Settings.uses
    times (two turns' worth);
  - the defender answers with his defensive stratagems within his CP (Settings.cp_defend), each at most
    `uses` times, where they take the most value away (his best response);
  - how long a stratagem lasts (UWUr's duration) counts: one use of a lasting one (Instant of Grace, until
    the next Command phase) covers a unit's shooting and its charge, charged once; an answer lasting for one
    attacking unit (Armour of Contempt) protects the unit from that attacker only;
  - coverage comes first (every enemy unit targeted, if the slots allow), then the value removed.

What a unit's attacks do comes from the tests' distributions:
  - board states that may not happen are weighed by their likelihood (charged 70 %, in cover 80 %, or
    50 % for MONSTER / VEHICLE units), each test against its twin without the state;
  - the attacks into one unit are convolved (models slain, or wounds for a single model);
  - the swing chosen is then played by UWUr's sequences (damage carried from one attack to the next).

Value removed from a unit:
    value × [ λ · expected share removed + (1 − λ) · P(destroyed) ]

The units' values come from both armies' threat on each other:
    mine = μ · points + (1 − μ) · k · A · his
    his  = μ · points + (1 − μ) · k · B · mine
where A and B are what each unit removes of the other army's units, and k keeps each army's total at its
points. μ is the "points ↔ value in this game" slider.

Sequences and profiles are run through the callbacks given to Planner, so that the UI can run them on its
thread and tests in process.
"""
from __future__ import annotations

import json
import zlib
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, fields
from itertools import product
from statistics import median
from typing import Callable

import numpy as np

from command_center.analysis.plan import CHARGED, FIGHT, IN_COVER, PHASE_LABEL, PHASES, SHOOTING, THEIRS, YOURS
from command_center.analysis.sweep import FLOOR, USER, TestCase, TestRecord, case_sides

PHASE_OF = {v: k for k, v in PHASE_LABEL.items()}        # "Shooting" -> "shooting"
GOOD, NOTHING = 0.5, 0.25   # an answer this good deals with a unit; under NOTHING, it does nothing
MAX_COMBOS = 8              # sequences played per unit (likely states: charges made, cover)
GONE = 0.05                 # a unit less likely than this to be there is no target of a 2nd swing
EXTRA_CP, EXTRA_USES = 1, 1 # what the 2nd swing adds: CP on each side, uses of each stratagem
PASSES = 12                 # local search passes
Slot = tuple[str, str]      # (unit, phase)
Response = tuple[str, ...]  # the defensive stratagems of a unit in a phase
Answer = tuple[Response, str | None]    # ... and the one attacker they answer (None: every one in the phase)


def answer_to(response: dict, target: str, o: "Option") -> Response:
    """The defensive stratagems a swing's response sets against one attack."""
    strats, against = response.get((target, o.phase), ((), None))
    return strats if against in (None, o.attacker) else ()


# ------------------------------------------------------------------------------------------------ settings
@dataclass
class Settings:
    mu: float = 0.5             # points <-> value in this game
    lam: float = 0.5            # expected share removed <-> chance to destroy
    charged: float = 0.7        # likelihood of the board states
    cover: float = 0.8
    cover_big: float = 0.5      # MONSTER / VEHICLE units
    cp_attack: int = 3          # the attacker's CP for offensive stratagems, in a swing
    cp_defend: int = 3          # the defender's, for defensive ones
    uses: int = 2               # times each stratagem may be used in a swing (two turns' worth)
    second: float = 2 / 3       # what a 2nd swing counts for, against the 1st

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Settings":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in known})


# ------------------------------------------------------------------------------------------------ distributions
def _cap(p: np.ndarray, n: int) -> np.ndarray:
    """The mass past n folded into n (nothing is lost past the last model / wound)."""
    if len(p) > n + 1:
        p = np.concatenate([p[:n], [p[n:].sum()]])
    return p


@dataclass
class Dist:
    """P(k wounds lost) and P(k models slain) of one attack."""
    wounds: np.ndarray
    kills: np.ndarray

    @staticmethod
    def of(r: TestRecord) -> "Dist":
        return Dist(np.array(r.wounds_dist or [1.0]), np.array(r.kills_dist or [1.0]))

    @staticmethod
    def mix(parts: list[tuple[float, "Dist"]]) -> "Dist":
        def m(arrays):
            out = np.zeros(max(len(a) for _, a in arrays))
            for w, a in arrays:
                out[:len(a)] += w * a
            return out / max(out.sum(), 1e-12)
        return Dist(m([(w, d.wounds) for w, d in parts]), m([(w, d.kills) for w, d in parts]))

    def alive(self, p: float) -> "Dist":
        """The attack of a unit alive with probability p (else it does nothing)."""
        if p >= 1 - 1e-9:
            return self
        return Dist.mix([(p, self), (1 - p, NONE)])


NONE = Dist(np.array([1.0]), np.array([1.0]))


@dataclass
class Target:
    """A unit attacked in a swing."""
    name: str
    value: float                # the value of what is left of it
    alive: float                # the chance it is still there
    wounds: int
    models: int
    defences: dict[str, set[Response]] = field(default_factory=dict)    # phase -> its stratagems on offer

    def outcome(self, dists: list[Dist]) -> tuple[float, float]:
        """(expected share removed, P(destroyed)) of these attacks together, if it is there."""
        single = self.models <= 1
        n = max(1, self.wounds if single else self.models)
        acc = np.array([1.0])
        for d in dists:
            acc = _cap(np.convolve(acc, d.wounds if single else d.kills), n)
        acc = acc / max(acc.sum(), 1e-12)
        share = float((np.arange(len(acc)) * acc).sum()) / n
        return min(1.0, share), float(acc[n]) if len(acc) > n else 0.0


@dataclass(eq=False)
class Option:
    """One way a unit attacks a target in a phase: the tests used (best for it, the defender's free choices
    against it) and the stratagems bought."""
    id: int
    attacker: str
    phase: str
    target: str
    strats: Response            # stratagems bought
    cp: int
    dists: dict[Response, Dist]                         # his defensive stratagems -> the attack
    tests: dict[Response, tuple[str, str]]              # ... -> (attacker test key, defender test key)
    label: str = ""                                     # the attacker test, as the user named it

    @property
    def slot(self) -> Slot:
        return self.attacker, self.phase

    def dist(self, r: Response) -> Dist:
        return self.dists.get(r) or self.dists[()]


def score(lam: float, share: float, p: float) -> float:
    return lam * share + (1 - lam) * p


# ------------------------------------------------------------------------------------------------ options
class TurnData:
    """A swing's tests (records, with their cases), read as options for each slot."""

    def __init__(self, records: list[TestRecord], cases: dict[int, TestCase], settings: Settings,
                 big: dict[str, bool], strat_cp: dict[str, int], alive: dict[str, float] | None = None,
                 allowed: tuple[set, set] | None = None):
        """big: per defender, MONSTER / VEHICLE (cover is less likely); alive: per attacker, the chance it is
        there to attack; allowed: the user's tests to use, as ({(attacker, phase, key)}, {(defender, phase,
        key)}) (None: all). Their floors are always used."""
        self.records = [r for r in records if not r.error]
        self.cases = cases
        self.s = settings
        self.big = big
        self.strat_cp = strat_cp
        self.alive = alive or {}
        self.by_key: dict[tuple, TestRecord] = {}
        for r in self.records:
            self.by_key[r.attacker, r.defender, r.phase, r.att_key, r.def_key] = r
        self.allowed = allowed
        self.size: dict[str, tuple[int, int]] = {}         # defender -> (wounds, models) at the start
        for r in self.records:
            self.size.setdefault(r.defender, (r.wounds, r.models))
        self._ids = 0

    def _twin(self, key: str, flag: str) -> str | None:
        t = json.loads(key)
        flags = t[0]
        if flag not in flags:
            return None
        t[0] = [f for f in flags if f != flag]
        return json.dumps(t)

    def _dist(self, a, d, ph, tk, uk) -> Dist | None:
        """The attack of test tk against defender test uk, its board states weighed by their likelihood."""
        s = self.s
        tparts = [(1.0, tk)]
        if (tw := self._twin(tk, CHARGED)) and (a, d, ph, tw, uk) in self.by_key:
            tparts = [(s.charged, tk), (1 - s.charged, tw)]
        uparts = [(1.0, uk)]
        cover = s.cover_big if self.big.get(d) else s.cover
        if (uw := self._twin(uk, IN_COVER)) and (a, d, ph, tk, uw) in self.by_key:
            uparts = [(cover, uk), (1 - cover, uw)]
        parts = [(wt * wu, self.by_key.get((a, d, ph, t, u))) for wt, t in tparts for wu, u in uparts]
        parts = [(w, Dist.of(r)) for w, r in parts if r is not None]
        if not parts:
            return None
        total = sum(w for w, _ in parts)
        return Dist.mix([(w / total, x) for w, x in parts]).alive(self.alive.get(a, 1.0))

    def options(self, targets: dict[str, Target]) -> dict[Slot, list[Option]]:
        """Every slot's options: per target and set of stratagems bought, the attacker's best test with them
        against the defender's best free choice (min over his tests with the same stratagems of the max over
        ours), for each of his defensive stratagem sets."""
        groups: dict[tuple, list[TestRecord]] = defaultdict(list)
        for r in self.records:
            if r.defender in targets:
                groups[r.attacker, r.defender, r.phase].append(r)
        out: dict[Slot, list[Option]] = defaultdict(list)
        lam = self.s.lam
        for (a, d, ph), recs in groups.items():
            t = targets[d]
            ok_a, ok_d = self.allowed or (None, None)
            atts = {r.att_key: r for r in recs
                    if r.att_kind == FLOOR or (r.att_kind == USER and (ok_a is None or (a, ph, r.att_key) in ok_a))}
            dfns = {r.def_key: r for r in recs
                    if r.def_kind == FLOOR or (r.def_kind == USER and (ok_d is None or (d, ph, r.def_key) in ok_d))}
            if not atts or not dfns:
                continue
            dists = {(tk, uk): x for tk in atts for uk in dfns if (x := self._dist(a, d, ph, tk, uk))}
            value = {k: score(lam, *t.outcome([x])) for k, x in dists.items()}
            by_s: dict[Response, list[str]] = defaultdict(list)
            for tk, r in atts.items():
                by_s[tuple(sorted(r.att_strats))].append(tk)
            by_r: dict[Response, list[str]] = defaultdict(list)
            for uk, r in dfns.items():
                by_r[tuple(sorted(r.def_strats))].append(uk)
            if () not in by_r:                      # no test of his without stratagems: none to answer with
                continue
            phase = PHASE_OF.get(ph, ph)
            t.defences.setdefault(phase, set()).update(rr for rr in by_r if rr)
            for strats, tks in by_s.items():
                opt_d, opt_t = {}, {}
                for rr, uks in by_r.items():
                    best = None
                    for uk in uks:
                        cands = [(value[tk, uk], tk) for tk in tks if (tk, uk) in value]
                        if not cands:
                            continue
                        v, tk = max(cands)
                        if best is None or v < best[0]:
                            best = (v, tk, uk)
                    if best:
                        opt_d[rr], opt_t[rr] = dists[best[1], best[2]], (best[1], best[2])
                if () not in opt_d:
                    continue
                self._ids += 1
                label = atts[opt_t[()][0]].att_test
                out[a, phase].append(Option(self._ids, a, phase, d, strats,
                                            sum(self.strat_cp.get(x, 1) for x in strats), opt_d, opt_t, label))
        return dict(out)


# ------------------------------------------------------------------------------------------------ a swing
@dataclass
class Swing:
    side: str                                   # YOURS / THEIRS: who attacks
    choice: dict[Slot, Option | None]
    response: dict[tuple[str, str], Answer]     # (target, phase) -> his stratagems, and the attacker they answer
    covered: int
    value: float                                # value removed (estimate, before the sequences)
    cp: int = 0                                 # spent by the attacker
    enemy_cp: int = 0                           # spent by the defender, answering
    targets: dict[str, Target] = field(default_factory=dict)
    results: dict[str, dict] = field(default_factory=dict)   # target -> what the sequences found
    states: dict[str, dict] = field(default_factory=dict)    # target -> uwur UnitState (dict) it is most likely
                                                             # left in, if it is there

    def attacks_on(self, d: str) -> list[Option]:
        return [o for o in self.choice.values() if o and o.target == d]


class TurnSolver:
    """Targets and stratagems for one swing: local search from greedy starts, each candidate valued after the
    defender's best response. Each stratagem is used at most `uses` times, on either side."""

    def __init__(self, slots: dict[Slot, list[Option]], targets: dict[str, Target], lam: float, budget: int,
                 enemy_budget: int, enemy_cp: dict[str, int], coverage_first: bool, respond: bool, uses: int = 2,
                 cp: dict[str, int] | None = None, lasting: set[str] = frozenset(),
                 enemy_lasting: set[str] = frozenset(), enemy_one_attack: set[str] = frozenset(),
                 limit: dict[str, int] | None = None, enemy_limit: dict[str, int] | None = None):
        """cp: the attacker's stratagems' CP; lasting: those of his one use of which covers a unit's shooting and
        fight (charged once per unit); enemy_lasting: the same, the defender's (once per unit defended);
        enemy_one_attack: the defender's lasting for one attacking unit (Armour of Contempt); limit / enemy_limit:
        a stratagem's uses left, if under `uses` (a 2nd swing)."""
        self.slots = {s: opts for s, opts in slots.items() if opts}
        self.targets = targets
        self.lam = lam
        self.budget, self.enemy_budget, self.enemy_cp = budget, enemy_budget, enemy_cp
        self.coverage_first, self.respond = coverage_first, respond
        self.uses = uses
        self.cp = cp or {}
        self.lasting, self.enemy_lasting, self.enemy_one_attack = lasting, enemy_lasting, enemy_one_attack
        self.limit, self.enemy_limit = limit or {}, enemy_limit or {}
        self._value: dict[tuple, float] = {}
        self._eval: dict[tuple, tuple] = {}

    # -------- values
    def target_value(self, d: str, attacks: tuple[Option, ...], resp: dict[str, Answer]) -> float:
        """resp: phase -> (stratagems, the attacker they answer or None)."""
        key = (d, tuple(sorted(o.id for o in attacks)), tuple(sorted(resp.items(), key=str)))
        if key not in self._value:
            t = self.targets[d]
            share, p = t.outcome([o.dist(answer_to({(d, ph): a for ph, a in resp.items()}, d, o)) for o in attacks])
            self._value[key] = t.value * t.alive * score(self.lam, share, p)
        return self._value[key]

    def best_response(self, by_target: dict[str, tuple[Option, ...]]) -> tuple[dict, float, int]:
        """His defensive stratagems where they take the most value away per CP, each at most `uses` times,
        within his CP: (response {(target, phase): (stratagems, the attacker they answer or None)}, value left to
        us, CP he spends). One lasting for one attacking unit answers the attacker it saves most from; one
        lasting beyond the phase, already played on a unit, covers its other phase for nothing."""
        resp: dict[str, dict[str, Answer]] = {d: {} for d in by_target}
        cur = {d: self.target_value(d, atts, {}) for d, atts in by_target.items()}
        if not self.respond or self.enemy_budget <= 0:
            return {}, sum(cur.values()), 0
        used, spent, played = Counter(), 0, set()       # played: (unit, stratagem) of the lasting ones
        while True:
            best = None
            for d, atts in by_target.items():
                for ph in {o.phase for o in atts}:
                    if ph in resp[d]:
                        continue
                    for rr in self.targets[d].defences.get(ph, ()):
                        new = [x for x in rr if (d, x) not in played]
                        cost = sum(self.enemy_cp.get(x, 1) for x in new)
                        if spent + cost > self.enemy_budget or any(
                                used[x] >= min(self.uses, self.enemy_limit.get(x, self.uses)) for x in new):
                            continue
                        one = any(x in self.enemy_one_attack for x in rr)
                        for against in ([o.attacker for o in atts if o.phase == ph] if one else [None]):
                            v = self.target_value(d, atts, {**resp[d], ph: (rr, against)})
                            gain = (cur[d] - v) / max(cost, 1)
                            if gain > 1e-9 and (best is None or gain > best[0]):
                                best = (gain, d, ph, (rr, against), new, cost, v)
            if not best:
                break
            _, d, ph, answer, new, cost, v = best
            resp[d][ph] = answer
            cur[d] = v
            spent += cost
            used.update(new)
            played |= {(d, x) for x in new if x in self.enemy_lasting}
        flat = {(d, ph): a for d, r in resp.items() for ph, a in r.items()}
        return flat, sum(cur.values()), spent

    def evaluate(self, choice: dict[Slot, Option | None]) -> tuple:
        """((targets covered, value removed), response, his CP spent)."""
        key = tuple(sorted(o.id for o in choice.values() if o))
        if key not in self._eval:
            by_t: dict[str, list[Option]] = defaultdict(list)
            for o in choice.values():
                if o:
                    by_t[o.target].append(o)
            resp, value, spent = self.best_response({d: tuple(v) for d, v in by_t.items()})
            self._eval[key] = ((len(by_t) if self.coverage_first else 0, value), resp, spent)
        return self._eval[key]

    def spend(self, choice: dict[Slot, Option | None]) -> tuple[int, Counter]:
        """(CP spent, uses of each stratagem): a lasting one a unit buys for its shooting and its fight is one
        use."""
        cp, used, played = 0, Counter(), set()
        for o in choice.values():
            if not o:
                continue
            for x in o.strats:
                if x in self.lasting:
                    if (o.attacker, x) in played:
                        continue
                    played.add((o.attacker, x))
                cp += self.cp.get(x, 1)
                used[x] += 1
        return cp, used

    def feasible(self, choice: dict[Slot, Option | None]) -> bool:
        """Within the CP, and no stratagem used more than `uses` times."""
        cp, used = self.spend(choice)
        return cp <= self.budget and all(n <= min(self.uses, self.limit.get(x, self.uses)) for x, n in used.items())

    @staticmethod
    def better(a: tuple, b: tuple) -> bool:
        return a[0] > b[0] or (a[0] == b[0] and a[1] > b[1] + 1e-9)

    # -------- search
    def _greedy(self, coverage: bool) -> dict[Slot, Option | None]:
        choice: dict[Slot, Option | None] = {s: None for s in self.slots}
        free = lambda: [s for s in self.slots if choice[s] is None]          # noqa: E731
        plain = {s: [o for o in opts if not o.strats] for s, opts in self.slots.items()}
        if coverage:
            reach = defaultdict(list)
            for s, opts in plain.items():
                for o in opts:
                    reach[o.target].append(o)
            for d in sorted(reach, key=lambda d: (len(reach[d]), d)):
                cands = [o for o in reach[d] if choice[o.slot] is None]
                if cands:
                    o = max(cands, key=lambda o: self.target_value(d, (o,), {}))
                    choice[o.slot] = o
        while free():
            cur = self.evaluate(choice)[0]
            best = None
            for s in free():
                for o in plain[s]:
                    v = self.evaluate({**choice, s: o})[0]
                    if self.better(v, cur) and (best is None or self.better(v, best[0])):
                        best = (v, s, o)
            if not best:
                break
            choice[best[1]] = best[2]
        while True:                                 # stratagems: the best value per CP first
            cur = self.evaluate(choice)[0]
            best = None
            for s, o in choice.items():
                if not o:
                    continue
                for u in self.slots[s]:
                    if u.target != o.target or not u.strats or u is o:
                        continue
                    trial = {**choice, s: u}
                    if not self.feasible(trial):
                        continue
                    v = self.evaluate(trial)[0]
                    if v[0] < cur[0]:
                        continue
                    gain = (v[1] - cur[1]) / max(1, self.spend(trial)[0] - self.spend(choice)[0])
                    if gain > 1e-9 and (best is None or gain > best[0]):
                        best = (gain, s, u)
            if not best:
                break
            choice[best[1]] = best[2]
        return choice

    def _local(self, choice: dict[Slot, Option | None]) -> dict[Slot, Option | None]:
        cur = self.evaluate(choice)[0]
        by_slot_target = {(s, o.target, o.strats): o for s, opts in self.slots.items() for o in opts}
        for _ in range(PASSES):
            improved = False
            for s, opts in self.slots.items():
                for o in [None, *opts]:
                    if o is choice[s]:
                        continue
                    trial = {**choice, s: o}
                    if not self.feasible(trial):
                        continue
                    v = self.evaluate(trial)[0]
                    if self.better(v, cur):
                        choice, cur, improved = trial, v, True
            slots = list(self.slots)
            for i, s1 in enumerate(slots):
                for s2 in slots[i + 1:]:
                    o1, o2 = choice[s1], choice[s2]
                    if not o1 or not o2 or s1[1] != s2[1] or o1.target == o2.target:
                        continue
                    n1 = by_slot_target.get((s1, o2.target, o1.strats))
                    n2 = by_slot_target.get((s2, o1.target, o2.strats))
                    if not n1 or not n2:
                        continue
                    trial = {**choice, s1: n1, s2: n2}
                    v = self.evaluate(trial)[0]
                    if self.feasible(trial) and self.better(v, cur):
                        choice, cur, improved = trial, v, True
            if not improved:
                break
        return choice

    def enemy_uses(self, response: dict) -> Counter:
        """The uses of each of the defender's stratagems in a response (a lasting one, once per unit)."""
        used, played = Counter(), set()
        for (d, _), (rr, _) in response.items():
            for x in rr:
                if x in self.enemy_lasting:
                    if (d, x) in played:
                        continue
                    played.add((d, x))
                used[x] += 1
        return used

    def solve(self) -> tuple[dict[Slot, Option | None], dict, int]:
        """(choice, his response, his CP spent)."""
        if not self.slots:
            return {}, {}, 0
        starts = [self._greedy(True)] + ([self._greedy(False)] if self.coverage_first else [])
        best = None
        for c in starts:
            c = self._local(c)
            if best is None or self.better(self.evaluate(c)[0], self.evaluate(best)[0]):
                best = c
        _, resp, spent = self.evaluate(best)
        return best, resp, spent

    def value_of(self, choice: dict[Slot, Option | None]) -> float:
        return self.evaluate(choice)[0][1]


def chargers(slots: dict[Slot, list[Option]], targets: dict[str, Target], lam: float) -> set[str]:
    """The units that charge in a swing made of no tests of the user's: those whose melee removes more than
    their shooting, on average over the targets (nothing bought). The others only shoot."""
    def mean(a: str, ph: str) -> float:
        vals = [score(lam, *targets[o.target].outcome([o.dist(())])) for o in slots.get((a, ph), []) if not o.strats]
        return sum(vals) / len(vals) if vals else 0.0
    return {a for a, ph in slots if ph == FIGHT and mean(a, FIGHT) > mean(a, SHOOTING)}


# ------------------------------------------------------------------------------------------------ values
def unit_values(points_mine: dict[str, float], points_his: dict[str, float], a: dict[tuple, float],
                b: dict[tuple, float], mu: float, iters: int = 200) -> tuple[dict, dict]:
    """Both armies' values (module docstring): a[(mine, his)] / b[(his, mine)] are what a unit removes of
    another in a round (0..1)."""
    mine, his = list(points_mine), list(points_his)
    pm = np.array([points_mine[u] for u in mine], dtype=float)
    ph = np.array([points_his[u] for u in his], dtype=float)
    A = np.array([[a.get((u, v), 0.0) for v in his] for u in mine]).reshape(len(mine), len(his))
    B = np.array([[b.get((v, u), 0.0) for u in mine] for v in his]).reshape(len(his), len(mine))

    def scaled(threat, points):
        total = threat.sum()
        return threat * (points.sum() / total) if total > 1e-12 else points.copy()
    m, h = pm.copy(), ph.copy()
    for _ in range(iters):
        h2 = mu * ph + (1 - mu) * scaled(B @ m, ph)
        m2 = mu * pm + (1 - mu) * scaled(A @ h2, pm)
        done = np.allclose(m2, m, rtol=1e-6, atol=1e-6) and np.allclose(h2, h, rtol=1e-6, atol=1e-6)
        m, h = m2, h2
        if done:
            break
    return dict(zip(mine, m.tolist())), dict(zip(his, h.tolist()))


# ------------------------------------------------------------------------------------------------ profiles
def profile_label(p) -> str:
    """"T9–11 · 3+/5++ · W10+ · Vehicle · FNP 6+" from a uwur UnitProfile."""
    if not p or not p.bodies:
        return "?"
    b = p.bodies[0]
    t = b.T
    band = "T≤3" if t <= 3 else "T4–5" if t <= 5 else "T6–8" if t <= 8 else "T9–11" if t <= 11 else "T12+"
    inv = p.best.get("invulnerable") or b.InSv
    save = (f"{b.Sv}+" if b.Sv else "–") + (f"/{inv}++" if inv else "")
    w = "W1" if b.W <= 1 else "W2–3" if b.W <= 3 else "W4–9" if b.W <= 9 else "W10+"
    kw = {k.upper() for k in p.keywords}
    kind = next((k.title() for k in ("VEHICLE", "MONSTER", "MOUNTED", "BEAST", "SWARM", "INFANTRY") if k in kw), "")
    parts = [band, save, w] + ([kind] if kind else [])
    if fnp := p.best.get("feel_no_pain"):
        parts.append(f"FNP {fnp}+")
    if "damage_reduction" in p.defences:
        parts.append("−Damage")
    return " · ".join(parts)




# ------------------------------------------------------------------------------------------------ the plan
@dataclass
class PlanInputs:
    """What a plan is made from, gathered by the Optimizer when its tests are run."""
    cases: list[TestCase]                       # both swings' tests (with their variants): TestCase.direction
    mine: dict[str, int]                        # our units taking part -> points
    his: dict[str, int]
    sides_mine: dict[str, dict] = field(default_factory=dict)  # unit -> uwur Side dict (profiles)
    sides_his: dict[str, dict] = field(default_factory=dict)
    our_cp: dict[str, int] = field(default_factory=dict)       # stratagem -> CP
    their_cp: dict[str, int] = field(default_factory=dict)
    our_lasting: set[str] = field(default_factory=set)        # one use covers a unit's shooting and fight
    their_lasting: set[str] = field(default_factory=set)
    our_one_attack: set[str] = field(default_factory=set)     # lasts for one attacking unit (Armour of Contempt)
    their_one_attack: set[str] = field(default_factory=set)
    theirs_default: bool = False                # his swing isn't the user's: only those better in melee charge
    trials: int = 2000


@dataclass
class Plan:
    settings: Settings
    swings: dict[str, list[Swing]]             # YOURS, THEIRS -> [1st swing, 2nd swing]
    values_mine: dict[str, float]
    values_his: dict[str, float]
    profiles_mine: dict[str, str]              # unit -> profile label
    profiles_his: dict[str, str]
    report: dict                               # see Planner.report
    errors: list[str] = field(default_factory=list)


class Cancelled(Exception):
    pass


class Planner:
    """Makes the plan from the tests of both swings (records). run_sequence(defender Side, attacks, trials, seed) ->
    uwur SequenceResult; profile(side dict) -> uwur UnitProfile; progress(text); cancelled() -> bool; allowed: per
    swing, the user's tests to use (TurnData)."""

    def __init__(self, inputs: PlanInputs, records: list[TestRecord], settings: Settings,
                 run_sequence: Callable, profile: Callable, progress: Callable[[str], None] | None = None,
                 cancelled: Callable[[], bool] | None = None, allowed: dict[str, tuple[set, set]] | None = None):
        self.inp, self.s = inputs, settings
        self.run_sequence, self.profile = run_sequence, profile
        self.progress = progress or (lambda text: None)
        self.cancelled = cancelled or (lambda: False)
        self.allowed = allowed or {}
        self.errors: list[str] = []
        self.chargers: set[str] | None = None   # his units that charge in his swing, when it isn't the user's
        self.cases = {c.id: c for c in inputs.cases}
        self.records = {
            YOURS: [r for r in records if r.direction == YOURS and r.attacker in inputs.mine and r.defender in inputs.his],
            THEIRS: [r for r in records if r.direction == THEIRS and r.attacker in inputs.his and r.defender in inputs.mine]}

    def _profiles(self, sides: dict[str, dict]) -> tuple[dict[str, str], dict[str, bool]]:
        """Each unit's profile label, and whether it is a MONSTER / VEHICLE (cover is less likely)."""
        labels, big = {}, {}
        for u, side in sides.items():
            try:
                p = self.profile(side)
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"{u}: {e}")
                p = None
            labels[u] = profile_label(p)
            big[u] = bool(p and {"MONSTER", "VEHICLE"} & {k.upper() for k in p.keywords})
        return labels, big

    def run(self) -> Plan:
        s, inp = self.s, self.inp
        self.progress("The units' profiles")
        prof_his, big_his = self._profiles(inp.sides_his)
        prof_mine, big_mine = self._profiles(inp.sides_mine)
        data = {YOURS: TurnData(self.records[YOURS], self.cases, s, big_his, inp.our_cp, allowed=self.allowed.get(YOURS)),
                THEIRS: TurnData(self.records[THEIRS], self.cases, s, big_mine, inp.their_cp,
                                 allowed=self.allowed.get(THEIRS))}
        # the units' values: what each removes of the other army, alone (nothing bought)
        whole = {k: {u: Target(u, 1.0, 1.0, w, m) for u, (w, m) in d.size.items()} for k, d in data.items()}
        if inp.theirs_default:
            self.chargers = chargers(data[THEIRS].options(whole[THEIRS]), whole[THEIRS], s.lam)
        a = self._solo(data[YOURS], whole[YOURS])
        b = self._solo(data[THEIRS], whole[THEIRS], self.chargers)
        values_mine, values_his = unit_values({u: float(p) for u, p in inp.mine.items()},
                                              {u: float(p) for u, p in inp.his.items()}, a, b, s.mu)
        swings, solvers = {}, {}
        for side, values, fighters in ((YOURS, values_his, None), (THEIRS, values_mine, self.chargers)):
            if self.cancelled():
                raise Cancelled
            name = "Your swings" if side == YOURS else "Their swings"
            self.progress(name)
            swings[side], solvers[side] = self._two_swings(side, data[side], values, fighters, name)
        report = {
            YOURS: self._report(swings[YOURS], solvers[YOURS], values_his, values_mine, prof_his, inp.his, inp.mine),
            THEIRS: self._report(swings[THEIRS], solvers[THEIRS], values_mine, values_his, prof_mine, inp.mine,
                                 inp.his)}
        return Plan(s, swings, values_mine, values_his, prof_mine, prof_his, report, list(dict.fromkeys(self.errors)))

    def _solo(self, data: TurnData, targets: dict[str, Target], fighters: set[str] | None = None) -> dict[tuple, float]:
        """What each attacker removes of each target alone (its floor: shooting then fighting; only the
        `fighters` fight, if given)."""
        slots = {k: v for k, v in data.options(targets).items()
                 if fighters is None or k[1] != FIGHT or k[0] in fighters}
        out = {}
        for a in {s[0] for s in slots}:
            for d, t in targets.items():
                dists = [o.dist(()) for ph in PHASES for o in slots.get((a, ph), [])
                         if o.target == d and not o.strats]
                if dists:
                    out[a, d] = score(self.s.lam, *t.outcome(dists))
        return out

    def _swing(self, side: str, data: TurnData, targets: dict[str, Target], fighters: set[str] | None,
               budget: int, enemy_budget: int, limit: dict | None = None, enemy_limit: dict | None = None):
        s, inp = self.s, self.inp
        ours = side == YOURS
        slots = {k: v for k, v in data.options(targets).items()
                 if fighters is None or k[1] != FIGHT or k[0] in fighters}
        solver = TurnSolver(slots, targets, s.lam, budget, enemy_budget, inp.their_cp if ours else inp.our_cp,
                            True, True, s.uses, inp.our_cp if ours else inp.their_cp,
                            inp.our_lasting if ours else inp.their_lasting,
                            inp.their_lasting if ours else inp.our_lasting,
                            inp.their_one_attack if ours else inp.our_one_attack, limit, enemy_limit)
        choice, resp, spent = solver.solve()
        cov, value = solver.evaluate(choice)[0]
        return Swing(side, choice, resp, cov, value, solver.spend(choice)[0], spent, targets), solver

    def _two_swings(self, side: str, data: TurnData, values: dict, fighters: set[str] | None, name: str):
        """A side's 1st swing and its 2nd, at what the 1st left. Both players spend all they can on the 1st
        swing (the most it can do now); the 2nd has what is left of their CP and uses."""
        s = self.s
        full = {d: Target(d, values.get(d, 0.0), 1.0, w, m) for d, (w, m) in data.size.items()}
        total, enemy_total = s.cp_attack + EXTRA_CP, s.cp_defend + EXTRA_CP
        all_uses = s.uses + EXTRA_USES
        if self.cancelled():
            raise Cancelled
        first, sol1 = self._swing(side, data, full, fighters, total, enemy_total)
        self.progress(f"{name}: the 1st, played by UWUr")
        self._play(first, data)
        used, enemy_used = sol1.spend(first.choice)[1], sol1.enemy_uses(first.response)
        then, sol2 = self._swing(side, data, self._after(first), fighters, total - first.cp,
                                 enemy_total - first.enemy_cp, {x: all_uses - n for x, n in used.items()},
                                 {x: all_uses - n for x, n in enemy_used.items()})
        self.progress(f"{name}: the 2nd, played by UWUr")
        self._play(then, data, first.states)
        return [first, then], [sol1, sol2]

    def _after(self, swing: Swing) -> dict[str, Target]:
        """The targets of a 2nd swing: what the 1st left of each unit, if it is there: its chance to be, the
        value of what is left, and the models (or wounds, a single model) of its most likely state."""
        out = {}
        for d, t in swing.targets.items():
            r = swing.results.get(d, {"share": 0.0, "p": 0.0})
            alive = t.alive * (1 - r["p"])
            if alive < GONE:
                continue
            left = max(0.0, min(1.0, (1 - r["share"]) / max(1e-9, 1 - r["p"])))    # given it is there
            w, m = t.wounds, t.models
            st = swing.states.get(d)
            if m > 1:
                m = max(1, m - len(st.get("lost", []))) if st else max(1, round(m * left))
            else:
                w = max(1, w - sum(st.get("wounds", {}).values())) if st else max(1, round(w * left))
            out[d] = Target(d, t.value * left, alive, w, m)
        return out

    # -------- sequences
    def _play(self, swing: Swing, data: TurnData, states: dict[str, dict] | None = None) -> None:
        """Play the swing's attacks into each target with UWUr's sequences (the likely charges and cover as
        separate sequences, weighed), each target from its state (states: a 2nd swing's, from the 1st); keep the
        state each is most likely left in."""
        states = states or {}
        s = self.s
        for d, t in swing.targets.items():
            attacks = sorted(swing.attacks_on(d), key=lambda o: PHASES.index(o.phase))
            if not attacks:
                continue
            if self.cancelled():
                raise Cancelled
            # each attack: its test pair for his answer in its phase, and the states that may not happen
            per = []
            for o in attacks:
                tk, uk = o.tests.get(answer_to(swing.response, d, o), o.tests[()])
                per.append((o, tk, data._twin(tk, CHARGED), uk, data._twin(uk, IN_COVER)))
            cover = s.cover_big if data.big.get(d) else s.cover
            has_cover = any(uw for *_, uw in per)
            charge = [i for i, (_, _, tw, _, _) in enumerate(per) if tw]
            combos = []
            for covered in ((True, False) if has_cover else (False,)):
                pc = (cover if covered else 1 - cover) if has_cover else 1.0
                for made in product((True, False), repeat=len(charge)):
                    p = pc
                    for m in made:
                        p *= s.charged if m else 1 - s.charged
                    combos.append((p, covered, dict(zip(charge, made))))
            combos = sorted(combos, key=lambda c: -c[0])[:MAX_COMBOS]
            total = sum(p for p, *_ in combos)
            p_dead = share = 0.0
            ok = False
            left_in: dict[str, float] = defaultdict(float)
            for p, covered, made in combos:
                seq = []
                for i, (o, tk, tw, uk, uw) in enumerate(per):
                    a_key = tw if (i in made and not made[i]) else tk
                    d_key = uw if (uw and not covered) else uk
                    r = data.by_key.get((o.attacker, d, PHASE_LABEL[o.phase], a_key, d_key))
                    case = data.cases.get(r.id) if r else None
                    if case:
                        seq.append(case)
                if not seq:
                    continue
                try:
                    res = self._sequence(seq, max(500, int(self.inp.trials * p / total)),
                                         zlib.crc32(f"{d}|{swing.side}|{bool(states)}".encode()), states.get(d))
                except Exception as e:  # noqa: BLE001 - the estimate stands for it
                    self.errors.append(f"{d}: {e}")
                    continue
                ok = True
                w = p / total
                last = res.steps[-1] if res.steps else None
                if last:
                    single = t.models <= 1
                    dist = np.array(last.wounds_dist if single else last.kills_dist)
                    n = max(1, res.defender.get("wounds" if single else "models", 1))
                    share += w * float((np.arange(len(dist)) * dist).sum()) / n
                p_dead += w * (res.p_destroyed or 0.0)
                start = {x["name"] for x in res.defender.get("instances", [])}
                for st, q in res.outcomes:
                    if start - set(st.lost):                # still there
                        left_in[json.dumps(st.to_dict(), sort_keys=True)] += w * q
            if left_in:
                swing.states[d] = json.loads(max(left_in, key=left_in.get))
            elif d in states:
                swing.states[d] = states[d]
            if ok:
                swing.results[d] = {"share": min(1.0, share), "p": p_dead}
            else:                                   # no sequence: the estimate
                sh, pd = t.outcome([o.dist(answer_to(swing.response, d, o)) for o in attacks])
                swing.results[d] = {"share": sh, "p": pd, "estimate": True}

    def _sequence(self, cases: list[TestCase], trials: int, seed: int, state: dict | None = None):
        from uwur.api import Attack, Side, UnitState
        attacks = []
        defender = None
        for c in cases:
            att, dfn, cond = case_sides(c)
            if defender is None:
                defender = Side.from_dict(c.def_side)
                if state:
                    defender.state = UnitState.from_dict(state)
            attacks.append(Attack(att, cond, c.weapons, dfn))
        return self.run_sequence(defender, attacks, trials, seed)

    # -------- the report
    def _part(self, swing: Swing, solver: TurnSolver) -> dict:
        """One swing as the report shows it: its attacks (test, stratagems, what each does alone), the defender's
        answers, what it does to each target (share removed, chance destroyed, given the target is there:
        "there"), the CP spent on both sides, the value removed (estimates where UWUr didn't play it)."""
        lam = self.s.lam
        attacks = []
        for (u, ph), o in swing.choice.items():
            if o:
                tt = swing.targets[o.target]
                attacks.append({"attacker": u, "phase": ph, "target": o.target, "strats": list(o.strats),
                                "cp": o.cp, "test": o.label,
                                "alone": score(lam, *tt.outcome([o.dist(answer_to(swing.response, o.target, o))]))})
        answers = [{"target": d, "phase": ph, "strats": list(rr), "against": against}
                   for (d, ph), (rr, against) in swing.response.items()]
        removed = sum(swing.targets[d].value * swing.targets[d].alive * score(lam, r["share"], r["p"])
                      for d, r in swing.results.items())
        return {"attacks": attacks, "answers": answers, "cp": swing.cp, "enemy_cp": swing.enemy_cp, "removed": removed,
                "results": {d: dict(r) for d, r in swing.results.items()},
                "there": {d: t.alive for d, t in swing.targets.items()}}

    def _report(self, swings: list[Swing], solvers: list[TurnSolver], values_t: dict, values_a: dict, profiles: dict,
                targets: dict[str, int], attackers: dict[str, int]) -> dict:
        """A side's two swings as the report shows them:
        - "swings": each swing (_part);
        - "targets": each unit attacked (or not): its status, what both swings do to it (share removed, chance
          destroyed; "answer" mixes them), what the 1st does ("first"), the 1st without stratagems, the best
          one attacker does alone (and who), who deals with it alone;
        - "attackers": each attacking unit: what the swings lose without it (the 2nd weighed), the most it does
          alone (and where), regret, edge, whether it charges;
        - "profiles": the targets by profile, the gaps first; "removed" (the 2nd weighed), "cp", "enemy_cp"."""
        lam, w2 = self.s.lam, self.s.second
        (sw1, sw2), (sol1, sol2) = swings, solvers
        plain = {s: [o for o in opts if not o.strats] for s, opts in sol1.slots.items()}
        no_buys = {s: next((p for p in plain.get(s, []) if o and p.target == o.target), None)
                   for s, o in sw1.choice.items()}
        _, resp_nb, _ = sol1.evaluate(no_buys)
        loads = defaultdict(float)
        for o in sw1.choice.values():
            if o:
                loads[o.target] += score(lam, *sw1.targets[o.target].outcome([o.dist(())]))
        mid = median(values_t.values()) if values_t else 0.0
        out_t = []
        for d in targets:
            t = sw1.targets.get(d)
            r1 = sw1.results.get(d, {"share": 0.0, "p": 0.0})
            r2 = sw2.results.get(d, {"share": 0.0, "p": 0.0})
            share = 1 - (1 - r1["share"]) * (1 - r2["share"])       # the 2nd at what the 1st left, if there
            p = 1 - (1 - r1["p"]) * (1 - r2["p"])
            atts = sw1.attacks_on(d) + sw2.attacks_on(d)
            answer = score(lam, share, p) if atts else 0.0
            solo = {}
            for (ua, _), opts in sol1.slots.items():
                for o in opts:
                    if o.target == d and t:
                        solo[ua] = max(solo.get(ua, 0.0), score(lam, *t.outcome([o.dist(())])))
            ideal = max(solo.values(), default=0.0)
            redundancy = sum(v >= GOOD for v in solo.values())
            nb = [x for x in no_buys.values() if x and x.target == d]
            without = score(lam, *t.outcome([o.dist(answer_to(resp_nb, d, o)) for o in nb])) if t and nb else 0.0
            first = score(lam, r1["share"], r1["p"]) if sw1.attacks_on(d) else 0.0
            if answer < GOOD and ideal < NOTHING:
                status = "Unanswered"
            elif answer < GOOD:
                status = "Under-answered"
            elif first >= GOOD and without < GOOD:
                status = "Buff-dependent"
            elif redundancy == 1:                   # one unit alone deals with it, and no other could
                status = "Fragile"
            elif values_t.get(d, 0.0) < mid and loads.get(d, 0.0) >= 2:
                status = "Overcommitted"
            else:
                status = "Answered"
            out_t.append({"unit": d, "points": targets[d], "value": values_t.get(d, 0.0),
                          "profile": profiles.get(d, "?"), "status": status, "answer": answer, "share": share, "p": p,
                          "first": first, "without_buys": without, "ideal": ideal,
                          "best_by": max(solo, key=solo.get) if solo else None,
                          "answerers": sorted((u for u, v in solo.items() if v >= GOOD), key=lambda u: -solo[u]),
                          "redundancy": redundancy, "attackers": list(dict.fromkeys(o.attacker for o in atts))})
        groups = defaultdict(list)
        for u in out_t:
            groups[u["profile"]].append(u)
        prof = [{"profile": label, "units": [u["unit"] for u in us], "best": max(u["ideal"] for u in us),
                 "gone": max(u["p"] for u in us), "statuses": sorted({u["status"] for u in us}),
                 "gap": any(u["status"] in ("Unanswered", "Under-answered", "Buff-dependent", "Fragile") for u in us)}
                for label, us in groups.items()]
        prof.sort(key=lambda p: (not p["gap"], p["best"]))

        def contribution(sw: Swing, sol: TurnSolver, u: str) -> float:
            return sol.value_of(sw.choice) - sol.value_of({s: (None if s[0] == u else o) for s, o in sw.choice.items()})
        out_a = []
        for u in attackers:
            mine = [o for (ua, _), o in sw1.choice.items() if ua == u and o]
            best, best_target = 0.0, None
            for (ua, _), opts in sol1.slots.items():
                if ua == u:
                    for o in opts:
                        tt = sol1.targets[o.target]
                        v = tt.value * score(lam, *tt.outcome([o.dist(())]))
                        if v > best:
                            best, best_target = v, o.target
            edge = None
            if mine:
                o = max(mine, key=lambda o: sol1.targets[o.target].value)
                tt = sol1.targets[o.target]
                others = [score(lam, *tt.outcome([x.dist(())])) for (ua, _), opts in plain.items() if ua != u
                          for x in opts if x.target == o.target]
                edge = score(lam, *tt.outcome([o.dist(())])) - max(others, default=0.0)
            c1 = contribution(sw1, sol1, u)
            out_a.append({"unit": u, "points": attackers[u], "value": values_a.get(u, 0.0),
                          "contribution": c1 + w2 * contribution(sw2, sol2, u), "best": best,
                          "best_target": best_target, "regret": max(0.0, best - c1), "edge": edge,
                          "charges": self.chargers is None or sw1.side == YOURS or u in self.chargers})
        parts = [self._part(sw1, sol1), self._part(sw2, sol2)]
        return {"targets": out_t, "attackers": out_a, "profiles": prof, "swings": parts,
                "removed": parts[0]["removed"] + w2 * parts[1]["removed"],
                "cp": sw1.cp + sw2.cp, "enemy_cp": sw1.enemy_cp + sw2.enemy_cp}

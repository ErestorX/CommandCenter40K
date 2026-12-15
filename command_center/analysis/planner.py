"""Army plan: two battle rounds of one army against another, made from the Engagement Optimizer's tests.

The plan starts with our turn and covers four player turns: ours, theirs, ours, theirs
(docs/optimizer-rework.md, sections 6 and 8).

Each of our turns:
  - every unit of ours gets a target to shoot and a target to charge (a slot per phase it has tests in);
  - stratagems are bought within our CP, each once per phase;
  - the opponent answers with his defensive stratagems, within his CP, where they take the most away
    from us (his best response);
  - coverage comes first (every enemy unit targeted, if the slots allow), then the value removed.

Each of their turns: his units attack ours with what they have left (their floor: no stratagem), where it
removes the most value.

What a unit's attacks do comes from the tests' distributions:
  - board states that may not happen are weighed by their likelihood (charged 70 %, in cover 80 %, or
    50 % for MONSTER / VEHICLE units), each test against its twin without the state;
  - the attacks into one unit are convolved (models slain, or wounds for a single model);
  - the plan chosen is then played by UWUr's sequences (damage carried from one attack to the next),
    whose end states start the next turn (UnitState).

Value removed from a unit:
    value × [ λ · expected share removed + (1 − λ) · P(destroyed) ]

The units' values come from both armies' threat on each other:
    mine = μ · points + (1 − μ) · k · A · his
    his  = μ · points + (1 − μ) · k · B · mine
where A and B are what each unit removes of the other army's units, and k keeps each army's total at its
points. μ is the "points ↔ value in this game" slider.

Duels and sequences are run through the callbacks given to Planner, so that the UI can run them on its
workers and tests can run them in process.
"""
from __future__ import annotations

import json
import zlib
from collections import defaultdict
from dataclasses import asdict, dataclass, field, fields, replace
from itertools import product
from statistics import median
from typing import Callable

import numpy as np

from command_center.analysis.plan import CHARGED, IN_COVER, PHASE_LABEL, PHASES
from command_center.analysis.sweep import (FLOOR, USER, AttackerSpec, DefenderSpec, TestCase, TestRecord,
                                           build_cases, case_sides, test_key)

PHASE_OF = {v: k for k, v in PHASE_LABEL.items()}        # "Shooting" -> "shooting"
ROUNDS = 2
OURS, THEIRS = "ours", "theirs"
GONE = 0.05                 # a unit less likely than this to be alive takes no part in a turn
GOOD, NOTHING = 0.5, 0.25   # an answer this good deals with a unit; under NOTHING, it does nothing
MAX_COMBOS = 8              # sequences played per unit and turn (likely states: charges made, cover)
PASSES = 12                 # local search passes per turn
Slot = tuple[str, str]      # (unit, phase)
Response = tuple[str, ...]  # the defensive stratagems of a unit in a phase


# ------------------------------------------------------------------------------------------------ settings
@dataclass
class Settings:
    mu: float = 0.5             # points <-> value in this game
    lam: float = 0.5            # expected share removed <-> chance to destroy
    charged: float = 0.7        # likelihood of the board states
    cover: float = 0.8
    cover_big: float = 0.5      # MONSTER / VEHICLE units
    cp_start: int = 4           # CP at the start of the plan, for fighting
    cp_gain: int = 3            # gained per battle round
    cp_other: int = 1           # spent per battle round on anything but fighting

    @property
    def cp_net(self) -> int:
        return self.cp_gain - self.cp_other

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
    """A unit attacked in a turn, as it starts it."""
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
    """A turn's tests (records, with their cases), read as options for each slot."""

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


# ------------------------------------------------------------------------------------------------ a turn
@dataclass
class TurnPlan:
    side: str                                   # OURS / THEIRS
    round: int
    choice: dict[Slot, Option | None]
    response: dict[tuple[str, str], Response]   # (target, phase) -> his stratagems
    covered: int
    value: float                                # value removed (estimate, before the sequences)
    cp: int = 0                                 # spent by the active side
    enemy_cp: int = 0                           # spent by the other side, answering
    targets: dict[str, Target] = field(default_factory=dict)
    results: dict[str, dict] = field(default_factory=dict)   # target -> what the sequences found

    def attacks_on(self, d: str) -> list[Option]:
        return [o for o in self.choice.values() if o and o.target == d]


class TurnSolver:
    """Targets and stratagems for one turn: local search from greedy starts, each candidate valued after the
    opponent's best response."""

    def __init__(self, slots: dict[Slot, list[Option]], targets: dict[str, Target], lam: float, budget: int,
                 enemy_budget: int, enemy_cp: dict[str, int], coverage_first: bool, respond: bool):
        self.slots = {s: opts for s, opts in slots.items() if opts}
        self.targets = targets
        self.lam = lam
        self.budget, self.enemy_budget, self.enemy_cp = budget, enemy_budget, enemy_cp
        self.coverage_first, self.respond = coverage_first, respond
        self._value: dict[tuple, float] = {}
        self._eval: dict[tuple, tuple] = {}

    # -------- values
    def target_value(self, d: str, attacks: tuple[Option, ...], resp: dict[str, Response]) -> float:
        key = (d, tuple(sorted(o.id for o in attacks)), tuple(sorted(resp.items())))
        if key not in self._value:
            t = self.targets[d]
            share, p = t.outcome([o.dist(resp.get(o.phase, ())) for o in attacks])
            self._value[key] = t.value * t.alive * score(self.lam, share, p)
        return self._value[key]

    def best_response(self, by_target: dict[str, tuple[Option, ...]]) -> tuple[dict, float, int]:
        """His defensive stratagems where they take the most value away per CP, each once per phase, within
        his CP: (response, value left to us, CP he spends)."""
        resp: dict[str, dict[str, Response]] = {d: {} for d in by_target}
        cur = {d: self.target_value(d, atts, {}) for d, atts in by_target.items()}
        if not self.respond or self.enemy_budget <= 0:
            return {}, sum(cur.values()), 0
        used, spent = set(), 0
        while True:
            best = None
            for d, atts in by_target.items():
                for ph in {o.phase for o in atts}:
                    if ph in resp[d]:
                        continue
                    for rr in self.targets[d].defences.get(ph, ()):
                        cost = sum(self.enemy_cp.get(x, 1) for x in rr)
                        if spent + cost > self.enemy_budget or any((x, ph) in used for x in rr):
                            continue
                        v = self.target_value(d, atts, {**resp[d], ph: rr})
                        gain = (cur[d] - v) / max(cost, 1)
                        if gain > 1e-9 and (best is None or gain > best[0]):
                            best = (gain, d, ph, rr, cost, v)
            if not best:
                break
            _, d, ph, rr, cost, v = best
            resp[d][ph] = rr
            cur[d] = v
            spent += cost
            used |= {(x, ph) for x in rr}
        flat = {(d, ph): rr for d, r in resp.items() for ph, rr in r.items()}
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

    def feasible(self, choice: dict[Slot, Option | None]) -> bool:
        cp, used = 0, set()
        for o in choice.values():
            if not o:
                continue
            cp += o.cp
            for x in o.strats:
                if (x, o.phase) in used:
                    return False
                used.add((x, o.phase))
        return cp <= self.budget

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
                    gain = (v[1] - cur[1]) / max(1, u.cp - o.cp)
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
class Standing:
    """Where a unit stands between turns: the chance it is there, the uwur UnitState (dict) it is most
    likely in if it is, and what of it is left (0..1)."""
    alive: float = 1.0
    state: dict | None = None
    left: float = 1.0


@dataclass
class PlanInputs:
    """What a plan is made from, gathered by the Optimizer when its tests are run."""
    cases: list[TestCase]                       # our tests (with their variants), first round
    reverse_atts: list[AttackerSpec]            # his units attacking ours (their floor)
    reverse_defs: list[DefenderSpec]
    mine: dict[str, int]                        # our units taking part -> points
    his: dict[str, int]
    sides: dict[str, dict] = field(default_factory=dict)       # his units -> uwur Side dict (profiles)
    our_cp: dict[str, int] = field(default_factory=dict)       # stratagem -> CP
    their_cp: dict[str, int] = field(default_factory=dict)
    trials: int = 2000


@dataclass
class Plan:
    settings: Settings
    turns: list[TurnPlan]
    values_mine: dict[str, float]
    values_his: dict[str, float]
    profiles: dict[str, str]                   # his units -> profile label
    report: dict                               # see Planner.report
    errors: list[str] = field(default_factory=list)


class Cancelled(Exception):
    pass


class Planner:
    """Makes the plan. run_cases(cases) -> records; run_sequence(defender Side, attacks, trials, seed) ->
    uwur SequenceResult; profile(side dict) -> uwur UnitProfile; progress(text); cancelled() -> bool.
    cache: duels already run (kept between plans of the same results)."""

    def __init__(self, inputs: PlanInputs, records: list[TestRecord], settings: Settings,
                 run_cases: Callable, run_sequence: Callable, profile: Callable,
                 progress: Callable[[str], None] | None = None, cancelled: Callable[[], bool] | None = None,
                 cache: dict | None = None, allowed: tuple[set, set] | None = None):
        self.inp, self.records, self.s = inputs, records, settings
        self._run_cases, self.run_sequence, self.profile = run_cases, run_sequence, profile
        self.progress = progress or (lambda text: None)
        self.cancelled = cancelled or (lambda: False)
        self.cache = cache if cache is not None else {}
        self.allowed = allowed
        self.errors: list[str] = []
        self.cases = {c.id: c for c in inputs.cases if c.attacker in inputs.mine and c.defender in inputs.his}
        self.records = [r for r in records if r.id in self.cases]

    # -------- duels, cached
    @staticmethod
    def _case_key(c: TestCase) -> str:
        return json.dumps([c.attacker, c.defender, c.phase, test_key(c.att_test), test_key(c.def_test),
                           c.att_side, c.def_side, c.weapons, c.turn], sort_keys=True)

    def run_cases(self, cases: list[TestCase], what: str) -> list[TestRecord]:
        if self.cancelled():
            raise Cancelled
        todo = [c for c in cases if self._case_key(c) not in self.cache]
        if todo:
            self.progress(f"{what}: {len(todo):,} tests")
            for c, r in zip(todo, self._run_cases(todo)):
                self.cache[self._case_key(c)] = r
        if self.cancelled():
            raise Cancelled
        return [replace(self.cache[self._case_key(c)], id=c.id) for c in cases]

    # -------- helpers
    @staticmethod
    def _with_state(side: dict, st: Standing | None) -> dict:
        if not st or not st.state:
            return side
        return {**side, "state": st.state}

    def _restate(self, cases: list[TestCase], att: dict[str, Standing], dfn: dict[str, Standing]) -> list[TestCase]:
        """The cases again, each unit in its state (those likely gone left out)."""
        out = []
        for c in cases:
            a, d = att.get(c.attacker, Standing()), dfn.get(c.defender, Standing())
            if a.alive < GONE or d.alive < GONE:
                continue
            out.append(replace(c, id=len(out), att_side=self._with_state(c.att_side, a),
                               def_side=self._with_state(c.def_side, d)))
        return out

    def _targets(self, data: TurnData, values: dict[str, float], states: dict[str, Standing]) -> dict[str, Target]:
        out = {}
        for d, (w, m) in data.size.items():
            st = states.get(d, Standing())
            if st.alive >= GONE:
                out[d] = Target(d, values.get(d, 0.0) * st.left, st.alive, w, m)
        return out

    # -------- sequences
    def _play(self, turn: TurnPlan, data: TurnData, states: dict[str, Standing], full: dict[str, tuple[int, int]],
              rnd: int) -> None:
        """Play the turn's attacks into each target with UWUr's sequences (the likely charges and cover as
        separate sequences, weighed), and move the targets' states on."""
        s = self.s
        for d, t in turn.targets.items():
            attacks = sorted(turn.attacks_on(d), key=lambda o: PHASES.index(o.phase))
            if not attacks:
                continue
            if self.cancelled():
                raise Cancelled
            # each attack: its test pair for his response in its phase, and the states that may not happen
            per = []
            for o in attacks:
                tk, uk = o.tests.get(turn.response.get((d, o.phase), ()), o.tests[()])
                tw, uw = data._twin(tk, CHARGED), data._twin(uk, IN_COVER)
                per.append((o, tk, tw, uk, uw))
            cover = s.cover_big if data.big.get(d) else s.cover
            has_cover = any(uw for *_, uw in per)
            charge = [i for i, (_, tk, tw, _, _) in enumerate(per) if tw]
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
            merged: dict[str, float] = defaultdict(float)
            states_of: dict[str, dict] = {}
            p_dead = share = 0.0
            ok = False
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
                                         zlib.crc32(f"{d}|{rnd}|{turn.side}".encode()))
                except Exception as e:  # noqa: BLE001 - the estimate stands for it
                    self.errors.append(f"{d}: {e}")
                    continue
                ok = True
                w = p / total
                start = {x["name"]: x for x in res.defender.get("instances", [])}
                last = res.steps[-1] if res.steps else None
                n_models = max(1, res.defender.get("models", 1))
                n_wounds = max(1, res.defender.get("wounds", 1))
                if last:
                    dist = np.array(last.kills_dist if t.models > 1 else last.wounds_dist)
                    share += w * float((np.arange(len(dist)) * dist).sum()) / (n_models if t.models > 1 else n_wounds)
                p_dead += w * (res.p_destroyed or 0.0)
                for st, q in res.outcomes:
                    if set(start) - set(st.lost):
                        k = json.dumps(st.to_dict(), sort_keys=True)
                        merged[k] += w * q
                        states_of[k] = st.to_dict()
            prev = states.get(d, Standing())
            if not ok:                              # no sequence: the estimate
                sh, pd = t.outcome([o.dist(turn.response.get((d, o.phase), ())) for o in attacks])
                turn.results[d] = {"share": sh, "p": pd, "estimate": True}
                states[d] = replace(prev, alive=prev.alive * (1 - pd))
                continue
            turn.results[d] = {"share": min(1.0, share), "p": p_dead}
            st = states_of[max(merged, key=merged.get)] if merged else prev.state
            states[d] = Standing(prev.alive * (1 - p_dead), st, self._left(st, full.get(d), start))

    @staticmethod
    def _left(state: dict | None, full: tuple[int, int] | None, start: dict[str, dict]) -> float:
        """What of the unit a state leaves: models for a unit of several, wounds for a single model."""
        if not state or not full:
            return 1.0
        wounds0, models0 = full
        lost = set(state.get("lost", []))
        if models0 > 1:
            return max(0.0, (models0 - len(lost)) / models0)
        left = sum(m.get("W", 0) - state.get("wounds", {}).get(n, 0) for n, m in start.items() if n not in lost)
        return max(0.0, min(1.0, left / max(1, wounds0)))

    def _sequence(self, cases: list[TestCase], trials: int, seed: int):
        from uwur.api import Attack, Side
        attacks = []
        defender = None
        for c in cases:
            att, dfn, cond = case_sides(c)
            if defender is None:
                defender = Side.from_dict(c.def_side)
            attacks.append(Attack(att, cond, c.weapons, dfn))
        return self.run_sequence(defender, attacks, trials, seed)

    # -------- turns
    def _our_turn(self, rnd: int, data: TurnData, values: dict, states_his: dict, budget: int,
                  enemy_budget: int) -> tuple[TurnPlan, TurnSolver]:
        targets = self._targets(data, values, states_his)
        slots = data.options(targets)
        solver = TurnSolver(slots, targets, self.s.lam, budget, enemy_budget, self.inp.their_cp, True, True)
        choice, resp, spent = solver.solve()
        cov, value = solver.evaluate(choice)[0]
        cp = sum(o.cp for o in choice.values() if o)
        return TurnPlan(OURS, rnd, choice, resp, cov, value, cp, spent, targets), solver

    def _their_turn(self, rnd: int, data: TurnData, values: dict, states_mine: dict) -> TurnPlan:
        targets = self._targets(data, values, states_mine)
        solver = TurnSolver(data.options(targets), targets, self.s.lam, 0, 0, {}, False, False)
        choice, _, _ = solver.solve()
        return TurnPlan(THEIRS, rnd, choice, {}, solver.evaluate(choice)[0][0], solver.value_of(choice),
                        targets=targets)

    # -------- the whole plan
    def run(self) -> Plan:
        s, inp = self.s, self.inp
        # profiles of his units: cover is less likely for MONSTER / VEHICLE units, and the report groups them
        self.progress("Their units' profiles")
        profiles, big = {}, {}
        for d, side in inp.sides.items():
            try:
                p = self.profile(side)
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"{d}: {e}")
                p = None
            profiles[d] = profile_label(p)
            big[d] = bool(p and {"MONSTER", "VEHICLE"} & {k.upper() for k in p.keywords})
        full_his = {}
        for r in self.records:
            if r.phase and not r.error:
                full_his.setdefault(r.defender, (r.wounds, r.models))

        # round 1 data, and their threat on us (values)
        data1 = TurnData(self.records, self.cases, s, big, inp.our_cp, allowed=self.allowed)
        rev_cases = build_cases(inp.reverse_atts, inp.reverse_defs)
        rev_records = self.run_cases(rev_cases, "Their units into yours")
        rev = TurnData(rev_records, {c.id: c for c in rev_cases}, s, {}, {})
        full_mine = {}
        for r in rev_records:
            if not r.error:
                full_mine.setdefault(r.defender, (r.wounds, r.models))
        a = self._solo(data1, {d: Target(d, 1.0, 1.0, *full_his[d]) for d in full_his if d in inp.his})
        b = self._solo(rev, {u: Target(u, 1.0, 1.0, *full_mine[u]) for u in full_mine if u in inp.mine})
        values_mine, values_his = unit_values({u: float(p) for u, p in inp.mine.items()},
                                              {u: float(p) for u, p in inp.his.items()}, a, b, s.mu)

        budget1 = s.cp_start
        for _ in range(3):                         # at most twice again, banking CP for the next round
            turns, solvers, spent = self._rounds(data1, rev_cases, values_mine, values_his, big, full_his, full_mine,
                                                 budget1)
            ours = [t for t in turns if t.side == OURS]
            if len(ours) < 2 or ours[0].cp == 0:
                break
            # one CP fewer in round 1, one more in round 2: worth it?
            s1, s2 = solvers[0], solvers[1]
            loss = ours[0].value - self._resolve(s1, budget=ours[0].cp - 1)
            gain = self._resolve(s2, budget=s2.budget + 1) - ours[1].value
            if gain <= loss + 1e-9:
                break
            budget1 = ours[0].cp - 1
        self.progress("The report")
        report = self.report(turns, solvers, data1, values_mine, values_his, profiles)
        return Plan(s, turns, values_mine, values_his, profiles, report, list(dict.fromkeys(self.errors)))

    @staticmethod
    def _resolve(solver: TurnSolver, budget: int) -> float:
        other = TurnSolver(solver.slots, solver.targets, solver.lam, budget, solver.enemy_budget, solver.enemy_cp,
                           solver.coverage_first, solver.respond)
        other._value = solver._value
        return other.value_of(other.solve()[0])

    def _solo(self, data: TurnData, targets: dict[str, Target]) -> dict[tuple, float]:
        """What each attacker removes of each target alone, in a round (its floor: shooting then fighting)."""
        slots = data.options(targets)
        out = {}
        for a in {s[0] for s in slots}:
            for d, t in targets.items():
                dists = [o.dist(()) for ph in PHASES for o in slots.get((a, ph), [])
                         if o.target == d and not o.strats]
                if dists:
                    out[a, d] = score(self.s.lam, *t.outcome(dists))
        return out

    def _rounds(self, data1, rev_cases, values_mine, values_his, big, full_his, full_mine, budget1):
        s = self.s
        states_his: dict[str, Standing] = {}
        states_mine: dict[str, Standing] = {}
        turns, solvers = [], []
        ours_cp, theirs_cp = budget1, s.cp_start      # round 1: what round 2 may need can be kept (budget1)
        spent_total = 0
        data = data1
        for rnd in range(1, ROUNDS + 1):
            if rnd > 1:
                cases = self._restate(list(self.cases.values()), states_mine, states_his)
                records = self.run_cases(cases, f"Round {rnd}: your units into theirs")
                data = TurnData(records, {c.id: c for c in cases}, s, big, self.inp.our_cp,
                                {u: st.alive for u, st in states_mine.items()}, self.allowed)
            self.progress(f"Round {rnd}: your turn")
            turn, solver = self._our_turn(rnd, data, values_his, states_his, ours_cp, theirs_cp)
            if self.cancelled():
                raise Cancelled
            self.progress(f"Round {rnd}: playing your turn")
            self._play(turn, data, states_his, full_his, rnd)
            turns.append(turn)
            solvers.append(solver)
            spent_total += turn.cp
            ours_cp = s.cp_start - spent_total + s.cp_net * rnd          # what is left, and what comes in
            theirs_cp = theirs_cp - turn.enemy_cp + s.cp_net
            # their turn: his units, as our turn left them, into ours
            cases = self._restate(rev_cases, states_his, states_mine)
            records = self.run_cases(cases, f"Round {rnd}: their units into yours")
            rdata = TurnData(records, {c.id: c for c in cases}, s, {}, {}, {u: st.alive for u, st in states_his.items()})
            self.progress(f"Round {rnd}: their turn")
            theirs = self._their_turn(rnd, rdata, values_mine, states_mine)
            self._play(theirs, rdata, states_mine, full_mine, rnd)
            turns.append(theirs)
        return turns, solvers, spent_total

    # -------- the report
    def report(self, turns: list[TurnPlan], solvers: list[TurnSolver], data1: TurnData,
               values_mine: dict, values_his: dict, profiles: dict) -> dict:
        lam = self.s.lam
        t1 = next((t for t in turns if t.side == OURS), None)
        solver = solvers[0] if solvers else None
        his_units = list(self.inp.his)
        # end of each round: the chance each of his units is gone
        alive = {d: 1.0 for d in his_units}
        gone_by = {d: [] for d in his_units}
        lost_mine = 0.0
        removed = 0.0
        for t in turns:
            if t.side == OURS:
                for d, r in t.results.items():
                    alive[d] *= 1 - r["p"]
                    removed += t.targets[d].value * t.targets[d].alive * score(lam, r["share"], r["p"])
                for d in his_units:
                    gone_by[d].append(1 - alive[d])
            else:
                for u, r in t.results.items():
                    lost_mine += t.targets[u].value * t.targets[u].alive * score(lam, r["share"], r["p"])
        units = []
        if t1 and solver:
            plain = {s: [o for o in opts if not o.strats] for s, opts in solver.slots.items()}
            solo_plain = {(o.attacker, o.target): o for opts in plain.values() for o in opts}
            def floor_of(o):
                return next((p for p in plain.get(o.slot, []) if p.target == o.target), None) if o else None
            no_buys = {s: floor_of(o) for s, o in t1.choice.items()}
            _, resp_nb, _ = solver.evaluate(no_buys)
            loads = defaultdict(float)
            for o in t1.choice.values():
                if o:
                    loads[o.target] += score(lam, *t1.targets[o.target].outcome([o.dist(())]))
            vals = sorted(values_his.values())
            mid = median(vals) if vals else 0.0
            for d in his_units:
                t = t1.targets.get(d)
                atts = t1.attacks_on(d)
                res = t1.results.get(d, {})
                answer = score(lam, res.get("share", 0.0), res.get("p", 0.0)) if atts else 0.0
                solo = {}
                for (ua, ph), opts in solver.slots.items():
                    for o in opts:
                        if o.target == d and t:
                            solo[ua] = max(solo.get(ua, 0.0), score(lam, *t.outcome([o.dist(())])))
                ideal = max(solo.values(), default=0.0)
                ideal_floor = max((score(lam, *t.outcome([o.dist(())])) for o in solo_plain.values()
                                   if o.target == d), default=0.0) if t else 0.0
                redundancy = sum(v >= GOOD for v in solo.values())
                if t and atts:
                    resp = {ph: rr for (dd, ph), rr in t1.response.items() if dd == d}
                    nb = [x for x in no_buys.values() if x and x.target == d]
                    resp_nb_d = {ph: rr for (dd, ph), rr in resp_nb.items() if dd == d}
                    without = score(lam, *t.outcome([o.dist(resp_nb_d.get(o.phase, ())) for o in nb])) if nb else 0.0
                    main = max(atts, key=lambda o: score(lam, *t.outcome([o.dist(())])))
                    rest = [o for o in atts if o.attacker != main.attacker]
                    leave_one = score(lam, *t.outcome([o.dist(resp.get(o.phase, ())) for o in rest])) if rest else 0.0
                else:
                    without = leave_one = 0.0
                end = gone_by[d][-1] if gone_by[d] else 0.0
                if ideal < NOTHING and end < GOOD:
                    status = "Unanswered"
                elif end < GOOD and answer < GOOD:
                    status = "Under-answered"
                elif answer >= GOOD and without < GOOD:
                    status = "Buff-dependent"
                elif answer >= GOOD and redundancy <= 1:      # no other unit of ours could deal with it
                    status = "Fragile"
                elif values_his.get(d, 0.0) < mid and loads.get(d, 0.0) >= 2:
                    status = "Overcommitted"
                else:
                    status = "Answered"
                units.append({"unit": d, "points": self.inp.his.get(d, 0), "value": values_his.get(d, 0.0),
                              "profile": profiles.get(d, "?"), "status": status, "answer": answer,
                              "without_buys": without, "ideal": ideal, "ideal_floor": ideal_floor,
                              "redundancy": redundancy, "leave_one_out": leave_one,
                              "gone": gone_by[d], "attackers": [o.attacker for o in atts]})
        # profiles: the answers by kind of unit
        groups = defaultdict(list)
        for u in units:
            groups[u["profile"]].append(u)
        prof = []
        for label, us in groups.items():
            bad = [u for u in us if u["status"] in ("Unanswered", "Under-answered", "Buff-dependent", "Fragile")]
            prof.append({"profile": label, "units": [u["unit"] for u in us],
                         "best": max(u["ideal"] for u in us), "gone": max(u["gone"][-1] if u["gone"] else 0 for u in us),
                         "statuses": sorted({u["status"] for u in us}), "gap": bool(bad)})
        prof.sort(key=lambda p: (not p["gap"], p["best"]))
        # our units: what each does in the plan, against what it could have done
        mine = []
        if t1 and solver:
            total = solver.value_of(t1.choice)
            for u in self.inp.mine:
                slots = [s for s in t1.choice if s[0] == u]
                if not slots and not any(s[0] == u for s in solver.slots):
                    continue
                without_u = {s: (None if s[0] == u else o) for s, o in t1.choice.items()}
                contribution = total - solver.value_of(without_u)
                best = 0.0
                for (ua, ph), opts in solver.slots.items():
                    if ua != u:
                        continue
                    for o in opts:
                        tt = solver.targets[o.target]
                        best = max(best, tt.value * score(lam, *tt.outcome([o.dist(())])))
                targets = [(s[1], t1.choice[s]) for s in slots if t1.choice[s]]
                edge = None
                if targets:
                    o = max((o for _, o in targets), key=lambda o: solver.targets[o.target].value)
                    tt = solver.targets[o.target]
                    me = score(lam, *tt.outcome([o.dist(())]))
                    others = [score(lam, *tt.outcome([x.dist(())])) for (ua, _), opts in solver.slots.items()
                              if ua != u for x in opts if x.target == o.target and not x.strats]
                    edge = me - max(others, default=0.0)
                mine.append({"unit": u, "points": self.inp.mine.get(u, 0), "value": values_mine.get(u, 0.0),
                             "contribution": contribution, "best": best, "regret": max(0.0, best - contribution),
                             "edge": edge})
        return {"units": units, "profiles": prof, "mine": mine, "removed": removed, "lost": lost_mine,
                "cp": [t.cp for t in turns if t.side == OURS],
                "enemy_cp": [t.enemy_cp for t in turns if t.side == OURS]}

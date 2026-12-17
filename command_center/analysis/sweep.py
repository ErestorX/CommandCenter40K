"""Sweep: every selected attacker x every selected defender x each phase x each attacker test
x each defender test, each a UWUr duel. No UI, so it can run in worker processes: each has an engine of
its own (UWUr's database loads once per process).

Tests of the same attacker/defender/phase share a random seed ("common random numbers"),
so differences between tests aren't drowned in dice noise.

Besides the user's tests, each unit gets the variants the army plan (analysis/planner.py) weighs them
with: a test's floor (its stratagems left out: no CP spent) and its twin without a board state that may
not happen (attacker: not charged; defender: not in cover). They are "implicit" (TestRecord.att_kind /
def_kind): the results' views leave them out.
"""
from __future__ import annotations

import json
import os
import zlib
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from typing import Callable

from command_center.analysis.plan import ATTACKER, CHARGED, IN_COVER, PHASE_LABEL, YOURS, TestPackage

USER, FLOOR, TWIN = "", "floor", "twin"          # where a test comes from: the user's, or one of its variants


@dataclass
class AttackerSpec:
    name: str                                  # "Captain + Company Heroes"
    points: int
    side: dict                                 # uwur.api.Side, as to_dict() gives it (the list's unit and army)
    weapons: dict[str, list[str]]              # phase -> weapons firing in that phase, in order ("Weapon:Profile")
    tests: dict[str, list[TestPackage]]        # phase -> tests run in that phase (what the phase offers only)
    helpers: dict[str, dict] = field(default_factory=dict)  # label -> a unit that can support it (UnitSpec dict)


@dataclass
class DefenderSpec:
    name: str
    points: int
    side: dict
    tests: dict[str, list[TestPackage]]        # phase -> its tests in that phase
    helpers: dict[str, dict] = field(default_factory=dict)


@dataclass
class TestCase:
    id: int
    attacker: str
    defender: str
    phase: str
    att_test: TestPackage
    def_test: TestPackage
    att_points: int
    def_points: int
    att_side: dict
    def_side: dict
    weapons: list[str]
    seed: int
    att_helpers: dict[str, dict] = field(default_factory=dict)
    def_helpers: dict[str, dict] = field(default_factory=dict)
    att_kind: str = USER
    def_kind: str = USER
    turn: str = "attacker"                     # Conditions.turn: every test is played in the attacker's turn
    direction: str = YOURS                     # the swing it belongs to: YOURS (your units attack) or THEIRS


@dataclass
class TestRecord:
    """One finished test, flat and serialisable (CSV/JSON friendly)."""
    id: int
    attacker: str
    defender: str
    phase: str                 # "Shooting" / "Fight"
    att_test: str              # attacker test label ("Remained stationary, Command Re-Roll")
    def_test: str              # defender test label
    att_points: int
    def_points: int
    models: int
    wounds: int
    dmg_mean: float
    dmg_sd: float
    dmg_p5: float
    dmg_p95: float
    slain_mean: float
    slain_p5: float
    slain_p95: float
    p_wipe: float
    frac_wounds: float         # expected share of the unit's wounds removed
    pts_removed: float         # defender points x expected share of models slain
    pts_per_100: float         # points removed per 100 attacker points
    error: str = ""
    # for the army plan: which tests these are, and the whole distributions
    att_key: str = ""          # test_key() of the tests
    def_key: str = ""
    att_strats: list[str] = field(default_factory=list)
    def_strats: list[str] = field(default_factory=list)
    att_flags: list[str] = field(default_factory=list)
    def_flags: list[str] = field(default_factory=list)
    att_kind: str = USER       # USER, FLOOR or TWIN
    def_kind: str = USER
    direction: str = YOURS     # the swing: YOURS (your units attack) or THEIRS (his)
    wounds_dist: list[float] = field(default_factory=list)     # P(k wounds lost), k = 0..wounds
    kills_dist: list[float] = field(default_factory=list)      # P(k models slain), k = 0..models

    @property
    def implicit(self) -> bool:
        """A variant the army plan needs, not one of the user's tests."""
        return bool(self.att_kind or self.def_kind)

    def as_dict(self) -> dict:
        return asdict(self)


def test_key(t: TestPackage) -> str:
    """What a test does, as a string (TestPackage.key())."""
    return json.dumps(t.key())


def variants(tests: list[TestPackage], role: str) -> dict[str, tuple[TestPackage, str]]:
    """The tests (the same once only: what a phase doesn't offer is left out of them, which can make two
    the same) and the variants the army plan needs, by key: (test, USER / FLOOR / TWIN)."""
    state = (CHARGED if role == ATTACKER else IN_COVER,)
    out = {test_key(t): (t, USER) for t in tests}
    for t in tests:
        for v, kind in ((t.without(stratagems=True), FLOOR), (t.without(flags=state), TWIN),
                        (t.without(True, state), TWIN)):
            out.setdefault(test_key(v), (v, kind))
    return out


def build_cases(attackers: list[AttackerSpec], defenders: list[DefenderSpec], direction: str = YOURS,
                first_id: int = 0) -> list[TestCase]:
    """direction: the swing the tests belong to; first_id: the first test's id (both swings run together)."""
    cases: list[TestCase] = []
    for a in attackers:
        for d in defenders:
            for phase, tests in a.tests.items():
                weapons = a.weapons.get(phase) or []
                if not weapons:
                    continue                 # nothing fires in this phase
                seed = zlib.crc32(f"{a.name}|{d.name}|{phase}".encode())
                att = variants(tests, ATTACKER)
                dfn = variants(d.tests.get(phase, []), "defender")
                for at, ak in att.values():
                    for dt, dk in dfn.values():
                        cases.append(TestCase(first_id + len(cases), a.name, d.name, phase, at, dt, a.points,
                                              d.points, a.side, d.side, weapons, seed, a.helpers, d.helpers, ak, dk,
                                              direction=direction))
    return cases


def case_sides(case: TestCase):
    """(attacker Side, defender Side, Conditions) of a test: each side with what its test selects."""
    from uwur.api import Conditions, Side, Support, UnitSpec
    att, dfn = Side.from_dict(case.att_side), Side.from_dict(case.def_side)
    for side, test, helpers in ((att, case.att_test, case.att_helpers), (dfn, case.def_test, case.def_helpers)):
        side.stratagems = list(test.stratagems)
        side.activated = list(test.rules)
        side.selections = {**side.selections, **test.choices}
        side.support = [Support(UnitSpec.from_dict(helpers[u])) for u in test.support if u in helpers]
    cond = Conditions(phase=case.phase, distance=case.att_test.distance, turn=case.turn,
                      flags=sorted(set(case.att_test.flags) | set(case.def_test.flags)))
    return att, dfn, cond


def percentile(probs: list[float], q: float) -> int:
    """The smallest k with P(X <= k) >= q, for a distribution over 0, 1, 2..."""
    cum = 0.0
    for k, p in enumerate(probs):
        cum += p
        if cum >= q - 1e-9:
            return k
    return max(0, len(probs) - 1)


def moments(probs: list[float]) -> tuple[float, float]:
    total = sum(probs) or 1.0
    mean = sum(k * p for k, p in enumerate(probs)) / total
    var = sum((k - mean) ** 2 * p for k, p in enumerate(probs)) / total
    return mean, max(0.0, var) ** 0.5


_ENGINE = None


def _engine():
    """This process's engine (worker processes make their own, once)."""
    global _ENGINE
    if _ENGINE is None:
        from uwur.api import Engine
        _ENGINE = Engine()
    return _ENGINE


def run_case(case: TestCase, trials: int, engine=None) -> TestRecord:
    """Run one test. Top-level so worker processes can import it."""
    engine = engine or _engine()
    base = dict(id=case.id, attacker=case.attacker, defender=case.defender, phase=PHASE_LABEL[case.phase],
                att_test=case.att_test.label(), def_test=case.def_test.label(), att_points=case.att_points,
                def_points=case.def_points)
    which = dict(att_key=test_key(case.att_test), def_key=test_key(case.def_test),
                 att_strats=list(case.att_test.stratagems), def_strats=list(case.def_test.stratagems),
                 att_flags=list(case.att_test.flags), def_flags=list(case.def_test.flags),
                 att_kind=case.att_kind, def_kind=case.def_kind, direction=case.direction)
    try:
        att, dfn, cond = case_sides(case)
        r = engine.duel(att, dfn, cond, weapons=case.weapons, trials=trials, seed=case.seed)
        models, wounds = r.defender["models"], r.defender["wounds"]
        if not r.sim:                       # nothing could attack it (out of range, not visible)
            r.sim = {"wounds_dist": [1.0], "kills_dist": [1.0], "p_wipe": 0.0}
    except Exception as e:  # noqa: BLE001 - one bad test must not stop the sweep
        return TestRecord(**base, models=0, wounds=0, dmg_mean=0, dmg_sd=0, dmg_p5=0, dmg_p95=0, slain_mean=0,
                          slain_p5=0, slain_p95=0, p_wipe=0, frac_wounds=0, pts_removed=0, pts_per_100=0, error=str(e),
                          **which)
    dmg, dmg_sd = moments(r.sim["wounds_dist"])
    slain, _ = moments(r.sim["kills_dist"])
    pts_removed = case.def_points * slain / max(1, models)
    return TestRecord(
        **base, models=models, wounds=wounds,
        dmg_mean=dmg, dmg_sd=dmg_sd,
        dmg_p5=float(percentile(r.sim["wounds_dist"], 0.05)), dmg_p95=float(percentile(r.sim["wounds_dist"], 0.95)),
        slain_mean=slain, slain_p5=float(percentile(r.sim["kills_dist"], 0.05)),
        slain_p95=float(percentile(r.sim["kills_dist"], 0.95)),
        p_wipe=r.sim["p_wipe"], frac_wounds=dmg / max(1, wounds),
        pts_removed=pts_removed, pts_per_100=100 * pts_removed / max(1, case.att_points),
        wounds_dist=list(r.sim["wounds_dist"]), kills_dist=list(r.sim["kills_dist"]), **which,
    )


def _run_chunk(chunk: list[TestCase], trials: int) -> list[TestRecord]:
    return [run_case(c, trials) for c in chunk]


def default_workers() -> int:
    """Every CPU there is (Windows' process pools take 61 at most)."""
    return max(1, min(61, os.cpu_count() or 1))


def run_sweep(cases: list[TestCase], trials: int = 5_000, workers: int | None = None,
              progress: Callable[[int, int], None] | None = None,
              cancelled: Callable[[], bool] | None = None, engine=None) -> list[TestRecord]:
    """Run all cases; `progress(done, total)` is called as results arrive (from this thread). engine: the one
    to run them with in this process (workers <= 1), if not this module's own."""
    total = len(cases)
    workers = default_workers() if workers is None else workers
    done: list[TestRecord] = []
    if total == 0:
        return done
    if workers <= 1 or total < 8:
        for c in cases:
            if cancelled and cancelled():
                break
            done.append(run_case(c, trials, engine))
            if progress:
                progress(len(done), total)
        return done
    size = max(1, min(8, total // (workers * 4)))
    chunks = [cases[i:i + size] for i in range(0, total, size)]
    try:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_run_chunk, ch, trials) for ch in chunks]
            for fut in as_completed(futures):
                if cancelled and cancelled():
                    for f in futures:
                        f.cancel()
                    break
                done.extend(fut.result())
                if progress:
                    progress(len(done), total)
    except (OSError, RuntimeError, ImportError):      # no multiprocessing available: run here
        if done:
            raise
        return run_sweep(cases, trials, 1, progress, cancelled, engine)
    done.sort(key=lambda r: r.id)
    return done


def to_csv(records: list[TestRecord], path) -> None:
    import csv
    rows = [{k: v for k, v in r.as_dict().items() if k not in ("wounds_dist", "kills_dist")} for r in records]
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

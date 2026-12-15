"""Sweep: every selected attacker x every selected defender x each phase x each attacker test
x each defender test, each a UWUr duel. No UI, so it can run in worker processes: each has an engine of
its own (UWUr's database loads once per process).

Tests of the same attacker/defender/phase share a random seed ("common random numbers"),
so differences between tests aren't drowned in dice noise.
"""
from __future__ import annotations

import os
import zlib
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from typing import Callable

from command_center.analysis.plan import PHASE_LABEL, TestPackage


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

    def as_dict(self) -> dict:
        return asdict(self)


def build_cases(attackers: list[AttackerSpec], defenders: list[DefenderSpec]) -> list[TestCase]:
    cases: list[TestCase] = []
    for a in attackers:
        for d in defenders:
            for phase, tests in a.tests.items():
                weapons = a.weapons.get(phase) or []
                if not weapons:
                    continue                 # nothing fires in this phase
                seed = zlib.crc32(f"{a.name}|{d.name}|{phase}".encode())
                # what a phase doesn't offer is left out of its tests, which can make two tests the same
                att = {t.key(): t for t in tests}
                dfn = {t.key(): t for t in d.tests.get(phase, [])}
                for at in att.values():
                    for dt in dfn.values():
                        cases.append(TestCase(len(cases), a.name, d.name, phase, at, dt, a.points, d.points,
                                              a.side, d.side, weapons, seed, a.helpers, d.helpers))
    return cases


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
    from uwur.api import Conditions, Side, Support, UnitSpec
    engine = engine or _engine()
    base = dict(id=case.id, attacker=case.attacker, defender=case.defender, phase=PHASE_LABEL[case.phase],
                att_test=case.att_test.label(), def_test=case.def_test.label(), att_points=case.att_points,
                def_points=case.def_points)
    try:
        att, dfn = Side.from_dict(case.att_side), Side.from_dict(case.def_side)
        for side, test, helpers in ((att, case.att_test, case.att_helpers), (dfn, case.def_test, case.def_helpers)):
            side.stratagems = list(test.stratagems)
            side.activated = list(test.rules)
            side.selections = {**side.selections, **test.choices}
            side.support = [Support(UnitSpec.from_dict(helpers[u])) for u in test.support if u in helpers]
        cond = Conditions(phase=case.phase, distance=case.att_test.distance,
                          flags=sorted(set(case.att_test.flags) | set(case.def_test.flags)))
        r = engine.duel(att, dfn, cond, weapons=case.weapons, trials=trials, seed=case.seed)
        models, wounds = r.defender["models"], r.defender["wounds"]
        if not r.sim:                       # nothing could attack it (out of range, not visible)
            r.sim = {"wounds_dist": [1.0], "kills_dist": [1.0], "p_wipe": 0.0}
    except Exception as e:  # noqa: BLE001 - one bad test must not stop the sweep
        return TestRecord(**base, models=0, wounds=0, dmg_mean=0, dmg_sd=0, dmg_p5=0, dmg_p95=0, slain_mean=0,
                          slain_p5=0, slain_p95=0, p_wipe=0, frac_wounds=0, pts_removed=0, pts_per_100=0, error=str(e))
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
    rows = [r.as_dict() for r in records]
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

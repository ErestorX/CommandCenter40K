"""The army plan (analysis/planner.py): a turn's targets and stratagems, the opponent's answer, the units' values,
and a whole plan played by UWUr."""
import unittest
from types import SimpleNamespace

import numpy as np
from uwur.api import Engine, Side

from command_center.analysis.plan import CHARGED, FIGHT, IN_COVER, SHOOTING, TestPackage, UnitPlan, active_weapons
from command_center.analysis.planner import (OURS, THEIRS, Dist, Option, PlanInputs, Planner, Settings, Target,
                                             TurnSolver, profile_label, unit_values)
from command_center.analysis.sweep import TWIN, AttackerSpec, DefenderSpec, build_cases, run_sweep

ENGINE = Engine()
MARINES = Side.of("space_marines/_space_marines", "Intercessor Squad", counts={"Intercessor": 9})
BOYZ = Side.of("orks", "Boyz", counts={"Boy": 18, "Nob": 1})


def wounds(*p) -> Dist:
    """An attack on a single model: P(0, 1, 2... wounds)."""
    return Dist(np.array(p, dtype=float), np.array([1.0]))


class Options:
    """Options made by hand: option(attacker, phase, target, dist, strats=(), defended={response: dist})."""

    def __init__(self):
        self.n = 0
        self.slots = {}

    def add(self, a, ph, d, dist, strats=(), defended=None):
        self.n += 1
        dists = {(): dist, **(defended or {})}
        o = Option(self.n, a, ph, d, tuple(strats), len(strats), dists, {k: ("", "") for k in dists})
        self.slots.setdefault((a, ph), []).append(o)
        return o


def solver(opts, targets, budget=0, enemy_budget=0, respond=False):
    return TurnSolver(opts.slots, targets, 0.5, budget, enemy_budget, {}, True, respond)


def single(name, value=100.0, w=4, defences=None):
    return Target(name, value, 1.0, w, 1, defences or {})


class TurnTest(unittest.TestCase):
    def test_attacks_on_a_unit_add_up(self):
        t = single("T", w=2)
        half = wounds(0.5, 0, 0.5)                                  # a 50% chance to kill it
        self.assertEqual(t.outcome([half]), (0.5, 0.5))
        share, p = t.outcome([half, half])                         # wounds carried over: 75%, not 100%
        self.assertAlmostEqual(p, 0.75)
        self.assertAlmostEqual(share, 0.75)
        boyz = Target("Boyz", 100, 1.0, 10, 10)                     # several models: their models slain
        five = Dist(np.array([1.0]), np.array([0, 0, 0, 0, 0, 1.0]))
        self.assertEqual(boyz.outcome([five, five]), (1.0, 1.0))
        self.assertEqual(Dist.mix([(0.5, half), (0.5, Dist(np.array([1.0]), np.array([1.0])))]).wounds.tolist(),
                         [0.75, 0, 0.25])

    def test_a_stratagem_once_per_phase_within_the_cp(self):
        o = Options()
        two, four = wounds(0, 0, 1.0), wounds(0, 0, 0, 0, 1.0)
        for a in ("A", "B"):
            for d in ("T1", "T2"):
                o.add(a, SHOOTING, d, two)
                o.add(a, SHOOTING, d, four, ["Fury"])             # twice the wounds with the stratagem
        targets = {d: single(d, w=8) for d in ("T1", "T2")}
        choice, _, _ = solver(o, targets, budget=2).solve()
        self.assertEqual(sorted(c.target for c in choice.values()), ["T1", "T2"])     # both covered
        self.assertEqual(sum(bool(c.strats) for c in choice.values()), 1)            # once in the phase
        o.add("A", FIGHT, "T1", two)
        o.add("A", FIGHT, "T1", four, ["Fury"])
        choice, _, _ = solver(o, targets, budget=2).solve()
        self.assertEqual(sum(bool(c.strats) for c in choice.values()), 2)            # and once in the other
        choice, _, _ = solver(o, targets, budget=1).solve()
        self.assertEqual(sum(c.cp for c in choice.values()), 1)                      # within the CP

    def test_a_buff_goes_where_it_changes_the_outcome(self):
        o = Options()
        kill, half = wounds(0, 0, 0, 0, 1.0), wounds(0, 0, 1.0)
        o.add("Strong", SHOOTING, "T1", kill)
        o.add("Strong", SHOOTING, "T1", kill, ["Fury"])          # already kills it: nothing to gain
        o.add("Weak", SHOOTING, "T2", half)
        o.add("Weak", SHOOTING, "T2", kill, ["Fury"])
        choice, _, _ = solver(o, {d: single(d) for d in ("T1", "T2")}, budget=1).solve()
        self.assertEqual(choice["Weak", SHOOTING].strats, ("Fury",))
        self.assertEqual(choice["Strong", SHOOTING].strats, ())

    def test_the_opponent_answers_once_per_phase_within_his_cp(self):
        o = Options()
        kill, half = wounds(0, 0, 0, 0, 1.0), wounds(0, 0, 1.0)
        o.add("A", SHOOTING, "Big", kill, defended={("Armour",): half})
        o.add("B", SHOOTING, "Small", kill, defended={("Armour",): half})
        targets = {"Big": single("Big", 300, defences={SHOOTING: {("Armour",)}}),
                   "Small": single("Small", 100, defences={SHOOTING: {("Armour",)}})}
        s = solver(o, targets, enemy_budget=2, respond=True)
        choice, resp, spent = s.solve()
        self.assertEqual(resp, {("Big", SHOOTING): ("Armour",)})            # once in the phase: on the big one
        self.assertEqual(spent, 1)
        self.assertAlmostEqual(s.value_of(choice), 300 * 0.25 + 100)        # half its wounds, no kill: 0.25
        s = solver(o, targets, enemy_budget=0, respond=True)
        self.assertEqual(s.solve()[1], {})                                   # no CP: no answer

    def test_every_target_first(self):
        o = Options()
        o.add("A", SHOOTING, "Rich", wounds(0, 0, 0, 0, 1.0))
        o.add("A", SHOOTING, "Poor", wounds(0, 0, 0, 0, 1.0))
        o.add("B", SHOOTING, "Rich", wounds(0, 0, 0, 0, 1.0))
        o.add("B", SHOOTING, "Poor", wounds(0, 1.0))
        targets = {"Rich": single("Rich", 500), "Poor": single("Poor", 10)}
        choice, _, _ = solver(o, targets).solve()
        self.assertEqual({c.target for c in choice.values()}, {"Rich", "Poor"})
        self.assertEqual(choice["A", SHOOTING].target, "Poor")              # the one that can kill it goes


class ValuesTest(unittest.TestCase):
    def test_values_from_both_armies_threat(self):
        mine, his = {"a": 100.0, "b": 100.0}, {"x": 100.0, "y": 300.0}
        a = {("a", "x"): 1.0, ("b", "y"): 1.0}                  # a kills x, b kills y
        b = {("x", "a"): 1.0}                                   # only x hurts us
        m, h = unit_values(mine, his, a, b, mu=1.0)
        self.assertEqual((m, h), (mine, his))                   # points only
        m, h = unit_values(mine, his, a, b, mu=0.0)
        self.assertAlmostEqual(sum(m.values()), 200)
        self.assertAlmostEqual(sum(h.values()), 400)
        self.assertGreater(h["x"], h["y"])                       # the one hurting us matters, whatever its points
        self.assertGreater(m["a"], m["b"])                       # and so does the unit that kills it
        m, h = unit_values(mine, his, a, b, mu=0.5)
        self.assertTrue(100 < h["x"] < 400 and m["a"] > m["b"])

    def test_settings_and_profiles(self):
        s = Settings(mu=0.2, cp_start=6)
        self.assertEqual(Settings.from_dict({**s.to_dict(), "old": 1}), s)
        self.assertEqual(s.cp_net, 2)
        body = SimpleNamespace(T=10, Sv=3, InSv=5, W=12)
        p = SimpleNamespace(bodies=[body], best={"feel_no_pain": 6}, keywords=["Vehicle", "Imperium"], defences={})
        self.assertEqual(profile_label(p), "T9–11 · 3+/5++ · W10+ · Vehicle · FNP 6+")


class PlannerTest(unittest.TestCase):
    """Intercessors against Boyz, and the Boyz back: a whole plan, played by UWUr."""

    @classmethod
    def setUpClass(cls):
        att = AttackerSpec("Intercessors", 160, MARINES.to_dict(),
                           {SHOOTING: ["Bolt Rifle:Focused Fire"], FIGHT: ["Close Combat Weapon"]},
                           {SHOOTING: [TestPackage(), TestPackage(stratagems=["Command Re-Roll"])],
                            FIGHT: [TestPackage(flags=[CHARGED])]})
        dfn = DefenderSpec("Boyz", 170, BOYZ.to_dict(), {ph: [TestPackage(), TestPackage(flags=[IN_COVER])]
                                                         for ph in (SHOOTING, FIGHT)})
        weapons = {ph: active_weapons(ENGINE.weapons(BOYZ, ph), UnitPlan(), ph) for ph in (SHOOTING, FIGHT)}
        r_att = AttackerSpec("Boyz", 170, BOYZ.to_dict(), weapons,
                             {SHOOTING: [TestPackage()], FIGHT: [TestPackage(flags=[CHARGED])]})
        r_dfn = DefenderSpec("Intercessors", 160, MARINES.to_dict(), {ph: [TestPackage()] for ph in (SHOOTING, FIGHT)})
        cls.cases = build_cases([att], [dfn])
        cls.records = run_sweep(cls.cases, 400, 1, engine=ENGINE)
        cls.inputs = PlanInputs(cls.cases, [r_att], [r_dfn], {"Intercessors": 160}, {"Boyz": 170},
                                {"Boyz": BOYZ.to_dict()}, {"Command Re-Roll": 1}, {}, trials=400)
        cls.steps = []
        cls.cache = {}
        cls.plan = cls.make(Settings())

    @classmethod
    def make(cls, settings):
        return Planner(cls.inputs, cls.records, settings, lambda cs: run_sweep(cs, 400, 1, engine=ENGINE),
                       lambda d, a, n, seed: ENGINE.sequence(d, a, n, seed),
                       lambda side: ENGINE.profile(Side.from_dict(side)), progress=cls.steps.append,
                       cache=cls.cache).run()

    def test_the_variants_a_plan_needs(self):
        kinds = {(c.phase, c.att_kind) for c in self.cases}
        self.assertIn((FIGHT, TWIN), kinds)                      # charged, and its twin that didn't
        self.assertFalse(any(r.error for r in self.records), [r.error for r in self.records if r.error])
        self.assertTrue(all(r.wounds_dist and r.kills_dist for r in self.records))

    def test_four_turns(self):
        plan = self.plan
        self.assertEqual([(t.side, t.round) for t in plan.turns],
                         [(OURS, 1), (THEIRS, 1), (OURS, 2), (THEIRS, 2)])
        first = plan.turns[0]
        self.assertEqual({o.target for o in first.choice.values() if o}, {"Boyz"})
        self.assertLessEqual(first.cp, 4)
        self.assertIn("Boyz", first.results)                     # played by UWUr's sequences
        self.assertFalse(first.results["Boyz"].get("estimate"))
        self.assertEqual(plan.errors, [])
        self.assertIn("Round 2: your units into theirs", " ".join(self.steps))

    def test_report(self):
        rep = self.plan.report
        boyz = rep["units"][0]
        self.assertEqual(boyz["unit"], "Boyz")
        self.assertIn(boyz["status"], ("Answered", "Under-answered", "Buff-dependent", "Fragile", "Overcommitted",
                                       "Unanswered"))
        self.assertEqual(len(boyz["gone"]), 2)
        self.assertLessEqual(boyz["gone"][0], boyz["gone"][1])   # gone by the end of round 1, then of round 2
        self.assertIn("T4–5", boyz["profile"])
        self.assertEqual(rep["mine"][0]["unit"], "Intercessors")
        self.assertAlmostEqual(sum(self.plan.values_his.values()), 170)

    def test_planning_again_reuses_the_tests(self):
        n = len(self.cache)
        again = self.make(Settings())
        self.assertEqual(len(self.cache), n)                     # the same plan: no test run twice
        self.assertEqual([t.value for t in again.turns], [t.value for t in self.plan.turns])
        plan = self.make(Settings(cp_start=0, cp_gain=0))
        self.assertEqual([t.cp for t in plan.turns if t.side == OURS], [0, 0])     # no CP: no stratagem


if __name__ == "__main__":
    unittest.main()

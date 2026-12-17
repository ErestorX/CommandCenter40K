"""The army plan (analysis/planner.py): a swing's targets and stratagems, the defender's answer, the units' values,
and a whole plan (both swings) played by UWUr."""
import unittest
from types import SimpleNamespace

import numpy as np
from uwur.api import Engine, Side

from command_center.analysis.plan import (CHARGED, FIGHT, IN_COVER, SHOOTING, THEIRS, YOURS, TestPackage, UnitPlan,
                                          active_weapons)
from command_center.analysis.planner import (Dist, Option, PlanInputs, Planner, Settings, Target, TurnSolver, chargers,
                                             profile_label, unit_values)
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


def solver(opts, targets, budget=0, enemy_budget=0, respond=False, uses=2):
    return TurnSolver(opts.slots, targets, 0.5, budget, enemy_budget, {}, True, respond, uses)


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

    def test_a_stratagem_at_most_twice_within_the_cp(self):
        o = Options()
        two, four = wounds(0, 0, 1.0), wounds(0, 0, 0, 0, 1.0)
        for a in ("A", "B", "C"):
            for d in ("T1", "T2", "T3"):
                o.add(a, SHOOTING, d, two)
                o.add(a, SHOOTING, d, four, ["Fury"])             # twice the wounds with the stratagem
        targets = {d: single(d, w=8) for d in ("T1", "T2", "T3")}
        choice, _, _ = solver(o, targets, budget=3).solve()
        self.assertEqual(sorted(c.target for c in choice.values()), ["T1", "T2", "T3"])     # all covered
        self.assertEqual(sum(bool(c.strats) for c in choice.values()), 2)            # twice at most
        choice, _, _ = solver(o, targets, budget=3, uses=1).solve()
        self.assertEqual(sum(bool(c.strats) for c in choice.values()), 1)
        choice, _, _ = solver(o, targets, budget=1).solve()
        self.assertEqual(sum(c.cp for c in choice.values()), 1)                      # within the CP
        s = TurnSolver(o.slots, targets, 0.5, 3, 0, {}, True, False, 2, limit={"Fury": 1})   # one use left (2nd swing)
        self.assertEqual(sum(bool(c.strats) for c in s.solve()[0].values()), 1)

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

    def test_the_defender_answers_where_it_hurts_most(self):
        o = Options()
        kill, half = wounds(0, 0, 0, 0, 1.0), wounds(0, 0, 1.0)
        for a, d in (("A", "Big"), ("B", "Small"), ("C", "Mid")):
            o.add(a, SHOOTING, d, kill, defended={("Armour",): half})
        targets = {d: single(d, v, defences={SHOOTING: {("Armour",)}}) for d, v in (("Big", 300), ("Small", 100),
                                                                                     ("Mid", 200))}
        s = solver(o, targets, enemy_budget=3, respond=True)
        choice, resp, spent = s.solve()
        self.assertEqual(resp, {("Big", SHOOTING): (("Armour",), None), ("Mid", SHOOTING): (("Armour",), None)})
        self.assertEqual(spent, 2)
        self.assertAlmostEqual(s.value_of(choice), (300 + 200) * 0.25 + 100)   # half their wounds, no kill: 0.25
        s = solver(o, targets, enemy_budget=1, respond=True)
        self.assertEqual(s.solve()[1], {("Big", SHOOTING): (("Armour",), None)})   # one CP: on the most valuable
        s = solver(o, targets, enemy_budget=0, respond=True)
        self.assertEqual(s.solve()[1], {})                                       # no CP: no answer

    def test_a_lasting_stratagem_is_one_use_for_a_unit(self):
        o = Options()
        two, four = wounds(0, 0, 1.0), wounds(0, 0, 0, 0, 1.0)
        for ph, d in ((SHOOTING, "T1"), (FIGHT, "T2")):
            o.add("A", ph, d, two)
            o.add("A", ph, d, four, ["Grace"])                   # the same stratagem in both phases
        targets = {d: single(d, w=8) for d in ("T1", "T2")}
        s = TurnSolver(o.slots, targets, 0.5, 1, 0, {}, True, False, 1, {"Grace": 1}, lasting={"Grace"})
        choice, _, _ = s.solve()
        self.assertEqual([c.strats for c in choice.values()], [("Grace",), ("Grace",)])   # one CP, one use
        self.assertEqual(s.spend(choice)[0], 1)
        s = TurnSolver(o.slots, targets, 0.5, 1, 0, {}, True, False, 1, {"Grace": 1})     # lasting one phase only
        self.assertEqual(sum(bool(c.strats) for c in s.solve()[0].values()), 1)

    def test_an_answer_for_one_attacker(self):
        o = Options()
        kill, half = wounds(0, 0, 0, 0, 1.0), wounds(0, 0, 1.0)
        o.add("A", SHOOTING, "Big", kill, defended={("Armour",): half})
        o.add("B", SHOOTING, "Big", wounds(0, 0, 0, 1.0), defended={("Armour",): half})
        targets = {"Big": single("Big", 300, w=8, defences={SHOOTING: {("Armour",)}})}
        s = TurnSolver(o.slots, targets, 0.5, 0, 1, {}, True, True, 2, enemy_one_attack={"Armour"})
        choice, resp, _ = s.solve()
        self.assertEqual(resp, {("Big", SHOOTING): (("Armour",), "A")})      # against the one it saves most from
        both = TurnSolver(o.slots, targets, 0.5, 0, 1, {}, True, True, 2).solve()[1]
        self.assertEqual(both, {("Big", SHOOTING): (("Armour",), None)})     # a phase-long answer: every attacker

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


    def test_only_units_better_in_melee_charge(self):
        o = Options()
        o.add("Gunline", SHOOTING, "T", wounds(0, 0, 0, 1.0))
        o.add("Gunline", FIGHT, "T", wounds(0, 1.0))
        o.add("Brawlers", SHOOTING, "T", wounds(0, 1.0))
        o.add("Brawlers", FIGHT, "T", wounds(0, 0, 0, 1.0))
        o.add("Beasts", FIGHT, "T", wounds(0, 1.0))                        # no guns: they charge
        self.assertEqual(chargers(o.slots, {"T": single("T")}, 0.5), {"Brawlers", "Beasts"})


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
        s = Settings(mu=0.2)
        self.assertEqual(Settings.from_dict({**s.to_dict(), "first": "theirs"}), s)      # old settings: dropped
        self.assertEqual((s.cp_attack, s.cp_defend, s.uses), (3, 3, 2))
        body = SimpleNamespace(T=10, Sv=3, InSv=5, W=12)
        p = SimpleNamespace(bodies=[body], best={"feel_no_pain": 6}, keywords=["Vehicle", "Imperium"], defences={})
        self.assertEqual(profile_label(p), "T9–11 · 3+/5++ · W10+ · Vehicle · FNP 6+")


class PlannerTest(unittest.TestCase):
    """Intercessors against Boyz, and the Boyz back, with nothing selected (his swing not set): a whole plan."""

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
        cls.cases = build_cases([att], [dfn], YOURS)
        cls.cases += build_cases([r_att], [r_dfn], THEIRS, len(cls.cases))
        cls.records = run_sweep(cls.cases, 400, 1, engine=ENGINE)
        cls.inputs = PlanInputs(cls.cases, {"Intercessors": 160}, {"Boyz": 170}, {"Intercessors": MARINES.to_dict()},
                                {"Boyz": BOYZ.to_dict()}, {"Command Re-Roll": 1}, {}, theirs_default=True, trials=400)
        cls.steps = []
        cls.plan = cls.make(Settings())

    @classmethod
    def make(cls, settings):
        return Planner(cls.inputs, cls.records, settings, lambda d, a, n, seed: ENGINE.sequence(d, a, n, seed),
                       lambda side: ENGINE.profile(Side.from_dict(side)), progress=cls.steps.append).run()

    def test_the_variants_a_plan_needs(self):
        kinds = {(c.phase, c.att_kind) for c in self.cases}
        self.assertIn((FIGHT, TWIN), kinds)                      # charged, and its twin that didn't
        self.assertFalse(any(r.error for r in self.records), [r.error for r in self.records if r.error])
        self.assertTrue(all(r.wounds_dist and r.kills_dist for r in self.records))
        self.assertEqual({r.direction for r in self.records}, {YOURS, THEIRS})
        self.assertEqual(len({r.id for r in self.records}), len(self.records))     # one run, both swings

    def test_two_swings_a_side(self):
        plan = self.plan
        (yours, again), (theirs, back) = plan.swings[YOURS], plan.swings[THEIRS]
        self.assertEqual({o.target for o in yours.choice.values() if o}, {"Boyz"})
        self.assertEqual({o.target for o in theirs.choice.values() if o}, {"Intercessors"})
        self.assertLessEqual(yours.cp + again.cp, 4)                         # 3 CP, and 1 for the 2nd swing
        self.assertIn("Boyz", yours.results)                                # played by UWUr's sequences
        self.assertFalse(yours.results["Boyz"].get("estimate"))
        self.assertIn("Intercessors", theirs.results)
        self.assertEqual(plan.errors, [])
        self.assertIn("Their swings: the 2nd, played by UWUr", self.steps)
        charges = {ph for (_, ph), o in theirs.choice.items() if o}
        self.assertEqual(FIGHT in charges, plan.report[THEIRS]["attackers"][0]["charges"])   # Boyz if better in melee
        # the 2nd swing: at what the 1st left of the Boyz, from their most likely state
        boyz = again.targets.get("Boyz")
        if boyz:                                                            # unless the 1st surely destroyed them
            r = yours.results["Boyz"]
            self.assertAlmostEqual(boyz.alive, 1 - r["p"])
            self.assertLess(boyz.models, 19)                                 # some slain
            self.assertTrue(yours.states["Boyz"]["lost"])
        rep = plan.report[YOURS]
        self.assertAlmostEqual(rep["removed"], rep["swings"][0]["removed"] + 2 / 3 * rep["swings"][1]["removed"])

    def test_cp_and_uses_over_both_swings(self):
        plan = self.make(Settings(cp_attack=0, uses=1))                     # 1 CP in all: the 2nd swing's
        swings = plan.swings[YOURS]
        self.assertLessEqual(sum(sw.cp for sw in swings), 1)
        for sw in swings:                                                    # at most `uses` in a swing
            bought = [x for o in sw.choice.values() if o for x in o.strats]
            self.assertLessEqual(bought.count("Command Re-Roll"), 1)

    def test_report(self):
        rep = self.plan.report
        boyz = rep[YOURS]["targets"][0]
        self.assertEqual(boyz["unit"], "Boyz")
        r1 = self.plan.swings[YOURS][0].results["Boyz"]
        self.assertGreaterEqual(boyz["p"], r1["p"])                         # the 2nd swing adds to the 1st
        self.assertIn(boyz["status"], ("Answered", "Under-answered", "Buff-dependent", "Fragile", "Overcommitted",
                                       "Unanswered"))
        self.assertTrue(0 <= boyz["p"] <= 1 and 0 < boyz["share"] <= 1)
        self.assertIn("T4–5", boyz["profile"])
        self.assertEqual(rep[YOURS]["attackers"][0]["unit"], "Intercessors")
        self.assertEqual(rep[THEIRS]["targets"][0]["unit"], "Intercessors")   # his swing: ours hit
        self.assertEqual(rep[THEIRS]["targets"][0]["points"], 160)
        self.assertAlmostEqual(sum(self.plan.values_his.values()), 170)

    def test_no_cp_no_stratagem(self):
        plan = self.make(Settings(cp_attack=-1, cp_defend=-1))             # the 2nd swing's CP gone too
        self.assertEqual([sw.cp for side in (YOURS, THEIRS) for sw in plan.swings[side]], [0, 0, 0, 0])
        self.assertEqual(plan.swings[YOURS][0].response, {})


if __name__ == "__main__":
    unittest.main()

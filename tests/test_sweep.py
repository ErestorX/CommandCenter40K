"""Engagement Optimizer: tests (selections among UWUr's options), sweep execution with UWUr's duels, and
result aggregation."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from uwur.api import Engine, Side, SituationOptions, UnitSpec

from command_center.analysis.plan import (ATTACKER, DEFENDER, FIGHT, NOTHING, SHOOTING, PlanStore, TestPackage, UnitPlan,
                                          active_weapons, offered_keys, test_count, weapon_key)
from command_center.analysis.results import ResultSet
from command_center.analysis.sweep import AttackerSpec, DefenderSpec, TestRecord, build_cases, run_sweep

ENGINE = Engine()
MARINES = Side.of("space_marines/_space_marines", "Intercessor Squad", counts={"Intercessor": 9})
BOYZ = Side.of("orks", "Boyz", counts={"Boy": 18, "Nob": 1})
NOTHING_SET = TestPackage()
COVER = TestPackage(flags=["target.in_cover"])


def attacker(tests: dict, weapons=None):
    return AttackerSpec("Intercessors", 160, MARINES.to_dict(),
                        weapons or {SHOOTING: ["Bolt Rifle:Focused Fire"], FIGHT: ["Close Combat Weapon"]}, tests)


def defender(tests: list):
    return DefenderSpec("Boyz", 170, BOYZ.to_dict(), {SHOOTING: list(tests), FIGHT: list(tests)})


class TestPackageTest(unittest.TestCase):
    def test_a_test_is_what_it_selects_whatever_the_order(self):
        a = TestPackage(["attacker.charged", "target.on_objective"], stratagems=["Command Re-Roll"])
        b = TestPackage(["target.on_objective", "attacker.charged"], stratagems=["Command Re-Roll"])
        self.assertTrue(a.same_as(b))
        self.assertFalse(a.same_as(TestPackage(["attacker.charged"])))
        self.assertTrue(TestPackage().empty)
        self.assertFalse(TestPackage(distance=12).empty)

    def test_label(self):
        t = TestPackage(["attacker.remained_stationary"], ["Force Dome"], ["Command Re-Roll"],
                        {"Combat Doctrines": "devastator", "Voice of Command": ["take_aim", "first_rank"]}, 12.0)
        self.assertEqual(t.label(), 'Remained stationary, Force Dome, Command Re-Roll, Combat Doctrines: Devastator, '
                                    'Voice of Command: Take aim, First rank, at 12"')
        self.assertEqual(TestPackage().label(), NOTHING)
        t = TestPackage(["target.scanned"], support=["Incursor Squad"])
        self.assertEqual(t.label(), "with Incursor Squad, Scanned")
        self.assertFalse(t.same_as(TestPackage(["target.scanned"])))

    def test_what_a_phase_does_not_offer_is_left_out(self):
        t = TestPackage(["attacker.remained_stationary", "attacker.charged"], ["Force Dome"], ["Fire Overwatch"],
                        {"Combat Doctrines": "devastator"}, 12.0, [SHOOTING, FIGHT])
        fight = t.within({"flag:attacker.charged", "rule:Force Dome", "choice:Combat Doctrines"})
        self.assertEqual((fight.flags, fight.rules, fight.stratagems), (["attacker.charged"], ["Force Dome"], []))
        self.assertEqual((fight.choices, fight.distance), ({"Combat Doctrines": "devastator"}, 12.0))
        kept = TestPackage(support=["Incursor Squad", "Gone"]).within({"support:Incursor Squad"})
        self.assertEqual(kept.support, ["Incursor Squad"])

    def test_offered_keys(self):
        opts = SituationOptions(flags={"attacker.charged": [], "target.in_cover": []},
                                optional={"attacker": ["Force Dome"], "defender": []},
                                stratagems={"attacker": ["Command Re-Roll"], "defender": ["Go to Ground"]})
        self.assertEqual(offered_keys(opts, ATTACKER), {"flag:attacker.charged", "rule:Force Dome", "strat:Command Re-Roll"})
        self.assertEqual(offered_keys(opts, DEFENDER), {"flag:target.in_cover", "strat:Go to Ground"})
        self.assertEqual(offered_keys(None, ATTACKER), set())

    def test_a_state_only_a_supporting_unit_tests_is_its_sides(self):
        opts = SituationOptions(flags={"target.scanned": ["Divinator-class Auspexes (Incursor Squad)"],
                                       "target.in_cover": []})
        self.assertEqual(offered_keys(opts, ATTACKER, ["Incursor Squad"], ["Incursor Squad"]),
                         {"flag:target.scanned", "support:Incursor Squad"})
        self.assertEqual(offered_keys(opts, DEFENDER), {"flag:target.in_cover"})
        self.assertEqual(offered_keys(opts, ATTACKER), set())                # no unit lends it: no one's

    def test_weapons_that_fire(self):
        choices = ENGINE.weapons(MARINES, SHOOTING)
        plan = UnitPlan()
        fired = active_weapons(choices, plan, SHOOTING)
        self.assertIn("Bolt Rifle:Focused Fire", fired)                    # UWUr's default profile
        self.assertIn("Bolt Pistol", fired)                                # every weapon: UWUr picks per model
        rifle = next(w for w in choices if w.name == "Bolt Rifle")
        other = next(p for p in rifle.profiles if p != rifle.default)
        plan.weapons[weapon_key(SHOOTING, "Bolt Rifle", rifle.default)] = False
        plan.weapons[weapon_key(SHOOTING, "Bolt Rifle", other)] = True
        self.assertIn(rifle.arg(other), active_weapons(choices, plan, SHOOTING))
        plan.weapons[weapon_key(SHOOTING, "Bolt Rifle", other)] = False
        self.assertFalse(any(w.startswith("Bolt Rifle") for w in active_weapons(choices, plan, SHOOTING)))


class BuildCasesTest(unittest.TestCase):
    def test_every_attacker_test_against_every_defender_test(self):
        a = attacker({SHOOTING: [NOTHING_SET, TestPackage(["attacker.remained_stationary"])],
                      FIGHT: [NOTHING_SET, TestPackage(["attacker.charged"])]})
        cases = build_cases([a], [defender([NOTHING_SET, COVER])])
        self.assertEqual(len(cases), 8)
        self.assertEqual(len({(c.phase, c.att_test.key(), c.def_test.key()) for c in cases}), 8)

    def test_the_same_test_is_run_once(self):
        a = attacker({SHOOTING: [NOTHING_SET, TestPackage(), TestPackage(phases=[SHOOTING])]})
        self.assertEqual(len(build_cases([a], [defender([NOTHING_SET])])), 1)

    def test_phase_without_weapons_is_skipped(self):
        a = attacker({SHOOTING: [NOTHING_SET], FIGHT: [NOTHING_SET]}, {SHOOTING: ["Bolt Rifle:Focused Fire"], FIGHT: []})
        self.assertEqual(len(build_cases([a], [defender([NOTHING_SET])])), 1)

    def test_tests_share_a_seed(self):
        a = attacker({SHOOTING: [NOTHING_SET, TestPackage(["attacker.remained_stationary"])]})
        cases = build_cases([a], [defender([NOTHING_SET, COVER])])
        self.assertEqual(len({c.seed for c in cases}), 1)


class RunSweepTest(unittest.TestCase):
    def test_records_and_ordering(self):
        a = attacker({SHOOTING: [NOTHING_SET]})
        cases = build_cases([a], [defender([NOTHING_SET, COVER])])
        recs = run_sweep(cases, trials=2_000, workers=1, engine=ENGINE)
        self.assertEqual([r.id for r in recs], [c.id for c in cases])
        self.assertFalse(any(r.error for r in recs), [r.error for r in recs])
        by = {r.def_test: r for r in recs}
        self.assertEqual((by[NOTHING].models, by[NOTHING].wounds), (19, 21))       # 18 Boyz and a Nob (3 W)
        self.assertLess(by["In cover"].dmg_mean, by[NOTHING].dmg_mean)
        self.assertLessEqual(by[NOTHING].dmg_p5, by[NOTHING].dmg_mean)
        self.assertLessEqual(by[NOTHING].dmg_mean, by[NOTHING].dmg_p95)
        r = recs[0]
        self.assertEqual((r.phase, r.att_points, r.def_points), ("Shooting", 160, 170))
        self.assertAlmostEqual(r.pts_removed, 170 * r.slain_mean / 19)
        self.assertAlmostEqual(r.pts_per_100, 100 * r.pts_removed / 160)

    def test_a_test_reaches_the_duel(self):
        a = attacker({SHOOTING: [NOTHING_SET, TestPackage(distance=40.0)]})
        recs = run_sweep(build_cases([a], [defender([NOTHING_SET])]), trials=500, workers=1, engine=ENGINE)
        by = {r.att_test: r for r in recs}
        self.assertEqual(by['at 40"'].dmg_mean, 0)                         # out of the Bolt Rifles' range
        self.assertGreater(by[NOTHING].dmg_mean, 0)
        self.assertEqual(by['at 40"'].error, "")

    def test_supporting_units_reach_the_duel(self):
        tests = [TestPackage(["target.scanned"]), TestPackage(["target.scanned"], support=["Incursors"])]
        a = attacker({SHOOTING: tests})
        a.helpers = {"Incursors": UnitSpec("Incursor Squad").to_dict()}
        recs = run_sweep(build_cases([a], [defender([NOTHING_SET])]), trials=4_000, workers=1, engine=ENGINE)
        self.assertFalse(any(r.error for r in recs), [r.error for r in recs])
        by = {r.att_test: r.dmg_mean for r in recs}
        self.assertGreater(by["with Incursors, Scanned"], by["Scanned"])     # its Auspexes: re-roll hit rolls of 1

    def test_a_failed_test_is_reported(self):
        a = attacker({SHOOTING: [NOTHING_SET]})
        a.side = Side.of("orks", "No Such Datasheet").to_dict()
        recs = run_sweep(build_cases([a], [defender([NOTHING_SET])]), trials=200, workers=1, engine=ENGINE)
        self.assertTrue(recs[0].error)

    def test_process_pool_matches_sequential(self):
        a = attacker({SHOOTING: [NOTHING_SET], FIGHT: [NOTHING_SET]})
        cases = build_cases([a], [defender([NOTHING_SET, COVER, TestPackage(["target.on_objective"])])] * 3)
        seq = run_sweep(cases, trials=300, workers=1, engine=ENGINE)
        par = run_sweep(cases, trials=300, workers=2)
        self.assertEqual([r.dmg_mean for r in seq], [r.dmg_mean for r in par])

    def test_cancel(self):
        a = attacker({SHOOTING: [NOTHING_SET]})
        cases = build_cases([a], [defender([NOTHING_SET, COVER])])
        self.assertLess(len(run_sweep(cases, trials=200, workers=1, cancelled=lambda: True, engine=ENGINE)), len(cases))


class PlanStoreTest(unittest.TestCase):
    army = SimpleNamespace(path=Path("lists/Mine.json"))
    label = "Intercessors #2"

    def test_ticking_adds_a_baseline_and_unticking_deletes_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = PlanStore(Path(tmp) / "plans.json").get(self.army, ATTACKER, self.label)
            p.set_included(True, ATTACKER)
            self.assertEqual([(t.empty, t.phases) for t in p.tests], [(True, [SHOOTING, FIGHT])])
            self.assertTrue(p.add_test(TestPackage(["attacker.charged", "target.on_objective"], phases=[FIGHT])))
            self.assertFalse(p.add_test(TestPackage(["target.on_objective", "attacker.charged"], phases=[FIGHT])))
            self.assertEqual(test_count(ATTACKER, p), 3)                                # 2 + 1 phases
            p.set_included(False, ATTACKER)
            self.assertEqual(p.tests, [])
            p.set_included(True, ATTACKER)
            self.assertEqual(len(p.tests), 1)

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plans.json"
            s = PlanStore(path)
            p = s.get(self.army, ATTACKER, self.label)
            p.set_included(True, ATTACKER)
            test = TestPackage(["attacker.charged"], ["Force Dome"], ["Command Re-Roll"],
                               {"Combat Doctrines": "assault"}, 9.0, [FIGHT])
            p.add_test(test)
            p.weapons[weapon_key(FIGHT, "Thunder Hammer", "Thunder Hammer")] = False
            d = s.get(self.army, DEFENDER, self.label)
            d.set_included(True, DEFENDER)
            d.add_test(COVER)
            s.save()
            s2 = PlanStore(path)
            p2 = s2.get(self.army, ATTACKER, self.label)
            self.assertTrue(p2.included)
            self.assertTrue(p2.tests[1].same_as(test))
            self.assertEqual(p2.tests[1].phases, [FIGHT])
            self.assertEqual(p2.weapons, {"fight|Thunder Hammer|Thunder Hammer": False})
            self.assertEqual([t.label() for t in s2.get(self.army, DEFENDER, self.label).tests], [NOTHING, "In cover"])
            self.assertFalse(s2.get(self.army, DEFENDER, "Other").included)

    def test_tests_from_before_uwur_are_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plans.json"
            old = {"included": True, "leader": "None", "support": "(list default)", "weapons": {"x|Gun": False},
                   "tests": [{"mods": [], "phases": ["ranged"]}, {"mods": ["hit+1"], "phases": ["ranged"]}]}
            path.write_text(json.dumps({"Mine.json|attacker|Intercessors #2": old}), encoding="utf-8")
            p = PlanStore(path).get(self.army, ATTACKER, self.label)
            self.assertTrue(p.included)
            self.assertEqual([(t.empty, t.phases) for t in p.tests], [(True, [SHOOTING, FIGHT])])   # starts again
            self.assertEqual(p.weapons, {})                                    # nor its weapons

    def test_a_test_read_as_another_is_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plans.json"
            key = PlanStore.key(self.army, ATTACKER, self.label)
            tests = [{"flags": ["attacker.charged"]}, {"flags": ["attacker.charged"], "extra": ["off: hit+1"]}]
            path.write_text(json.dumps({key: {"included": True, "tests": tests}}), encoding="utf-8")
            p = PlanStore(path).get(self.army, ATTACKER, self.label)
            self.assertEqual([t.flags for t in p.tests], [["attacker.charged"]])    # extra effects are no more

    def test_corrupt_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plans.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertFalse(PlanStore(path).get(SimpleNamespace(path=Path("x.json")), ATTACKER, "u").included)


def rec(i, att, dfn, phase, at, dt, dmg):
    return TestRecord(i, att, dfn, phase, at, dt, 100, 100, 5, 10, dmg, 1, dmg - 1, dmg + 1, dmg / 2, 0, 5,
                      0, dmg / 10, dmg * 10, dmg * 10)


class ResultSetTest(unittest.TestCase):
    def setUp(self):
        self.rs = ResultSet([
            rec(0, "A", "X", "Shooting", "No modifiers", "No modifiers", 4),
            rec(1, "A", "X", "Shooting", "No modifiers", "Cover", 2),
            rec(2, "A", "X", "Fight", "No modifiers", "No modifiers", 6),
            rec(3, "A", "X", "Fight", "No modifiers", "Cover", 6),
            rec(4, "B", "X", "Shooting", "No modifiers", "No modifiers", 3),
            rec(5, "B", "X", "Shooting", "No modifiers", "Cover", 3),
            rec(6, "A", "X", "Shooting", "+1 to hit", "No modifiers", 5),
            rec(7, "A", "X", "Shooting", "+1 to hit", "Cover", 3),
        ])

    def test_one_phase_best_test_with_average_defender(self):
        agg = self.rs.pair("A", "X", "dmg_mean", "best", "mean", phase="Shooting")
        self.assertEqual(agg.value, 4)                          # +1 to hit: (5 + 3) / 2
        self.assertEqual(agg.record.att_test, "+1 to hit")      # identifies the winning test

    def test_total_adds_each_phase_best_test(self):
        agg = self.rs.pair("A", "X", "dmg_mean", "best", "mean")
        self.assertEqual(agg.value, 4 + 6)
        self.assertEqual({ph: p.record.att_test for ph, p in agg.parts.items()},
                         {"Shooting": "+1 to hit", "Fight": "No modifiers"})
        self.assertIsNone(agg.record)
        self.assertFalse(agg.exact)
        self.assertEqual(len(agg.records), 6)

    def test_total_of_a_single_phase_is_that_phase(self):
        agg = self.rs.pair("B", "X", "dmg_mean", "best", "mean")
        self.assertEqual((agg.value, agg.record.phase, agg.parts), (3, "Shooting", {}))

    def test_total_is_capped_at_the_whole_unit(self):
        rs = ResultSet([rec(0, "A", "X", "Shooting", "t", "d", 7), rec(1, "A", "X", "Fight", "t", "d", 6)])
        self.assertEqual(rs.pair("A", "X", "dmg_mean", "best", "mean").value, 10)       # 10 wounds
        self.assertEqual(rs.pair("A", "X", "slain_mean", "best", "mean").value, 5)      # 3.5 + 3, 5 models
        self.assertEqual(rs.pair("A", "X", "frac_wounds", "best", "mean").value, 1)

    def test_wipe_chance_is_either_phase(self):
        rs = ResultSet([replace(rec(0, "A", "X", "Shooting", "t", "d", 1), p_wipe=0.5),
                        replace(rec(1, "A", "X", "Fight", "t", "d", 1), p_wipe=0.2)])
        self.assertAlmostEqual(rs.pair("A", "X", "p_wipe", "best", "mean").value, 1 - 0.5 * 0.8)

    def test_defender_best_option(self):
        sc = self.rs.scenarios("A", "X", "dmg_mean", "min")
        self.assertEqual([(ph, a.value) for ph, _, a in sc], [("Fight", 6), ("Shooting", 3), ("Shooting", 2)])
        sc = self.rs.scenarios("A", "X", "dmg_mean", "min", phase="Fight")
        self.assertEqual([(ph, a.value) for ph, _, a in sc], [("Fight", 6)])

    def test_mean_of_tests_is_not_exact(self):
        agg = self.rs.pair("A", "X", "dmg_mean", "mean", "mean", phase="Shooting")
        self.assertAlmostEqual(agg.value, (3 + 4) / 2)
        self.assertFalse(agg.exact)
        self.assertIsNone(agg.record)

    def test_hiding_promotes_next_test(self):
        self.rs.hidden |= {6, 7}
        self.assertEqual(self.rs.pair("A", "X", "dmg_mean", "best", "mean").value, 3 + 6)
        self.rs.hidden |= {2, 3}                                # no Fight left: the total is the Shooting value
        agg = self.rs.pair("A", "X", "dmg_mean", "best", "mean")
        self.assertEqual((agg.record.phase, agg.value), ("Shooting", 3))

    def test_filters_and_matrix(self):
        atts, defs, cells = self.rs.matrix("dmg_mean", "best", "max", phase="Fight")
        self.assertEqual([c[0].value if c[0] else None for c in cells], [6, None])
        self.rs.excluded["phase"].add("Fight")
        atts, defs, cells = self.rs.matrix("dmg_mean", "best", "max")
        self.assertEqual((atts, defs), (["A", "B"], ["X"]))
        self.assertEqual([c[0].value for c in cells], [5, 3])
        self.rs.excluded["attacker"].add("B")
        self.assertEqual(len(self.rs.visible()), 4)



if __name__ == "__main__":
    unittest.main()

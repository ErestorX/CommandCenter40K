"""Split Units: a list's units split in two (here by a Venom) in the Armies Auspex and the Engagement Optimizer,
the Field Holomap following the Optimizer's army plan, and what keeps the choices."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from uwur.api import ArmyList, UnitSpec

from command_center.analysis.army_plans import ArmyPlanStore, PlanEntry, SavedPlan
from command_center.analysis.plan import PlanStore
from command_center.lists.split import from_json, split_list, split_options, split_problem, to_json, valid
from command_center.lists.store import load_list, save_list
from tests.helpers import FIXTURE_ENEMY
from tests.test_ui_windows import fixture_context

WARRIORS = "Kabalite Warriors"


def kabals(folder: Path):
    """Two Kabalite Warriors units and one Venom: the Venom splits one of them."""
    army = ArmyList("drukhari", ["Covenite Coterie"], name="Kabals", force_disposition="Take and Hold", units=[
        UnitSpec(WARRIORS, counts={"Sybarite": 1, WARRIORS: 9}), UnitSpec(WARRIORS), UnitSpec("Venom")])
    return save_list(army, folder / "Kabals.json")


class SplitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from command_center.ui.app import App, application
        from command_center.ui.registry import Selection, discover
        discover()
        cls.qt = application()
        cls.ctx = fixture_context()
        cls.folder = Path(tempfile.mkdtemp())
        cls.ctx._army_plans = ArmyPlanStore(cls.folder / "army_plans.json")
        cls.app = App(cls.ctx)
        cls.app.show()
        cls.army = kabals(cls.folder)
        cls.selection = Selection(cls.army, load_list(FIXTURE_ENEMY))
        cls.engine = cls.ctx.engine

    @classmethod
    def tearDownClass(cls):
        cls.app.close()

    # ---------------- the lists
    def test_split_list(self):
        e, army = self.engine, self.army
        self.assertEqual([(o.unit, o.rule, o.transport) for o in split_options(e, army)],
                         [(0, "Venom", True), (1, "Venom", True)])
        self.assertIs(split_list(e, army, {}), army)                               # no split by default
        shown = split_list(e, army, {0: "Venom"})
        self.assertEqual(shown.labels, [f"{WARRIORS} (1/2)", f"{WARRIORS} (2/2)", WARRIORS, "Venom"])
        self.assertEqual((shown.path, shown.name), (army.path, army.name))         # the same list file
        self.assertEqual(e.validate(shown.spec).points, e.validate(army.spec).points)
        self.assertIn("the list has 1", split_problem(e, army, {0: "Venom", 1: "Venom"}))   # one Venom, one unit
        self.assertIs(split_list(e, army, {0: "Venom", 1: "Venom"}), army)        # can't be made: not split
        self.assertEqual(valid(e, army, {0: "Venom", 2: "Venom", 1: "Combat Squads"}), {0: "Venom"})
        self.assertEqual(from_json(to_json({0: "Venom"})), {0: "Venom"})
        self.assertEqual(from_json("rubbish"), {})

    def test_saved_with_the_tests_and_the_army_plan(self):
        store = PlanStore(self.folder / "plans.json")
        store.get(self.army, "attacker", WARRIORS).included = True
        store.set_splits(self.army, "attacker", {1: "Venom"})
        store.save()
        again = PlanStore(self.folder / "plans.json")
        self.assertEqual(again.splits(self.army, "attacker"), {1: "Venom"})
        self.assertEqual(again.splits(self.army, "defender"), {})
        self.assertTrue(again.get(self.army, "attacker", WARRIORS).included)    # the plans read as before
        again.forget(self.army.path.name)
        self.assertEqual(PlanStore(self.folder / "plans.json").splits(self.army, "attacker"), {})
        plan = SavedPlan("a.json", "b.json", [PlanEntry("A", ["A"])], splits={"attacker": {"0": "Venom"}})
        back = SavedPlan.from_dict(plan.to_dict())
        self.assertEqual((back.splits_of("attacker"), back.splits_of("defender")), ({0: "Venom"}, {}))
        self.assertEqual(SavedPlan.from_dict({"attacker_list": "a", "defender_list": "b"}).splits_of("attacker"), {})

    # ---------------- the dialog
    def test_dialog(self):
        from command_center.ui.split_dialog import SplitDialog
        d = SplitDialog(None, self.engine, self.army, {})
        self.assertEqual(sorted(d.ticks), [0, 1])                                  # one rule each: a tick box
        self.assertIn("Venom (the list has 1: one unit)", d.ticks[0].text())
        self.assertIn(f"{WARRIORS} (2/2): 5 {WARRIORS}", d.ticks[0].toolTip())
        d.ticks[0].setChecked(True)
        self.assertTrue(d.ok.isEnabled())
        d.ticks[1].setChecked(True)
        self.assertFalse(d.ok.isEnabled())                                         # two units, one Venom
        self.assertIn("the list has 1", d.problem.text())
        d.ticks[0].setChecked(False)
        self.assertEqual(d.choices, {1: "Venom"})

    # ---------------- the windows
    def test_auspex(self):
        win = self.app.open_tool("auspex", self.selection)
        self.addCleanup(win.close)
        self.assertEqual(win.left.split_btn.text(), "Split Units")
        self.assertEqual(win.left.army.labels, [WARRIORS + " #1", WARRIORS + " #2", "Venom"])
        win.split_units(win.left, {0: "Venom"})
        self.assertEqual(win.left.army.labels, [f"{WARRIORS} (1/2)", f"{WARRIORS} (2/2)", WARRIORS, "Venom"])
        self.assertEqual(win.left.split_btn.text(), "Split Units (1)")
        self.assertEqual(win.left.units_tree.topLevelItem(1).text(1), "5")       # its 5 models
        self.assertEqual(win.armies[0], self.army)                                 # the list itself unchanged
        win.swap()
        self.assertEqual(win.right.army.labels[0], f"{WARRIORS} (1/2)")           # the split goes with its list
        win.split_units(win.right, {})
        self.assertEqual(len(win.right.army.units), 3)

    def test_optimizer_and_holomap(self):
        from command_center.ui.tools.optimizer.window import OptimizerWindow
        plans = self.folder / "optimizer.json"
        win = OptimizerWindow(self.app, self.selection, PlanStore(plans))
        self.addCleanup(win.close)
        self.assertEqual(len(win.left.army.units), 3)                              # no split by default
        win.split_units(win.left, {1: "Venom"})
        self.assertEqual(win.left.army.labels, [WARRIORS, f"{WARRIORS} (1/2)", f"{WARRIORS} (2/2)", "Venom"])
        self.assertEqual(win.left.split_btn.text(), "Split Units (1)")
        win.left.toggle_unit(2)                                                    # a half has tests of its own
        self.assertTrue(win.left.plan(2).included)
        self.assertIn(f"{WARRIORS} (2/2)", [a.name for a in win.build_specs()[0]])
        win.close()
        again = OptimizerWindow(self.app, self.selection, PlanStore(plans))        # kept with the tests
        self.addCleanup(again.close)
        self.assertEqual(again.splits["attacker"], {1: "Venom"})
        self.assertEqual(len(again.left.army.units), 4)

        holo = self.app.open_tool("holomap", self.selection)                       # no army plan: no split
        self.assertEqual(len(holo.side.rows["attacker"]), 3)
        holo.close()
        self.ctx.army_plans.put(SavedPlan(self.army.path.name, self.selection.defender.path.name,
                                          [PlanEntry(f"{WARRIORS} (1/2)", [f"{WARRIORS} (1/2)"])],
                                          splits={"attacker": to_json({1: "Venom"})}))
        holo = self.app.open_tool("holomap", self.selection)                       # the plan's run: split
        self.addCleanup(holo.close)
        self.assertEqual([r.name for r in holo.side.rows["attacker"].values()],
                         [WARRIORS, f"{WARRIORS} (1/2)", f"{WARRIORS} (2/2)", "Venom"])
        holo.side.toggle("attacker", "u2")                                         # Kabalite Warriors (2/2)
        holo.save_game()
        holo.close()
        holo = self.app.open_tool("holomap", self.selection)                       # the same split: put back
        self.addCleanup(holo.close)
        self.assertEqual(list(holo.placed), ["attacker:u2"])
        holo.close()
        self.ctx.army_plans.put(SavedPlan(self.army.path.name, self.selection.defender.path.name,
                                          [PlanEntry(WARRIORS, [WARRIORS])]))      # run again with no split
        holo = self.app.open_tool("holomap", self.selection)
        self.addCleanup(holo.close)
        self.assertEqual(len(holo.side.rows["attacker"]), 3)
        self.assertEqual(list(holo.placed), [])                                    # u2 is the Venom now: not put back


if __name__ == "__main__":
    unittest.main()

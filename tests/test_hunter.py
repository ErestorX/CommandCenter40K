"""Hunter profiles (04.01.03): not a weapon choice. The selectors offer the other profiles only, the weapon goes to
UWUr without its profile (UWUr uses the Hunter one against MONSTER/VEHICLE units), and plans saved with a Hunter
profile firing fire the weapon."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from uwur.api import ArmyList, Side, UnitSpec

from command_center.analysis.plan import SHOOTING, PlanStore, UnitPlan, active_weapons, hunter_hint, weapon_key
from command_center.lists.store import load_list, save_list
from tests.helpers import FIXTURE_ENEMY
from tests.test_ui_windows import fixture_context

MARINES = "space_marines/_space_marines"
ERADICATORS = "Eradicator Squad with Melta Rifles"
RIFLE, HUNTER = "Melta Rifle", "Melta Rifle - Hunter"


class HunterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from command_center.ui.app import App, application
        from command_center.ui.registry import Selection, discover
        discover()
        cls.qt = application()
        cls.ctx = fixture_context()
        cls.app = App(cls.ctx)
        cls.app.show()
        cls.folder = Path(tempfile.mkdtemp())
        army = save_list(ArmyList(MARINES, ["Gladius Task Force"], name="Melta", force_disposition="Take and Hold",
                                  units=[UnitSpec(ERADICATORS)]), cls.folder / "Melta.json")
        cls.selection = Selection(army, load_list(FIXTURE_ENEMY))
        cls.engine = cls.ctx.engine
        cls.choices = cls.engine.weapons(Side.of(MARINES, ERADICATORS), SHOOTING)
        cls.rifle = next(w for w in cls.choices if w.name == RIFLE)

    @classmethod
    def tearDownClass(cls):
        cls.app.close()

    def test_the_weapon_goes_without_its_profile(self):
        self.assertEqual(self.rifle.choices(), [RIFLE])
        self.assertIn(HUNTER, self.rifle.profiles)
        fired = active_weapons(self.choices, UnitPlan(), SHOOTING)
        self.assertIn(RIFLE, fired)
        self.assertFalse(any("Hunter" in w for w in fired))
        self.assertIn("MONSTER/VEHICLE", hunter_hint(self.rifle))
        old = UnitPlan(weapons={weapon_key(SHOOTING, RIFLE, RIFLE): False,       # saved when Hunter was a choice
                                weapon_key(SHOOTING, RIFLE, HUNTER): True})
        self.assertIn(RIFLE, active_weapons(self.choices, old, SHOOTING))
        off = UnitPlan(weapons={weapon_key(SHOOTING, RIFLE, RIFLE): False})
        self.assertNotIn(RIFLE, active_weapons(self.choices, off, SHOOTING))

    def test_auspex(self):
        win = self.app.open_tool("auspex", self.selection)
        self.addCleanup(win.close)
        left = win.left
        rows = [(w.name, p) for w, p in left._rows()]
        self.assertIn((RIFLE, RIFLE), rows)
        self.assertNotIn((RIFLE, HUNTER), rows)                                  # one entry for the rifle
        self.assertIn(RIFLE, left.selected_weapons())
        row = rows.index((RIFLE, RIFLE))
        self.assertIn("MONSTER/VEHICLE", left.weapons_tree.row(row).toolTip(2))
        left.toggle_weapon(row)
        self.assertNotIn(RIFLE, left.selected_weapons())

    def test_a_weapon_with_a_ranged_and_a_melee_profile(self):
        """A Guardian Spear has a ranged and a melee profile, both named "Guardian Spear": each phase's table shows
        its own."""
        from command_center.ui.registry import Selection
        from command_center.ui.tools.optimizer.window import OptimizerWindow
        army = save_list(ArmyList("adeptus_custodes", ["Lions of the Emperor"], name="Spears",
                                  force_disposition="Take and Hold", units=[UnitSpec("Allarus Custodians")]),
                         self.folder / "Spears.json")
        sel = Selection(army, load_list(FIXTURE_ENEMY))
        win = self.app.open_tool("auspex", sel)
        self.addCleanup(win.close)
        rows = {ph: None for ph in ("shooting", "fight")}
        for ph in rows:
            win.set_phase(ph)
            row = next(i for i, (w, _) in enumerate(win.left._rows()) if w.name == "Guardian Spear")
            rows[ph] = win.left.weapons_tree.row(row).text(3)               # the range column
        self.assertEqual(rows, {"shooting": '24"', "fight": "Melee"})
        opt = OptimizerWindow(self.app, sel, PlanStore(self.folder / "spears.json"))
        self.addCleanup(opt.close)
        texts = {ph: opt.left.weapons_tree.row(i).text(4) for i, (ph, w, _) in enumerate(opt.left.weapon_rows())
                 if w.name == "Guardian Spear"}
        self.assertEqual(texts, {"shooting": '24"', "fight": "Melee"})

    def test_one_melee_weapon_of_several(self):
        """Lucius fights with his Blade of the Laer or his Lash of Torment: both ticked, UWUr picks; one clicked,
        it alone fights."""
        from command_center.ui.registry import Selection
        army = save_list(ArmyList("emperors_children", ["Mercurial Host"], name="Lucius",
                                  force_disposition="Take and Hold", units=[UnitSpec("Lucius the Eternal")]),
                         self.folder / "Lucius.json")
        win = self.app.open_tool("auspex", Selection(army, load_list(FIXTURE_ENEMY)))
        self.addCleanup(win.close)
        win.set_phase("fight")
        left = win.left
        rows = [w.name for w, _ in left._rows()]
        self.assertEqual(sorted(rows), ["Blade of the Laer", "Lash of Torment"])
        self.assertEqual(sorted(left.selected_weapons()), sorted(rows))      # both: UWUr picks per target
        self.assertIn("One of", left.weapons_tree.row(0).toolTip(2))
        lash = rows.index("Lash of Torment")
        left.toggle_weapon(lash)                                             # clicked, both ticked: it alone
        self.assertEqual(left.selected_weapons(), ["Lash of Torment"])
        left.toggle_weapon(rows.index("Blade of the Laer"))                  # the other: the lash goes off
        self.assertEqual(left.selected_weapons(), ["Blade of the Laer"])

    def test_optimizer(self):
        from command_center.ui.tools.optimizer.window import OptimizerWindow
        win = OptimizerWindow(self.app, self.selection, PlanStore(self.folder / "plans.json"))
        self.addCleanup(win.close)
        left = win.left
        rows = [(ph, w.name, p) for ph, w, p in left.weapon_rows()]
        self.assertIn((SHOOTING, RIFLE, RIFLE), rows)
        self.assertNotIn((SHOOTING, RIFLE, HUNTER), rows)
        row = rows.index((SHOOTING, RIFLE, RIFLE))
        self.assertIn("MONSTER/VEHICLE", left.weapons_tree.row(row).toolTip(3))
        plan = left.plan(left.index)
        plan.weapons[weapon_key(SHOOTING, RIFLE, HUNTER)] = True                 # as an earlier version saved it
        left.toggle_weapon(row)                                                  # off: the Hunter profile with it
        self.assertFalse(plan.weapons[weapon_key(SHOOTING, RIFLE, HUNTER)])
        plan.set_included(True, "attacker")
        self.assertNotIn(RIFLE, win.build_specs()[0][0].weapons[SHOOTING])
        left.toggle_weapon(row)
        self.assertIn(RIFLE, win.build_specs()[0][0].weapons[SHOOTING])


if __name__ == "__main__":
    unittest.main()

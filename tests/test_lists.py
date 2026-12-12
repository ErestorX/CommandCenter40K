"""The lists folder: naming a new list, which lists can be deleted, and what goes with a deleted one.
(Lists themselves, saved from NewRecruit links: tests/test_store.py.)"""
import shutil
import tempfile
import unittest
from pathlib import Path

from command_center.lists.library import DEMO_LISTS, can_delete, clean_name, delete_list, is_demo, name_problem
from command_center.lists.store import load_list
from tests.helpers import FIXTURE_ARMY


class NameTest(unittest.TestCase):
    """The name a new list is saved under."""

    def test_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            lists = Path(tmp)
            (lists / "Drukhari.json").write_text("x", encoding="utf-8")
            (lists / "Old.txt").write_text("a text export from before UWUr", encoding="utf-8")
            self.assertIsNone(name_problem("My new list", lists))
            self.assertIsNone(name_problem("  Drukhari 2  ", lists))
            self.assertIsNone(name_problem("Old", lists))                         # a text export isn't a list any more
            self.assertIn("name", name_problem("   ", lists))
            self.assertIn("already", name_problem("Drukhari", lists))            # it has to be new
            self.assertIn("already", name_problem("drukhari.JSON", lists))       # whatever the case, or a typed .json
            self.assertIn("can't contain", name_problem("a/b", lists))
            self.assertIn("can't contain", name_problem("what?", lists))
            self.assertIsNone(name_problem("Anything", lists / "not there yet"))
            self.assertEqual(clean_name("  Blood   Angels v2.json "), "Blood Angels v2")


class DeleteListTest(unittest.TestCase):
    """The user's own lists can be deleted; the demonstration lists, and files from elsewhere, can't."""

    def setUp(self):
        self.lists = Path(tempfile.mkdtemp()) / "lists"
        self.lists.mkdir()
        for name in ("Mine.json", *DEMO_LISTS):
            shutil.copy(FIXTURE_ARMY, self.lists / name)
        (self.lists / "notes.md").write_text("x", encoding="utf-8")
        self.elsewhere = Path(tempfile.mkdtemp()) / "Mine.json"
        shutil.copy(FIXTURE_ARMY, self.elsewhere)

    def test_which_lists_are_whose(self):
        for name in DEMO_LISTS:
            self.assertTrue(is_demo(self.lists / name, self.lists))
            self.assertFalse(can_delete(self.lists / name, self.lists))
        self.assertFalse(is_demo(self.lists / "Mine.json", self.lists))
        self.assertTrue(can_delete(self.lists / "Mine.json", self.lists))
        self.assertFalse(is_demo(self.elsewhere.with_name(DEMO_LISTS[0]), self.lists))    # that name, but not in the folder
        self.assertFalse(can_delete(self.elsewhere, self.lists))                           # a file picked from elsewhere
        self.assertFalse(can_delete(self.lists / "notes.md", self.lists))                  # not a list
        self.assertFalse(can_delete(self.lists / "Gone.json", self.lists))                 # not there

    def test_deleting(self):
        delete_list(self.lists / "Mine.json", self.lists)
        self.assertFalse((self.lists / "Mine.json").exists())
        for path in (self.lists / DEMO_LISTS[0], self.elsewhere, self.lists / "Mine.json", self.lists / "notes.md"):
            with self.assertRaises(ValueError):
                delete_list(path, self.lists)
        self.assertTrue(all((self.lists / name).exists() for name in DEMO_LISTS))
        self.assertTrue(self.elsewhere.exists())
        (self.lists / "Other.json").write_text("x", encoding="utf-8")
        binned = []
        delete_list(self.lists / "Other.json", self.lists, remove=binned.append)          # how it goes is the caller's
        self.assertEqual(binned, [self.lists / "Other.json"])

    def test_what_was_saved_for_a_list_goes_with_it_and_nothing_else(self):
        from command_center.analysis.army_plans import ArmyPlanStore, PlanEntry, SavedPlan
        from command_center.analysis.plan import ATTACKER, DEFENDER, PlanStore
        from command_center.context import AppContext
        from command_center.deploy.games import GameStore
        folder = Path(tempfile.mkdtemp())
        mine, demo = load_list(self.lists / "Mine.json"), load_list(self.lists / DEMO_LISTS[0])
        plans = PlanStore(folder / "test_plans.json")
        for army, role in ((mine, ATTACKER), (mine, DEFENDER), (demo, ATTACKER)):
            plans.get(army, role, army.labels[0]).set_included(True, role)
        plans.save()
        ctx = AppContext(missions_dir=folder / "missions")
        ctx.test_plans_path = folder / "test_plans.json"
        ctx._army_plans = ArmyPlanStore(folder / "army_plans.json")
        ctx._games = GameStore(folder / "games")
        for a, d in (("Mine.json", DEMO_LISTS[0]), (DEMO_LISTS[0], "Mine.json"), (DEMO_LISTS[0], DEMO_LISTS[1]),
                     ("Mine2.json", "Other.json")):
            ctx.army_plans.put(SavedPlan(a, d, [PlanEntry("A", ["A"], None, None)], [], {}))
            ctx.games.save(a, d, {"units": []})
        self.assertEqual(ctx.list_data("Mine.json"), {"tests": 2, "army plans": 2, "games": 2})
        self.assertEqual(ctx.list_data("Never.json"), {"tests": 0, "army plans": 0, "games": 0})
        self.assertEqual(ctx.forget_list("Mine.json"), {"tests": 2, "army plans": 2, "games": 2})
        self.assertEqual(ctx.list_data("Mine.json"), {"tests": 0, "army plans": 0, "games": 0})
        # on disk too, and the other lists' are all there: one whose name only starts the same included
        self.assertEqual(len(PlanStore(folder / "test_plans.json").of_list(DEMO_LISTS[0])), 1)
        again = ArmyPlanStore(folder / "army_plans.json")
        self.assertIsNotNone(again.get(DEMO_LISTS[0], DEMO_LISTS[1]))
        self.assertIsNotNone(again.get("Mine2.json", "Other.json"))
        self.assertIsNone(again.get("Mine.json", DEMO_LISTS[0]))
        self.assertEqual(sorted(p.name for p in (folder / "games").glob("*.json")),
                         ["DemOrks vs TestMarines.json", "Mine2 vs Other.json"])
        self.assertEqual(ctx.forget_list("Mine.json"), {"tests": 0, "army plans": 0, "games": 0})    # nothing left to remove


if __name__ == "__main__":
    unittest.main()

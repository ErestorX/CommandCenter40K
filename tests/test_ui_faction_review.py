"""The Faction Review, without a screen: browsing a faction's rules and datasheets, and its meta analysis
with lists added through the dialog."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from command_center.meta.lists import EventList
from command_center.ui.tools.faction_review.meta_panel import AddListDialog, parse_record
from tests.test_meta import GW_APP
from tests.test_ui_windows import fixture_context


class FactionReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from command_center.ui.app import App, application
        from command_center.ui.registry import discover
        discover()
        cls.qt = application()
        cls.ctx = fixture_context()
        cls.app = App(cls.ctx)
        cls.app.show()

    @classmethod
    def tearDownClass(cls):
        cls.app.close()

    def setUp(self):
        self.win = self.app.open_tool("faction_review", None)          # no army list needed
        self.addCleanup(self.win.close)
        self.win.set_faction("Space Marines")

    def test_factions_and_sub_factions(self):
        win = self.win
        self.assertIn("Space Marines", [f["name"] for f in win.families])
        self.assertTrue(win.view_box.isVisibleTo(win))                  # Space Marines: a codex and supplements
        self.assertTrue(win.view_box.currentText().startswith("Codex"))
        win.set_faction("Orks")
        self.assertEqual(win.view, "orks")
        self.assertFalse(win.view_box.isVisibleTo(win))                  # one view: no choice to make

    def test_rules_and_detachments(self):
        win = self.win
        keys = win.rules_list.keys()
        self.assertEqual(keys[0], "army")
        self.assertIn("Gladius Task Force", keys)
        self.assertIn("Combat Doctrines", win.rules_text.text.toPlainText())          # the army rules at first
        win.rules_list.select("Gladius Task Force")
        win._show_rules()
        text = win.rules_text.text.toPlainText()
        for part in ("Gladius Task Force", "DETACHMENT RULE", "ENHANCEMENTS", "STRATAGEMS"):
            self.assertIn(part, text)

    def test_datasheets(self):
        win = self.win
        win.tabs.setCurrentIndex(1)
        win.filter.setText("intercessor squad")
        self.assertIn("Intercessor Squad", win.sheet_list.keys())
        self.assertTrue(all("intercessor squad" in k.lower() for k in win.sheet_list.keys()))
        win.sheet_list.select("Intercessor Squad")
        win._show_datasheet()
        text = win.sheet_text.text.toPlainText()
        for part in ("RANGED WEAPONS", "Bolt Rifle - Focused Fire [RAPID FIRE 1, HEAVY]", "MELEE WEAPONS", "WARGEAR OPTIONS",
                     "ABILITIES", "UNIT COMPOSITION", "Every model is equipped with", "UNIT COSTS", "KEYWORDS:",
                     "FACTION KEYWORDS:", "Led by", "Captain"):
            self.assertIn(part, text)
        win.filter.setText("no such unit")
        self.assertEqual(win.sheet_list.keys(), [])

    def test_meta_analysis(self):
        win, meta = self.win, self.win.meta
        self.assertIn("no tournament list yet", meta.summary.text())
        dialog = AddListDialog(meta, meta.cat)
        self.assertFalse(dialog.save_btn.isEnabled())
        dialog.text.setPlainText(GW_APP)
        self.assertEqual(dialog.chosen(), ["Gladius Task Force"])                   # read from the list
        self.assertIn("Made Up Unit", dialog.found.text())                          # what was left out, shown
        self.assertFalse(dialog.save_btn.isEnabled())                               # no record yet
        dialog.record.setText("4-1")
        dialog.player.setText("Hugo")
        self.assertTrue(dialog.save_btn.isEnabled())
        dialog.save()
        e = dialog.entry
        self.assertEqual((e.wins, e.losses, e.draws, e.player, e.points), (4, 1, 0, "Hugo", 1990))
        self.assertEqual((e.units["Intercessor Squad"], e.detachments), (2, ["Gladius Task Force"]))
        self.ctx.meta.add(win.view, e)
        self.ctx.meta.add(win.view, EventList(["Gladius Task Force"], {"Captain": 1, "Intercessor Squad": 2}, 3, 2))
        meta.refresh()
        self.assertIn("2 lists", meta.summary.text())
        self.assertEqual(meta.detachments.keys(), ["Gladius Task Force"])
        self.assertIn("Intercessor Squad", meta.units.keys())
        self.assertIn("1. Gladius Task Force", meta.archetypes.text.toPlainText())
        meta.lists.select(0)
        meta.remove_list(ask=False)
        self.assertIn("1 list ", meta.summary.text())
        self.ctx.meta.remove(win.view, 0)

    def test_records(self):
        self.assertEqual(parse_record("4-1"), (4, 1, 0))
        self.assertEqual(parse_record(" 3 - 1 - 1 "), (3, 1, 1))
        self.assertIsNone(parse_record("four wins"))


if __name__ == "__main__":
    unittest.main()

"""The Faction Review, without a screen: browsing a faction's rules and datasheets, and its meta analysis
with lists added through the dialog."""
import datetime
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QUrl

from command_center.meta.lists import EventList
from command_center.meta.reader import read_list
from command_center.ui.tools.faction_review.meta_panel import LIST_DETACHMENTS
from command_center.ui.tools.faction_review.window import CATEGORIES, OTHER, category, first_points
from tests.meta_server import meta_db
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
        dp = {d.name: d.dp for d in win.faction.detachments}
        self.assertEqual(keys[1:], sorted(dp, key=lambda n: (-dp[n], n)))                # the most DP first, then by name
        self.assertEqual(keys[1], "Gladius Task Force")                                  # 3 DP
        self.assertEqual((win.rules_list.row("army").text(1), win.rules_list.row(keys[1]).text(1)), ("", "3"))
        self.assertIn("Combat Doctrines", win.rules_text.text.toPlainText())          # the army rules at first
        win.rules_list.select("Gladius Task Force")
        win._show_rules()
        text = win.rules_text.text.toPlainText()
        for part in ("Gladius Task Force", "DETACHMENT RULE", "ENHANCEMENTS", "STRATAGEMS"):
            self.assertIn(part, text)
        from command_center.rules_text import simulation_note
        notes = [simulation_note(s) for d in win.faction.detachments for s in d.stratagems]
        self.assertTrue(any(n.startswith("Not simulated (it acts on: ") for n in notes))    # what UWUr can't play
        shown = [n for d in win.faction.detachments if d.name == "Gladius Task Force"
                 for s in d.stratagems if (n := simulation_note(s))]
        for n in shown:
            self.assertIn(n, text)                                                       # on the stratagems' cards

    def test_datasheets(self):
        win = self.win
        win.tabs.setCurrentIndex(1)
        win.filter.setText("intercessor squad")
        sheets = [k for k in win.sheet_list.keys() if k]
        self.assertIn("Intercessor Squad", sheets)
        self.assertTrue(all("intercessor squad" in k.lower() for k in sheets))
        win.sheet_list.select("Intercessor Squad")
        win._show_datasheet()
        text = win.sheet_text.text.toPlainText()
        for part in ("RANGED WEAPONS", "Bolt Rifle - Focused Fire [RAPID FIRE 1, HEAVY]", "MELEE WEAPONS", "WARGEAR OPTIONS",
                     "ABILITIES", "UNIT COMPOSITION", "Every model is equipped with", "UNIT COSTS", "KEYWORDS:",
                     "FACTION KEYWORDS:", "Led by", "Captain"):
            self.assertIn(part, text)
        win.filter.setText("no such unit")
        self.assertEqual(win.sheet_list.keys(), [])                                 # no heading left either

    def test_datasheets_by_category(self):
        win, t = self.win, self.win.sheet_list
        win.filter.setText("")
        rows = [(t.topLevelItem(i).text(0).strip(), t.keys()[i]) for i in range(t.topLevelItemCount())]
        headings = [text for text, key in rows if key is None]
        order = [name.upper() for name, _ in CATEGORIES] + [OTHER.upper()]
        self.assertEqual(headings, sorted(headings, key=order.index))                # in the order asked
        self.assertEqual(headings[:3], ["CHARACTERS", "BATTLELINE", "INFANTRY"])     # no Epic Hero in the codex
        self.assertEqual(headings[-1] if OTHER.upper() not in headings else headings[-2], "DEDICATED TRANSPORT")
        sheets = {ds.name: ds for ds in self.ctx.engine.faction("tyranids").datasheets}
        self.assertEqual(category(sheets["Ripper Swarms"]), "Swarm")
        sheets = {ds.name: ds for ds in self.ctx.engine.faction("astra_militarum").datasheets}
        self.assertEqual(category(sheets["Aegis Defence Line"]), "Fortifications")
        sheets = {ds.name: ds for ds in win.faction.datasheets}
        self.assertEqual(category(sheets["Intercessor Squad"]), "Battleline")
        self.assertEqual(category(sheets["Captain"]), "Characters")
        self.assertEqual(category(sheets["Rhino"]), "Dedicated Transport")
        self.assertEqual(category(sheets["Redemptor Dreadnought"]), "Vehicle")
        group = []                                                                  # each: cheapest first, then by name
        for text, key in rows + [("", None)]:
            if key is None:
                costs = [(first_points(sheets[k]) or 10 ** 6, k) for k in group]
                self.assertEqual(costs, sorted(costs))
                group = []
            else:
                group.append(key)
        self.assertFalse(t.topLevelItem(0).flags() & Qt.ItemIsSelectable)           # a heading can't be picked

    def use_db(self):
        """A meta database of the tests' own for the window (tests/meta_server.py), dropped after."""
        db, old = meta_db(), self.ctx._meta
        self.ctx._meta = self.win.meta.db = db
        self.addCleanup(db.drop)
        self.addCleanup(setattr, self.ctx, "_meta", old)
        return db

    def test_meta_analysis(self):
        win, meta = self.win, self.win.meta
        self.assertIn("No meta database yet", meta.status.text())
        self.assertEqual(meta.week.text(), "All dates")
        self.assertFalse(hasattr(meta, "add_list"))                                 # no list pasted here
        db = self.use_db()
        r = read_list(GW_APP, meta.cat)                     # as the lists pasted before the database were read
        e = EventList(r.detachments, r.units, 4, 1, player="Hugo", points=r.points, text=GW_APP)
        db.add_pasted(win.view, meta.cat, e)
        db.add_pasted(win.view, meta.cat, EventList(["Gladius Task Force"], {"Captain": 1, "Intercessor Squad": 2},
                                                    3, 2))
        meta.refresh()
        self.assertIn("2 lists", meta.summary.text())
        self.assertEqual([it.key for it in meta.detachments.items], ["Gladius Task Force"])
        self.assertEqual((meta.detachments.items[0].pick, meta.detachments.items[0].win), (1.0, 0.7))   # 7 wins of 10
        self.assertEqual(meta.combinations.keys(), ["Gladius Task Force"])          # 3 DP on its own
        meta.refresh()                                                      # its legend: once, however often
        self.assertEqual([name for name, _ in meta.detachments.legend], ["Pick rate", "Win rate", "Faction win rate"])
        self.assertEqual([meta.tabs.tabText(i) for i in range(meta.tabs.count())],
                         ["Detachments", "Dispositions", "Units", "Lists", "Archetypes", "Trends", "Factions"])
        self.assertIs(meta.parent(), win.tabs.parent())                    # beside the tabs, not in them
        self.assertGreater(win.tabs.width(), meta.width())
        self.assertIn("Intercessor Squad", meta.units.keys())
        self.assertIn("1. Gladius Task Force", meta.archetypes.text.toPlainText())
        self.assertEqual(meta.factions.keys(), [win.view])                  # the tournament stats: every faction
        self.assertEqual(meta.trends.keys(), [])                            # pasted without a day: in no month
        self.assertIn("2 results, 1 with their list", meta.status.text())

        # a detachment or a unit clicked: shown on the left
        win.filter.setText("zzz")                                           # hides every datasheet
        meta.units.itemClicked.emit(meta.units.row("Intercessor Squad"), 0)
        self.assertEqual((win.tabs.currentIndex(), win.sheet_list.selected_key()), (1, "Intercessor Squad"))
        self.assertEqual(win.filter.text(), "")
        self.assertIn("Intercessor Squad", win.sheet_text.text.toPlainText())
        meta.detachments.on_click("Gladius Task Force")                     # a bar of the chart
        self.assertEqual((win.tabs.currentIndex(), win.rules_list.selected_key()), (0, "Gladius Task Force"))
        self.assertIn("Gladius Task Force", win.rules_text.text.toPlainText())
        win.rules_list.select("army")
        meta.lists.itemClicked.emit(meta.lists.topLevelItem(0), LIST_DETACHMENTS)
        self.assertEqual(win.rules_list.selected_key(), "Gladius Task Force")
        self.assertIn('href="datasheet:Intercessor%20Squad"', meta.archetypes.text.toHtml())
        meta._link_clicked(QUrl("datasheet:Captain"))                      # a unit of the archetypes
        self.assertEqual((win.tabs.currentIndex(), win.sheet_list.selected_key()), (1, "Captain"))
        self.assertFalse(win.show_detachment("No Such Detachment"))
        self.assertFalse(win.show_datasheet("No Such Unit"))
        self.assertEqual(win.sheet_list.selected_key(), "Captain")          # nothing else shown

    def test_one_update(self):
        from command_center.meta import grimstat, update
        from tests.test_meta import LISTS, RESULTS
        meta = self.win.meta
        self.use_db()

        class Source:                                   # Grimstat's results, without the network
            LABEL, UNIT = grimstat.LABEL, "month"

            @staticmethod
            def update(db, conn, cats, progress):
                progress("Grimstat: 2026-11…")
                with conn.transaction():
                    db.put_event(conn, grimstat.NAME, "x", grimstat.merge(RESULTS, LISTS)[0], True, cats)
                return 1
        with mock.patch.object(update, "SOURCES", [Source]):
            meta.update_btn.click()
            self.assertFalse(meta.update_btn.isEnabled())                     # one update at a time
            meta.task.wait(60000)
            for _ in range(50):
                if meta.task is None:
                    break
                self.qt.processEvents()
        self.assertTrue(meta.update_btn.isEnabled())
        self.assertIn("Grimstat: 1 month read", meta.status.text())
        self.assertIn("2 results (1 with their list)", meta.summary.text())
        self.assertEqual(meta.lists.topLevelItem(0).text(5), "Grimstat")        # only the list, from Grimstat
        self.assertEqual(meta.trends.keys(), ["2026-11"])
        meta.week.set_week(datetime.date(2026, 11, 4))                       # from the week of Monday 2 November
        self.assertEqual((meta.since(), meta.week.text()), ("2026-11-02", "From week 45 (2 Nov 2026)"))
        self.assertIn("no tournament list yet", meta.summary.text())          # the event: 1 November
        meta.week.set_week(datetime.date(2026, 10, 30))
        self.assertIn("2 results", meta.summary.text())
        meta.week.menu.actions()[-1].trigger()                                # All dates
        self.assertIsNone(meta.since())



if __name__ == "__main__":
    unittest.main()

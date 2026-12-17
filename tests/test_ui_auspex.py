"""The Armies Auspex, without a screen, on the test fixtures: a unit against another, a UWUr duel on a
worker thread, and what changes it."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")       # before Qt starts: no screen is needed, none is used

from PySide6.QtCore import QEventLoop, QTimer

from command_center.lists.store import load_list
from tests.helpers import FIXTURE_ARMY, FIXTURE_ENEMY
from tests.test_ui_windows import fixture_context


def wait_until(done, seconds: float = 10.0) -> bool:
    """Let Qt's event loop run until done() is true. Qt's own waiting, not QTest.qWait: that one keeps
    Python's lock, and a worker thread would hardly run."""
    for _ in range(int(seconds * 50)):
        if done():
            return True
        loop = QEventLoop()
        QTimer.singleShot(20, loop.quit)
        loop.exec()
    return done()


class AuspexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from command_center.ui.app import App, application
        from command_center.ui.registry import Selection, discover
        discover()
        cls.qt = application()
        cls.ctx = fixture_context()
        cls.ctx.settings.trials = 2_000
        cls.app = App(cls.ctx)
        cls.app.show()
        cls.selection = Selection(load_list(FIXTURE_ARMY), load_list(FIXTURE_ENEMY))

    @classmethod
    def tearDownClass(cls):
        cls.app.close()

    def setUp(self):
        self.win = self.app.open_tool("auspex", self.selection)
        self.addCleanup(self.win.close)
        self.assertTrue(self.simulated())

    def simulated(self) -> bool:
        """Wait for the duel that was asked for, and for nothing else to be asked."""
        win = self.win
        shown = lambda: not win._timer.isActive() and win.results.status.text() not in ("", "Computing…")
        return wait_until(shown, 30)

    def again(self) -> bool:
        self.win.results.status.setText("Computing…")
        return self.simulated()

    def test_a_result_is_shown(self):
        r = self.win.results
        self.assertIn("simulated attacks", r.status.text())
        self.assertIn("→", r.title_lbl.text())
        self.assertIsNotNone(r.result)
        self.assertEqual(r.result.sim["trials"], 2_000)
        self.assertNotEqual(r.cards["dmg"][0].text(), "–")
        self.assertIn("pts removed", r.cards["wipe"][1].text())
        self.assertGreater(len(r.breakdown.keys()), 0)
        self.assertTrue(r.chart_title.text())
        self.assertFalse(r.chart.grab().isNull())

    def test_units_and_models(self):
        left = self.win.left
        self.assertEqual(left.units_tree.selected_key(), left.index)
        self.assertEqual(len(left.units_tree.keys()), len(left.army.units))
        self.assertTrue(left.army.units[left.index].attached)               # a unit with its Leader first
        self.assertGreater(len(left.models_tree.keys()), 0)
        left.units_tree.select(3)
        left.on_unit()
        self.assertEqual(left.index, 3)
        self.assertTrue(self.again())
        self.assertIn(left.army.labels[3], self.win.results.title_lbl.text())

    def test_phase_and_weapons(self):
        win, left = self.win, self.win.left
        ranged = left.selected_weapons()
        self.assertTrue(ranged)
        win.set_phase("fight")
        self.assertTrue(win.results.phase_buttons["fight"].isChecked())
        self.assertTrue(all(w.melee for w in left.choices))
        self.assertTrue(self.again())
        win.results.phase_buttons["shooting"].click()
        self.assertEqual(win.phase, "shooting")
        self.assertEqual(left.selected_weapons(), ranged)                   # what was ticked stays
        for row, (w, prof) in enumerate(left._rows()):                      # every weapon switched off
            if left.checked[w.name, prof]:
                left.toggle_weapon(row)
        self.assertEqual(left.selected_weapons(), [])
        self.assertTrue(self.again())
        self.assertIn("No ranged weapons selected", win.results.status.text())
        self.assertIsNone(win.results.result)

    def test_profiles_of_a_weapon_are_exclusive(self):
        left = self.win.left
        rows = left._rows()
        multi = next(i for i, (w, _) in enumerate(rows) if len(w.profiles) > 1)
        w = rows[multi][0]
        other = next(i for i, (x, p) in enumerate(rows) if x is w and not left.checked[x.name, p])
        left.toggle_weapon(other)
        self.assertEqual([p for p in w.profiles if left.checked[w.name, p]], [rows[other][1]])
        self.assertIn(w.arg(rows[other][1]), left.selected_weapons())

    def test_what_the_matchup_offers(self):
        win, left, right = self.win, self.win.left, self.win.right
        self.assertIn("flag:attacker.remained_stationary", left.options.offered)
        self.assertIn("flag:target.in_cover", right.options.offered)                # the target's states, on its side
        self.assertFalse(any(k.startswith("flag:target.") for k in left.options.offered))
        self.assertIn("strat:Command Re-Roll", left.options.offered)
        tip = lambda panel, key: panel.options._ticks[key].toolTip()            # hovering: the rule's text
        self.assertIn("1 CP", tip(left, "strat:Command Re-Roll"))
        self.assertIn("When:", tip(left, "strat:Command Re-Roll"))
        self.assertEqual(left.options._ticks["strat:Command Re-Roll"].text(), "Command Re-Roll · 1 CP")   # its cost, at a glance
        self.assertIn("Movement phase", tip(left, "rule:Force Dome"))
        self.assertIn("Bolter Discipline", tip(left, "flag:attacker.on_objective"))      # the rules testing a state
        self.assertIn("core rules", tip(right, "flag:target.in_cover"))
        self.assertIn("Waaagh!", tip(right, "rule:war_cry"))                           # an optional step: its rule
        left.options.set_ticked("flag:attacker.remained_stationary", True)
        self.assertTrue(left.options._ticks["flag:attacker.remained_stationary"].isChecked())     # its box follows
        right.options.set_ticked("flag:target.in_cover", True)
        right.options.set_ticked("flag:target.not_offered", True)                      # remembered, not used
        self.assertEqual(win.conditions().flags, ["attacker.remained_stationary", "target.in_cover"])
        left.options.set_ticked("strat:Command Re-Roll", True)
        self.assertEqual(left.side().stratagems, ["Command Re-Roll"])
        rule = next(k[7:] for k in left.options.offered if k.startswith("choice:"))
        left.options.choose(rule, "devastator")
        self.assertEqual(left.side().selections[rule], "devastator")
        left.options.set_ticked("rule:Force Dome", True)
        self.assertIn("Force Dome", left.side().activated)
        self.assertTrue(self.again())
        self.assertIn("simulated attacks", win.results.status.text())
        win.set_phase("fight")                                              # offered again: still ticked
        self.assertIn("strat:Command Re-Roll", left.options.ticked)
        win.set_phase("shooting")
        left._range_box.setEditText('12"')
        self.assertEqual(left.distance(), 12.0)
        left._range_box.setEditText("x")
        self.assertIsNone(left.distance())                                  # not a distance: none

    def test_engagement_range(self):
        win, left = self.win, self.win.left
        box = left._range_box
        self.assertEqual(box.itemText(0), "Engagement")
        self.assertEqual(box.currentText(), "∞")
        self.assertIsNone(left.distance())
        self.assertNotIn("flag:attacker.engaged", left.options.offered)    # the range box sets it
        before = left.selected_weapons()
        box.setEditText("Engagement")
        self.assertEqual(left.distance(), 2.0)
        self.assertIn("attacker.engaged", win.conditions().flags)
        self.assertEqual(left.selected_weapons(), before)                   # the same ticks
        self.assertTrue(self.again())
        cq = tuple(w.name for w in left.choices if w.close_quarters)
        fired = [p["weapon"] for p in win.results.result.pools]
        self.assertTrue(fired)
        self.assertTrue(all(f.startswith(cq) for f in fired), fired)       # infantry: [CLOSE-QUARTERS] only
        box.setEditText("∞")
        self.assertNotIn("attacker.engaged", win.conditions().flags)
        box.setEditText('2"')
        self.assertEqual(left.distance(), 2.0)
        self.assertNotIn("attacker.engaged", win.conditions().flags)
        win.set_phase("fight")                                              # fight: Engagement only
        self.assertEqual(box.currentText(), "Engagement")
        self.assertFalse(box.isEnabled())
        self.assertNotIn("attacker.engaged", win.conditions().flags)
        self.assertTrue(left.selected_weapons())
        win.swap()                                                          # new panels: still Engagement
        box = win.left._range_box
        self.assertEqual(box.currentText(), "Engagement")
        self.assertFalse(box.isEnabled())
        win.set_phase("shooting")                                           # back: ∞
        self.assertEqual(box.currentText(), "∞")
        self.assertTrue(box.isEnabled())
        self.assertIsNone(win.left.distance())

    def test_ticking_a_weapon_selects_its_type(self):
        left = self.win.left
        self.assertTrue(all(left.checked[w.name, w.default] for w in left.choices))    # all, UWUr picks per model
        rows = left._rows()
        pistol = next(i for i, (w, _) in enumerate(rows) if w.close_quarters)
        left.toggle_weapon(pistol)                                          # off: only that one
        self.assertFalse(any(rows[pistol][0].name in a for a in left.selected_weapons()))
        left.toggle_weapon(pistol)                                          # on: its type for every model
        fired = left.selected_weapons()
        self.assertTrue(fired)
        self.assertTrue(all(any(a.startswith(w.name) for w in left.choices if w.close_quarters) for a in fired))
        rifle = next(i for i, (w, _) in enumerate(rows) if not w.close_quarters)
        left.toggle_weapon(rifle)                                           # the other type: the pistols off
        self.assertFalse(any(w.close_quarters and w.name in a for a in left.selected_weapons() for w in left.choices))

    def test_allocation_order(self):
        win, right = self.win, self.win.right
        thump, basic = "Beast Snagga Boy (Thump Gun)", "Beast Snagga Boy (basic)"     # led by a Beastboss
        self.assertEqual(sorted(right.rows), [thump, basic, "Beastboss", "Nob"])     # identical models: a row
        self.assertEqual(right.alloc_tree.keys(), right.order)
        self.assertEqual(right.order[-1], "Beastboss")                               # the CHARACTER last
        self.assertEqual(win.conditions().allocation, [])                            # UWUr's own order...
        survives = {k: right.alloc_tree.topLevelItem(i).text(4) for i, k in enumerate(right.order)}
        self.assertTrue(survives["Beastboss"].endswith("%"))                         # ...and its chance to survive
        self.assertIn(" of ", survives[basic])                                       # several: how many are left
        right.alloc_tree.move_row(thump, 0)                       # as a drag to the top would
        self.assertEqual(right.order[0], thump)
        self.assertEqual(right.alloc_tree.topLevelItem(0).text(0), "1")
        right.alloc_tree.move_row("Beastboss", 0)                 # a CHARACTER: back after the others
        self.assertEqual(right.order[-1], "Beastboss")
        names = win.conditions().allocation                       # every model, by name, in that order
        self.assertEqual(names[0], right.rows[thump][0].name)
        self.assertEqual(len(names), sum(len(m) for m in right.rows.values()))
        right.alloc_tree.move_row(basic, 0)
        right.alloc_tree.move_row("Nob", 1)                       # between two rows of one profile...
        self.assertEqual(right.order[:3], [basic, "Nob", thump])
        self.assertTrue(self.again())
        self.assertEqual(right.order, [basic, thump, "Nob", "Beastboss"])    # ...UWUr allocates them together
        right._reset_order()
        self.assertEqual(win.conditions().allocation, [])

    def test_a_supporting_unit(self):
        win, left, right = self.win, self.win.left, self.win.right     # Librarian + Intercessor Squad shoots
        self.assertEqual([lab for lab, _ in left.options.support_offers], ["Incursor Squad"])      # UWUr's suggestion
        box = left.options._ticks["support:Incursor Squad"]
        self.assertIn("Divinator-class Auspexes", box.toolTip())            # what it lends, with the rule's text
        self.assertNotIn("flag:target.scanned", left.options.offered | right.options.offered)
        box.setChecked(True)                                                 # as a click would
        self.assertEqual([s.unit.name for s in left.side().support], ["Incursor Squad"])
        self.assertIn("flag:target.scanned", left.options.offered)          # the state its rule needs: with the
        self.assertNotIn("flag:target.scanned", right.options.offered)      # side it supports, as it marks the target
        tip = left.options._ticks["flag:target.scanned"].toolTip()         # the lent rule, from its unit
        self.assertIn("<b>Divinator-class Auspexes</b> <i>(Incursor Squad", tip)
        self.assertIn("re-roll hit rolls of 1", tip)
        left.options.set_ticked("flag:target.scanned", True)
        self.assertTrue(self.again())
        self.assertIn("Divinator-class Auspexes (Incursor Squad)", win.results.status.text())
        left.options.set_ticked("support:Incursor Squad", False)        # its box was shown again
        self.assertEqual(left.side().support, [])

    def test_characters_order_and_the_precision_target(self):
        win = self.win
        win.swap()                                                # the Space Marines defend
        right = win.right
        right.units_tree.select(1)                                # Captain + Company Heroes: the Captain is the CHARACTER
        right.on_unit()
        chars = [k for k in right.order if right._is_character(k)]
        self.assertEqual(chars, ["Captain"])
        self.assertEqual(right.order[-1], "Captain")
        right.alloc_tree.move_row("Captain", 0)                   # a CHARACTER: back after the others
        self.assertEqual(right.order[-1], "Captain")
        self.assertIsNone(win.conditions().precision_target)      # UWUr's choice
        box = right.prec_box
        self.assertEqual([box.itemData(i) for i in range(box.count())], [None, "Captain"])
        box.setCurrentIndex(box.findData("Captain"))
        self.assertEqual(win.conditions().precision_target, "Captain")
        self.assertTrue(self.again())
        self.assertIn("simulated attacks", win.results.status.text())

    def test_firing_order(self):
        win, left = self.win, self.win.left
        listed = left.selected_weapons()
        self.assertGreater(len(listed), 1)
        rows = left._rows()
        last = max(i for i, (w, p) in enumerate(rows) if w.arg(p) == listed[-1])
        left.weapons_tree.move_row(last, 0)                       # as a drag to the top would
        self.assertEqual(left.selected_weapons(), [listed[-1]] + listed[:-1])
        self.assertTrue(self.again())
        fired = [p["weapon"] for p in win.results.result.pools]
        self.assertTrue(fired[0].startswith(listed[-1].split(":")[0]))     # fired, and shown, in that order
        left._reset_weapon_order()
        self.assertEqual(left.selected_weapons(), listed)

    def test_swap(self):
        win = self.win
        before = (win.left.name, win.right.name)
        win.set_phase("fight")
        win.swap()
        self.assertEqual((win.left.role, win.right.role), ("attacker", "defender"))
        self.assertEqual((win.left.name, win.right.name), before[::-1])
        self.assertTrue(win.results.phase_buttons["fight"].isChecked())      # the phase stays
        self.assertTrue(self.again())
        self.assertIn("simulated attacks", win.results.status.text())

    def test_rules_windows_open(self):
        from command_center.ui.richtext import RichTextWindow
        from command_center.ui.views.rules import show_list_rules
        self.win.left._show_rules()
        show_list_rules(self.win, self.ctx.engine, self.win.right.army)
        shown = self.win.findChildren(RichTextWindow)
        self.assertEqual(len(shown), 2)
        self.assertIn(self.win.left.name, shown[0].windowTitle())
        self.assertIn("Orks", shown[1].windowTitle())
        for w in shown:
            w.close()


if __name__ == "__main__":
    unittest.main()

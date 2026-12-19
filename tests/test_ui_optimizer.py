"""The Engagement Optimizer, without a screen, on the test fixtures: units and their tests (what UWUr
offers them), a run of UWUr duels on a worker thread, and the results explorer. Plans are saved in a temporary
folder, never the user's."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")       # before Qt starts: no screen is needed, none is used

from PySide6.QtCore import Qt

from command_center.analysis.army_plans import ArmyPlanStore
from command_center.analysis.plan import FIGHT, SHOOTING, PlanStore
from command_center.lists.store import load_list
from tests.helpers import FIXTURE_ARMY, FIXTURE_ENEMY
from tests.test_ui_auspex import wait_until
from tests.test_ui_windows import fixture_context


class OptimizerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from command_center.ui.app import App, application
        from command_center.ui.registry import Selection, discover
        cls.tools = {t.key: t for t in discover()}
        cls.qt = application()
        cls.ctx = fixture_context()
        cls.folder = Path(tempfile.mkdtemp())
        cls.ctx._army_plans = ArmyPlanStore(cls.folder / "army_plans.json")
        cls.app = App(cls.ctx)
        cls.app.show()
        cls.selection = Selection(load_list(FIXTURE_ARMY), load_list(FIXTURE_ENEMY))

    @classmethod
    def tearDownClass(cls):
        cls.app.close()

    def setUp(self):
        from command_center.ui.tools.optimizer.window import OptimizerWindow
        self.plans = self.folder / f"{self.id()}.json"
        self.win = OptimizerWindow(self.app, self.selection, PlanStore(self.plans))
        self.win.show()
        self.addCleanup(self.win.close)
        self.win.workers = 1                                 # in this process: no worker processes in a test
        self.win.trials_box.setCurrentText("2,000 (fast)")

    def plan_two_units(self):
        """Two attackers and two defenders, the attackers with a second test (the first one selected after)."""
        left, right = self.win.left, self.win.right
        for panel in (left, right):
            panel._include_all(False)
            for i in sorted(panel.buildable)[:2]:
                panel.toggle_unit(i)
        for i in reversed(left.selected_units()):
            left.units_tree.select(i)
            left._on_select()
            left.options.set_ticked("flag:attacker.on_objective", True)      # in both phases
            left.add_test()
        return left, right

    def run_tests(self):
        self.win.run()
        self.assertTrue(wait_until(lambda: not self.win._running, 60))
        self.assertIn("Finished", self.win.status.text())
        return self.win.result_windows[-1]

    def test_it_is_a_tool(self):
        self.assertTrue(self.tools["optimizer"].needs_armies)

    def test_saved_tests_are_counted_without_making_the_window_wait(self):
        from command_center.analysis.sweep import default_workers
        from command_center.ui.tools.optimizer.window import COUNTING, OptimizerWindow
        left, right = self.plan_two_units()
        self.win.store.save()
        again = OptimizerWindow(self.app, self.selection, PlanStore(self.plans))     # with saved tests
        self.addCleanup(again.close)
        self.assertEqual(again.summary.text(), COUNTING)                  # open already, counting on a thread
        self.assertFalse(again.run_btn.isEnabled())
        again.run()                                                       # not before they are counted
        self.assertFalse(again._running)
        self.assertTrue(wait_until(lambda: not again._counting, 60))
        self.assertEqual(again.summary.text(), self.win.summary.text())   # as counted in the window it came from
        self.assertTrue(again.run_btn.isEnabled())
        self.assertEqual(again.workers_lbl.text(), f"on {default_workers()} CPU workers")

    def test_units_and_tests(self):
        win = self.win
        left, right = self.plan_two_units()
        self.assertEqual(len(left.selected_units()), 2)
        first = left.index
        self.assertEqual([t.label() for t in left.plan(first).tests], ["Nothing selected", "On objective"])
        self.assertEqual(len(left.tests_tree.keys()), 2)
        self.assertEqual(left.units_tree.row(first).text(0), "✓")
        self.assertIn("2 attacker(s) × 2 defender(s)", win.summary.text())
        self.assertTrue(win.run_btn.isEnabled())
        cases = win._n_cases
        left.add_test()                                                      # the same test again
        self.assertIn("already has that test", left.draft_label.text())
        left.delete_test(1)
        self.assertLess(win._n_cases, cases)
        left._include_all(False)
        self.assertEqual(win._n_cases, 0)
        self.assertFalse(win.run_btn.isEnabled())
        self.assertEqual(left.units_tree.row(first).text(0), "")

    def test_presets(self):
        left, right = self.win.left, self.win.right
        left._include_all(False)
        unit = sorted(left.buildable)[0]
        opts = self.win.unit_options("attacker", unit)
        added = left.add_presets([unit])
        tests = left.plan(unit).tests
        self.assertTrue(left.plan(unit).included)
        self.assertEqual(added, len(tests) - 1)                                  # ticking it gave it "nothing selected"
        self.assertTrue(tests[0].empty)                                          # nothing selected, first
        alone = [t for t in tests[1:] if len(t.flags) + len(t.rules) + len(t.stratagems) == 1]
        self.assertEqual(len(alone), len(tests) - 1)                             # then one thing at a time
        self.assertEqual({s for t in tests for s in t.stratagems}, set(opts.stratagems.get("attacker", [])))
        self.assertNotIn("attacker.engaged", {f for t in tests for f in t.flags})  # the distance's, not a tick
        self.assertTrue(all(set(t.phases) == {"shooting", "fight"} for t in tests))
        self.assertEqual(left.add_presets([unit]), 0)                            # again: nothing new
        right._include_all(False)
        right.add_presets(sorted(right.buildable))                               # every defender at once
        self.assertTrue(all(right.plan(i).included and right.plan(i).tests for i in right.buildable))
        self.assertTrue(all(not t.flags or t.flags[0].startswith("target.")
                            for i in right.buildable for t in right.plan(i).tests))   # the defender's own states

    def test_tests_are_made_of_what_uwur_offers(self):
        left, right = self.win.left, self.win.right
        self.assertIn("flag:attacker.remained_stationary", left.options.offered)
        self.assertIn("flag:attacker.charged", left.options.offered)          # either phase
        self.assertIn("flag:target.in_cover", right.options.offered)
        self.assertFalse(any(k.startswith("flag:attacker.") for k in right.options.offered))
        self.assertIn("1 CP", left.options._ticks["strat:Command Re-Roll"].toolTip())     # hovering: the rule's text
        self.assertTrue(all(len(t.toolTip()) > 20 for t in right.options._ticks.values()))
        left.options.set_ticked("flag:attacker.charged", True)
        left.options.set_ticked("strat:Command Re-Roll", True)
        left._range_box.setEditText('12"')
        left.phase_ticks[SHOOTING].setChecked(False)
        self.assertIn('Charged, Command Re-Roll, at 12"', left.draft_label.text())
        left.add_test()
        test = left.plan(left.index).tests[-1]
        self.assertEqual((test.flags, test.stratagems, test.distance, test.phases),
                         (["attacker.charged"], ["Command Re-Roll"], 12.0, [FIGHT]))
        left._clear_draft()
        self.assertIn("Nothing selected", left.draft_label.text())
        left.load_test(len(left.plan(left.index).tests) - 1)                 # ticked again, to make another of it
        self.assertEqual(left.draft().key(), test.key())
        self.assertEqual(left.draft().phases, [FIGHT])
        right.options.set_ticked("flag:target.in_cover", True)
        right.add_test()
        atts, defs = self.win.build_specs()
        a = next(a for a in atts if a.name == left.army.labels[left.index])
        self.assertEqual([t.label() for t in a.tests[FIGHT]], ["Nothing selected", "Charged, Command Re-Roll, at 12\""])
        self.assertEqual(a.tests[SHOOTING][0].label(), "Nothing selected")
        d = next(d for d in defs if d.name == right.army.labels[right.index])
        self.assertIn("In cover", [t.label() for t in d.tests[SHOOTING]])

    def test_a_supporting_unit_in_a_test(self):
        left = self.win.left
        left.units_tree.select(0)                                            # Librarian + Intercessor Squad
        left._on_select()
        self.assertEqual([u for u, _ in left.options.support_offers], ["Incursor Squad"])    # UWUr's suggestion
        self.assertNotIn("flag:target.scanned", left.options.offered)
        left.options.set_ticked("support:Incursor Squad", True)
        self.assertIn("flag:target.scanned", left.options.offered)          # what its rule needs: this side's
        left.options.set_ticked("flag:target.scanned", True)
        left.phase_ticks[FIGHT].setChecked(False)
        left.add_test()
        test = left.plan(0).tests[-1]
        self.assertEqual((test.support, test.flags), (["Incursor Squad"], ["target.scanned"]))
        self.assertEqual(test.label(), "with Incursor Squad, Scanned")
        left._clear_draft()
        self.assertNotIn("flag:target.scanned", left.options.offered)
        left.load_test(len(left.plan(0).tests) - 1)
        self.assertEqual(left.draft().key(), test.key())
        atts, _ = self.win.build_specs()
        a = next(a for a in atts if a.name == left.army.labels[0])
        self.assertEqual(a.tests[SHOOTING][-1].label(), test.label())       # all of it offered: kept
        self.assertEqual(list(a.helpers), ["Incursor Squad"])

    def test_weapons_are_switched_off(self):
        left, win = self.win.left, self.win
        rows = left.weapon_rows()
        self.assertTrue(rows)
        on = [r for r, (ph, w, p) in enumerate(rows) if p == w.default]
        ph, w, prof = rows[on[0]]
        name = left.army.labels[left.index]
        left.plan(left.index).set_included(True, "attacker")
        fired = lambda: next(a for a in win.build_specs()[0] if a.name == name).weapons.get(ph, [])
        self.assertIn(w.arg(prof), fired())
        left.toggle_weapon(on[0])
        self.assertNotIn(w.arg(prof), fired())
        self.assertEqual(left.weapons_tree.row(on[0]).text(0), "")
        others = [r for r, (ph2, w2, p2) in enumerate(rows) if w2 is w and p2 != prof]
        if others:                                                           # another profile of it: one at a time
            left.toggle_weapon(others[0])
            self.assertIn(w.arg(rows[others[0]][2]), fired())

    def test_plans_are_saved_on_closing(self):
        self.plan_two_units()
        self.assertFalse(self.plans.exists())
        self.win.close()
        self.assertTrue(self.plans.exists())
        left = self.win.left
        self.assertEqual(len(PlanStore(self.plans).get(left.army, "attacker", left.army.labels[left.index]).tests), 2)

    def test_run_and_results(self):
        from command_center.ui.tools.optimizer.results import MATRIX, PLAN
        left, right = self.plan_two_units()
        cases = self.win._n_cases
        res = self.run_tests()
        self.addCleanup(res.close)
        self.assertTrue(res.isVisible())
        yours = sum(1 for r in res.all_records if r.direction == "yours")
        self.assertEqual(len(res.rs.records), yours)                         # the matrix: your swing's tests
        self.assertEqual(self.win.progress.value(), cases)                  # both swings run
        self.assertGreater(cases, yours)
        self.assertTrue(self.win.results_btn.isEnabled())
        self.assertIn(f"{yours:,} of {yours:,} tests shown", res.count_lbl.text())

        # the army plan: shown first, made on a thread of its own (both swings), saved for the other windows
        self.assertEqual(res.nb.currentIndex(), PLAN)
        self.assertTrue(wait_until(lambda: res.plan is not None, 120), res.plan_status.text())
        self.assertEqual(set(res.plan.swings), {"yours", "theirs"})
        self.assertEqual(res.plan_units.topLevelItemCount(), 2)
        self.assertGreater(res.plan_mine.topLevelItemCount(), 0)
        self.assertGreater(res.plan_profiles.topLevelItemCount(), 0)
        self.assertIn("Your swings remove", res.plan_summary.text())
        self.assertIn("their swings remove", res.plan_summary.text())
        self.assertEqual([len(res.plan.swings[sw]) for sw in ("yours", "theirs")], [2, 2])
        self.assertTrue(res.attention.text().startswith("<b>Your plan:</b>"))   # the plan in words, then what needs attention
        self.assertEqual(res.plan_tabs.currentIndex(), 0)                   # the turn card first: numbered orders
        self.assertIn("1st swing", res.card_view.toPlainText())
        self.assertIn("1. ", res.card_view.toPlainText())
        res.copy_card()
        from PySide6.QtWidgets import QApplication
        self.assertEqual(QApplication.clipboard().text(), res.card_text())
        self.assertIn(" against ", res.card_text().splitlines()[0])
        self.assertFalse(res.explore_bar.isVisible() or res.filter_panel.isVisible())   # the conclusions only
        # each swing as a map: our units on the left, theirs on the right, an arrow per attack
        self.assertTrue(res.swing_btns["yours"].isChecked())
        m = res.turn_map
        self.assertEqual((len(m.left), len(m.right)), (2, 2))
        swings = res.plan.swings["yours"]                                    # both swings on one map
        self.assertEqual([sum(k.second == (i == 1) for k in m.links) for i in (0, 1)],
                         [sum(1 for o in sw.choice.values() if o) for sw in swings])
        self.assertTrue(all(k.attacker.startswith("mine:") and k.target.startswith("his:") for k in m.links))
        hit = [n for n in m.right if n.key in {k.target for k in m.links}]
        self.assertTrue(hit and all(n.left is not None and n.losses for n in hit))   # what each swing removes
        for n in hit:
            self.assertAlmostEqual(n.left + sum(x for x, _ in n.losses), 1.0)
            if len(n.losses) == 2:
                self.assertNotEqual(n.losses[0][1], n.losses[1][1])         # the 2nd in a darker shade
        self.assertIn("1st:", res.swing_caption.text())
        self.assertIn("2nd:", res.swing_caption.text())
        res.show_swing("theirs")                                             # his swing: the arrows the other way
        self.assertTrue(all(k.attacker.startswith("his:") and k.target.startswith("mine:") for k in m.links))
        self.assertIn("aren't set", res.swing_caption.text())                # no tests of his: the defaults
        target = m.right[0].key
        m.pressed(m._boxes()[target].center(), Qt.LeftButton)             # a unit clicked: why, next to the map
        self.assertEqual(m.selected, target)
        self.assertIn(target.split(":", 1)[1], res.details.toPlainText())
        self.assertIn("Why", res.details.toPlainText())
        res.plan_tabs.setCurrentIndex(3)                                    # a row of a table: the same, on the map
        res.show_unit(res.plan_mine.keys()[0], swings=True)
        self.assertIs(res.plan_tabs.currentWidget(), res.swings_tab)
        self.assertIn("In your swings", res.details.toPlainText())
        self.assertIn("Their swings at it", res.details.toPlainText())
        self.assertFalse(m.grab().isNull())
        saved = self.ctx.army_plans.get(self.selection.attacker.path, self.selection.defender.path)
        self.assertEqual(len(saved.entries), 2)
        self.assertTrue(all(e.primary for e in saved.entries))
        res.mu_slider.setValue(10)                                          # a unit's value: this game's only
        self.assertEqual(res.mu_lbl.text(), "0% points")
        self.assertFalse(res.settings_box.isVisible())                      # folded away until asked for
        res.settings_btn.click()
        self.assertTrue(res.settings_box.isVisible())
        self.assertIn("again", res.plan_status.text())
        res.cp_attack.stepUp()                                              # its own arrows, drawn
        res.uses.stepDown()
        self.assertEqual((res.read_settings().cp_attack, res.read_settings().uses), (4, 1))
        self.assertFalse(res.cp_attack.grab().isNull())
        first = res.plan
        res.make_plan()
        self.assertTrue(wait_until(lambda: res.plan is not first, 120), res.plan_status.text())
        settings = self.ctx.army_plans.get(self.selection.attacker.path, self.selection.defender.path).settings
        self.assertEqual((settings["mu"], settings["cp_attack"], settings["uses"]), (0.0, 4, 1))

        # the matrix: a click lists a pairing's tests, a right click hides them
        res.nb.setCurrentIndex(MATRIX)
        self.assertTrue(res.explore_bar.isVisible() and res.filter_panel.isVisible())
        res.matrix_swing("theirs")                                          # his swing's tests
        self.assertEqual(len(res.rs.records), cases - yours - len(res.rs.implicit))
        self.assertTrue(all(r.direction == "theirs" for r in res.rs.records))
        res.matrix_swing("yours")
        self.assertEqual((len(res.heat.rows), len(res.heat.cols)), (2, 2))
        res._cell_click(0, 1)
        self.assertEqual(res.pair_selected, (res.heat.rows[0], res.heat.cols[1]))
        bars = len(res.detail.items)
        self.assertGreater(bars, 0)
        res.detail.on_click(res.detail.items[0].key)                          # a bar: that test is hidden
        self.assertEqual(len(res.detail.items), bars - 1)
        self.assertIn("1 hidden", res.count_lbl.text())
        res._cell_hide(1, 0)
        self.assertIsNone(res.heat.values[1][0])
        self.assertTrue(res.unhide_btn.isEnabled())
        res.unhide()
        self.assertIsNotNone(res.heat.values[1][0])
        self.assertFalse(res.unhide_btn.isEnabled())

        # filters apply to every view (and to the next plan)
        res.toggle_filter("phase", "Fight")
        self.assertTrue(all(r.phase == "Shooting" for r in res.rs.visible()))
        res.toggle_filter("phase", None)                                      # the whole filter: everything back
        self.assertEqual(len(res.rs.visible()), yours)

        for widget in (res.heat, res.detail, res):
            self.assertFalse(widget.grab().isNull())                          # everything paints

    def test_their_swing(self):
        """His units attacking yours: the lists the other way round, with tests of their own; the defaults until
        one of his units is ticked."""
        win = self.win
        self.plan_two_units()
        self.assertIn("Their swing (with nothing selected): 2 attacker(s) × 2 defender(s)", win.summary.text())
        win.set_swing("theirs")
        self.assertTrue(win.swing_btns["theirs"].isChecked())
        self.assertIn("Not set yet", win.swing_note.text())
        self.assertEqual((win.left.army.path, win.left.role), (self.selection.defender.path, "attacker"))
        self.assertEqual((win.right.army.path, win.right.role), (self.selection.attacker.path, "defender"))
        self.assertTrue(win.left.isVisible() and not win.panels["yours"][0].isVisible())
        i = sorted(win.left.buildable)[0]
        as_defender = lambda: win.store.get(win.left.army, "defender", win.left.army.labels[i]).included  # noqa: E731
        before = as_defender()
        win.left.toggle_unit(i)                                             # one of his units, a test of its own
        self.assertIn("with the tests you give them", win.swing_note.text())
        atts, defs, default = win.specs_for("theirs")
        self.assertFalse(default)
        self.assertEqual([a.name for a in atts], [win.left.army.labels[i]])
        self.assertEqual(len(defs), 2)                                      # yours: none ticked here, nothing selected
        self.assertTrue(win.left.plan(i).included)
        self.assertEqual(as_defender(), before)                            # your swing's ticks: its own
        win.set_swing("yours")
        self.assertEqual(win.left.army.path, self.selection.attacker.path)

    def test_cancel(self):
        self.plan_two_units()
        self.win.run()
        self.win.cancel()
        self.assertTrue(wait_until(lambda: not self.win._running, 60))
        self.assertIn("Cancelled", self.win.status.text())
        self.assertTrue(self.win.run_btn.isEnabled())


if __name__ == "__main__":
    unittest.main()

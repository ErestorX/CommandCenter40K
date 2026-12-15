"""Engagement Optimizer: pit every selected attacking unit against every selected defending unit, over each
unit's own list of tests (selections among what UWUr offers it), then explore the results."""
from __future__ import annotations

import time
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QProgressBar, QSizePolicy, QVBoxLayout

from command_center.analysis.plan import (ATTACKER, CHARGED, DEFENDER, FIGHT, PHASES, SHOOTING, PlanStore, TestPackage,
                                          UnitPlan, active_weapons, offered_keys)
from command_center.analysis.planner import PlanInputs
from command_center.analysis.sweep import AttackerSpec, DefenderSpec, build_cases, default_workers, run_sweep
from command_center.lists.split import split_list, valid
from command_center.lists.store import SavedList
from command_center.ui.options import RuleIndex, merge_options, rule_index
from command_center.ui.registry import Selection, register_tool
from command_center.ui.split_dialog import SplitDialog
from command_center.ui.tools.optimizer.unit_panel import UnitPlanPanel
from command_center.ui.toolwindow import ToolWindow
from command_center.ui.widgets import Combo, Panel, Table, button, label
from command_center.ui.worker import Task

if TYPE_CHECKING:
    from command_center.ui.app import App

TRIALS = {"2,000 (fast)": 2_000, "5,000": 5_000, "10,000": 10_000, "20,000 (precise)": 20_000}
SAVE_DELAY = 400            # ms after the last change before the plans are saved
COUNTING = "Counting the tests…"
PLAN_TRIALS = 2_000         # trials of the army plan's own tests and sequences (at most those of the run)


def options_against(engine, mine: SavedList, others: SavedList, role: str, index: int, phase: str,
                    support: tuple = ()):
    """What UWUr offers a unit of `mine` against every unit of `others` in a phase, as one SituationOptions;
    support: the labels of the units of its list supporting it. No window is touched: a worker thread may
    run it (with an engine of its own)."""
    helpers = [mine.labels.index(u) for u in support if u in mine.labels]
    found = []
    for j in range(len(others.units)):
        own = mine.side(index, support=helpers)
        pair = (own, others.side(j)) if role == ATTACKER else (others.side(j), own)
        try:
            found.append(engine.options(*pair, phase))
        except ValueError:
            continue
    return merge_options(found)


class OptimizerWindow(ToolWindow):
    title_text = "Engagement Optimizer"

    def __init__(self, app: "App", selection: Selection, store: PlanStore | None = None):
        """store: where the units' tests are kept (the user's saved ones unless another is given)."""
        super().__init__(app, selection)
        self.store = store or PlanStore()
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.store.save)
        self._running = False
        self._cancel = False
        self._counting = False                          # the tests are being counted, on a thread of their own
        self._n_cases = 0
        self.workers = default_workers()                # every CPU: worker processes, each with an engine
        self.results = None
        self.results_splits: dict = {}                  # the units split in the run the results come from
        self.results_inputs: PlanInputs | None = None   # what the army plan of the results is made from
        self.result_windows: list = []
        self._options: dict[tuple, object] = {}        # (role, unit, phase) -> what UWUr offers it
        self._weapons: dict[tuple, list] = {}
        self._rules: dict[tuple, RuleIndex] = {}        # (role, unit) -> the texts of what it is offered
        self._support: dict[tuple, list] = {}           # (role, unit) -> the units that can support it
        self.saved = {ATTACKER: selection.attacker, DEFENDER: selection.defender}   # the lists as saved
        # the units split, per side (saved with the tests; the Field Holomap follows the plan made with them)
        self.splits = {role: valid(self.ctx.engine, army, self.store.splits(army, role))
                       for role, army in self.saved.items()}
        self.shown = {role: split_list(self.ctx.engine, army, self.splits[role]) for role, army in self.saved.items()}

        self.body = QHBoxLayout(self)
        self.body.setContentsMargins(8, 8, 8, 8)
        self.body.setSpacing(8)
        self.left = UnitPlanPanel(self, self.shown[ATTACKER], ATTACKER)
        self.right = UnitPlanPanel(self, self.shown[DEFENDER], DEFENDER)
        self.mid = self._build_middle()
        for panel in (self.left, self.mid, self.right):
            panel.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)     # thirds, whatever they hold
            self.body.addWidget(panel, 1)
        self._count_later()

    def split_units(self, panel, choices: dict[int, str] | None = None):
        """Choose a side's units to split (the dialog, unless `choices` are given): its panel is made again
        on the split list. The tests are kept per unit name: a split unit's halves have tests of their own."""
        role = panel.role
        if self._running or self._counting:
            return
        if choices is None:
            dialog = SplitDialog(self, self.ctx.engine, self.saved[role], self.splits[role])
            if dialog.exec() != QDialog.Accepted:
                return
            choices = dialog.choices
        if choices == self.splits[role]:
            return
        self.splits[role] = dict(choices)
        self.store.set_splits(self.saved[role], role, choices)
        self.shown[role] = split_list(self.ctx.engine, self.saved[role], choices)
        for cache in (self._options, self._rules, self._support):        # keyed by unit index: the places moved
            for key in [k for k in cache if k[0] == role]:
                del cache[key]
        self._weapons.clear()
        new = UnitPlanPanel(self, self.shown[role], role)
        new.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.body.replaceWidget(panel, new)
        panel.hide()
        panel.deleteLater()
        if role == ATTACKER:
            self.left = new
        else:
            self.right = new
        self._save_timer.start(SAVE_DELAY)
        self._count_later()

    # ------------------------------------------------------------------ middle column
    def _build_middle(self) -> Panel:
        f = Panel()
        col = QVBoxLayout(f)
        col.setContentsMargins(10, 10, 10, 10)
        col.setSpacing(0)
        top = QHBoxLayout()
        top.addWidget(button("← Command Center", self.back))
        top.addStretch(1)
        col.addLayout(top)
        col.addSpacing(10)
        col.addWidget(label("Engagement Optimizer", "h2"))
        col.addWidget(label("Every ticked attacker is tested against every ticked defender: each attacker test "
                            "(in each of its phases) against each defender test, as UWUr plays them. A test uses "
                            "all it selects together.", "muted", wrap=True))
        col.addSpacing(10)
        self.summary = label("", wrap=True)
        col.addWidget(self.summary)
        col.addSpacing(4)
        self.plan_tree = Table([("side", "Side"), ("unit", "Unit"), ("tests", "Tests")], [70, -220, 70], rows=10,
                               selectable=False)
        col.addWidget(self.plan_tree, 1)
        col.addSpacing(8)

        opts = QHBoxLayout()
        opts.setSpacing(6)
        opts.addWidget(label("Trials per test"))
        self.trials_box = Combo()
        self.trials_box.addItems(list(TRIALS))
        self.trials_box.setCurrentText("5,000")
        opts.addWidget(self.trials_box)
        self.workers_lbl = label(f"on {self.workers} CPU worker{'s' if self.workers > 1 else ''}")
        self.workers_lbl.setToolTip("Every CPU of this computer runs tests, each with an engine of its own.")
        opts.addWidget(self.workers_lbl)
        opts.addStretch(1)
        col.addLayout(opts)
        col.addSpacing(8)

        runbar = QHBoxLayout()
        runbar.setSpacing(6)
        self.run_btn = button("Cogitate", self.run, "accent")
        self.cancel_btn = button("Cancel", self.cancel)
        self.cancel_btn.setEnabled(False)
        self.results_btn = button("Results  →", self.open_results, "accent")
        self.results_btn.setEnabled(False)
        runbar.addWidget(self.run_btn)
        runbar.addWidget(self.cancel_btn)
        runbar.addStretch(1)
        runbar.addWidget(self.results_btn)
        col.addLayout(runbar)
        col.addSpacing(6)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        col.addWidget(self.progress)
        col.addSpacing(2)
        self.status = label("", "muted", wrap=True)
        col.addWidget(self.status)
        return f

    # ------------------------------------------------------------------ plans
    def plans_changed(self, save: bool = True):
        if save:
            self._save_timer.start(SAVE_DELAY)
        if self._counting:                  # counted when what they need is known (_counted)
            return
        atts, defs = self.build_specs()
        n = len(build_cases(atts, defs))
        self.summary.setText(f"{len(atts)} attacker(s) × {len(defs)} defender(s)  →  {n:,} tests")
        t = self.plan_tree
        t.clear_rows()
        for a in atts:
            t.add_row(("Attacker", a.name, sum(len(v) for v in a.tests.values())))
        for d in defs:
            t.add_row(("Defender", d.name, len(d.tests[PHASES[0]])))
        if not self._running:
            self.run_btn.setEnabled(bool(n))
        self._n_cases = n

    def _count_later(self):
        """Count the tests without making the window wait: what UWUr offers each included unit in each phase
        (its tests keep only that) is asked on a thread of its own, then the tests are counted (_counted).
        Hundreds of matchups for two full lists with saved tests: seconds."""
        keys = []
        for panel in (self.left, self.right):
            for i in panel.selected_units():
                for test in panel.plan(i).tests:
                    for ph in PHASES:
                        key = (panel.role, i, ph, tuple(test.support))
                        if key not in self._options and key not in keys:
                            keys.append(key)
        if not keys:
            self.plans_changed(save=False)
            return
        self._counting = True
        self.summary.setText(COUNTING)
        self.run_btn.setEnabled(False)
        ctx, armies = self.ctx, {role: self._armies(role) for role in (ATTACKER, DEFENDER)}

        def work():         # another thread: nothing of the window is touched in here
            with ctx.sim_lock:
                return {k: options_against(ctx.sim_engine, *armies[k[0]], *k) for k in keys}
        task = Task(work)
        task.done.connect(self._counted)
        task.begin()

    def _counted(self, found, error):
        self._counting = False
        for key, opts in (found or {}).items():
            self._options.setdefault(key, opts)
        self.plans_changed(save=False)      # what failed is asked again here

    # ------------------------------------------------------------------ what UWUr offers
    def _armies(self, role: str) -> tuple[SavedList, SavedList]:
        """(the unit's list, the other list), as the panels show them (split)."""
        return (self.shown[ATTACKER], self.shown[DEFENDER])[::1 if role == ATTACKER else -1]

    def unit_support(self, role: str, index: int) -> list:
        """The units of a unit's list UWUr says can support it, in either phase: (label, uwur SupportOption)."""
        key = (role, index)
        if key not in self._support:
            army, found = self._armies(role)[0], {}
            for ph in PHASES:
                try:
                    offers = self.ctx.engine.support_options(army.spec, index, role, ph)
                except ValueError:
                    continue
                for o in offers:
                    have = found.setdefault(o.unit, replace(o, rules=[]))
                    have.rules += [r for r in o.rules if r.name not in {x.name for x in have.rules}]
            self._support[key] = [(army.labels[j], found[j]) for j in sorted(found)]
        return self._support[key]

    def unit_options(self, role: str, index: int, phase: str | None = None, support: tuple = ()):
        """What UWUr offers a unit in its matchups against the other list's units (all of them: its tests are
        made before its opponents are chosen), in a phase or in either; support: the labels of the units of
        its list supporting it (what they lend is offered too)."""
        support = tuple(support)
        if phase is None:
            return merge_options([o for ph in PHASES if (o := self.unit_options(role, index, ph, support))])
        key = (role, index, phase, support)
        if key not in self._options:
            self._options[key] = options_against(self.ctx.engine, *self._armies(role), role, index, phase, support)
        return self._options[key]

    def unit_rules(self, role: str, index: int) -> RuleIndex:
        """The texts of the rules a unit's options name: its own and its opponents' (every unit of the other
        list: a board state it is offered can be one of their rules')."""
        key = (role, index)
        if key not in self._rules:
            mine, others = self._armies(role)
            helpers = [mine.side(o.unit) for _, o in self.unit_support(role, index)]
            self._rules[key] = rule_index(self.ctx.engine, [mine.side(index), *helpers]
                                          + [others.side(j) for j in range(len(others.units))])
        return self._rules[key]

    def weapons(self, army: SavedList, index: int, phase: str) -> list:
        """The unit's weapons in a phase (uwur WeaponChoice), in UWUr's order."""
        key = (army.path, army.labels[index], phase)
        if key not in self._weapons:
            try:
                self._weapons[key] = self.ctx.engine.weapons(army.side(index), phase)
            except ValueError:
                self._weapons[key] = []
        return self._weapons[key]

    def build_specs(self) -> tuple[list[AttackerSpec], list[DefenderSpec]]:
        def offered(role, i, ph, test):
            support = self.unit_support(role, i)
            helpers = [o.name for u, o in support if u in test.support]
            return offered_keys(self.unit_options(role, i, ph, tuple(test.support)), role, [u for u, _ in support],
                                helpers)

        def helpers(role, i) -> dict[str, dict]:
            army = self._armies(role)[0]
            return {u: army.units[o.unit].to_dict() for u, o in self.unit_support(role, i)}

        atts: list[AttackerSpec] = []
        for i in self.left.selected_units():
            army, p = self.left.army, self.left.plan(i)
            tests = {ph: [t.within(offered(ATTACKER, i, ph, t)) for t in p.tests if ph in t.phases] for ph in PHASES}
            tests = {ph: pkgs for ph, pkgs in tests.items() if pkgs}
            weapons = {ph: active_weapons(self.weapons(army, i, ph), p, ph) for ph in tests}
            atts.append(AttackerSpec(army.labels[i], self.left.points[i], army.side(i).to_dict(), weapons, tests,
                                     helpers(ATTACKER, i)))
        defs: list[DefenderSpec] = []
        for i in self.right.selected_units():
            army, p = self.right.army, self.right.plan(i)
            tests = {ph: [t.within(offered(DEFENDER, i, ph, t)) for t in p.tests] for ph in PHASES}
            defs.append(DefenderSpec(army.labels[i], self.right.points[i], army.side(i).to_dict(), tests,
                                     helpers(DEFENDER, i)))
        return atts, defs

    def reverse_specs(self) -> tuple[list[AttackerSpec], list[DefenderSpec]]:
        """The defending units attacking ours, for the army plan (their turns, and their threat): with
        nothing selected (UWUr's default weapons), charged in the Fight phase."""
        army, mine = self.right.army, self.left.army
        atts = []
        for i in self.right.selected_units():
            weapons = {ph: active_weapons(self.weapons(army, i, ph), UnitPlan(), ph) for ph in PHASES}
            atts.append(AttackerSpec(army.labels[i], self.right.points[i], army.side(i).to_dict(), weapons,
                                     {SHOOTING: [TestPackage()], FIGHT: [TestPackage(flags=[CHARGED])]}))
        defs = [DefenderSpec(mine.labels[i], self.left.points[i], mine.side(i).to_dict(),
                             {ph: [TestPackage()] for ph in PHASES}) for i in self.left.selected_units()]
        return atts, defs

    def strat_cp(self, army: SavedList) -> dict[str, int]:
        """What each stratagem of a list costs (CP)."""
        engine, spec = self.ctx.engine, army.spec
        return {s.name: s.cp for s in [*engine.core_stratagems(), *engine.stratagems(spec.view, spec.detachments)]}

    def plan_inputs(self, cases, atts: list[AttackerSpec], defs: list[DefenderSpec], trials: int) -> PlanInputs:
        r_atts, r_defs = self.reverse_specs()
        return PlanInputs(cases, r_atts, r_defs, {a.name: a.points for a in atts}, {d.name: d.points for d in defs},
                          {d.name: d.side for d in defs}, self.strat_cp(self.left.army), self.strat_cp(self.right.army),
                          min(trials, PLAN_TRIALS))

    # ------------------------------------------------------------------ running
    def run(self):
        if self._running or self._counting:
            return
        atts, defs = self.build_specs()
        cases = build_cases(atts, defs)
        if not cases:
            return
        self._trials = trials = TRIALS.get(self.trials_box.currentText(), 5_000)
        self._run_splits = {role: dict(c) for role, c in self.splits.items()}
        self._run_inputs = self.plan_inputs(cases, atts, defs, trials)
        workers = max(1, self.workers)
        self._running, self._cancel = True, False
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self._total = len(cases)
        self.progress.setRange(0, self._total)
        self.progress.setValue(0)
        self.status.setText(f"Running {self._total:,} tests on {workers} worker(s)…")
        self._t0 = time.perf_counter()
        task = Task(lambda: None)

        ctx = self.ctx

        def work():         # another thread: the window only hears of it through the task's signals
            step, cancelled = (lambda done, total: task.step.emit(done)), (lambda: self._cancel)
            if workers > 1:                 # worker processes, each with an engine of its own
                return run_sweep(cases, trials, workers, step, cancelled)
            with ctx.sim_lock:
                return run_sweep(cases, trials, 1, step, cancelled, ctx.sim_engine)
        task.work = work
        task.step.connect(self._progressed)
        task.done.connect(self._finished)
        task.begin()

    def _progressed(self, done: int):
        if not self._running:
            return
        self.progress.setValue(done)
        el = time.perf_counter() - self._t0
        eta = f" · about {el / done * (self._total - done):.0f}s left" if done else ""
        self.status.setText(f"{done:,} / {self._total:,} tests · {el:.0f}s{eta}")

    def _finished(self, records, error):
        el = time.perf_counter() - self._t0
        self._running = False
        self.cancel_btn.setEnabled(False)
        self.run_btn.setEnabled(bool(self._n_cases))
        if error:
            self.status.setText(f"Error: {error}")
            return
        records = records or []
        self.progress.setValue(len(records))
        self.results = records
        self.results_splits = self._run_splits
        self.results_inputs = self._run_inputs
        errors = sum(bool(r.error) for r in records)
        what = "Cancelled after" if self._cancel else "Finished"
        self.status.setText(f"{what} {len(records):,} tests in {el:.1f}s ({self._trials:,} trials each)"
                            + (f" · {errors} failed" if errors else ""))
        if records:
            self.results_btn.setEnabled(True)
            self.open_results()

    def cancel(self):
        self._cancel = True
        self.status.setText("Cancelling…")

    def open_results(self):
        if not self.results:
            return None
        from command_center.ui.tools.optimizer.results import ResultsWindow
        w = ResultsWindow(self, self.results, self.selection, self.results_splits, self.results_inputs)
        self.result_windows.append(w)
        w.show()
        return w

    def closeEvent(self, event):
        self._cancel = True                 # a run under way stops at its next test
        self._save_timer.stop()
        self.store.save()
        super().closeEvent(event)


@register_tool("optimizer", "Engagement Optimizer", "Test many attackers against many defenders, each with its own tests "
               "(what UWUr offers it), then rank and compare the results.", order=20)
def open_optimizer(app: "App", selection: Selection) -> OptimizerWindow:
    return OptimizerWindow(app, selection)

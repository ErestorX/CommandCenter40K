"""Engagement Optimizer: pit every selected attacking unit against every selected defending unit, over each
unit's own list of tests (selections among what UWUr offers it), then explore the results.

Two swings, each with its own tests: your units into his (yours as attackers, his as defenders), and his into
yours (the lists' roles the other way round, switched with "Your swing" / "Their swing"). The tests of his
swing are the user's when set; else his units attack with nothing selected and yours defend with nothing
selected (specs_for)."""
from __future__ import annotations

import time
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QProgressBar, QSizePolicy, QVBoxLayout

from command_center.analysis.plan import (ATTACKER, CHARGED, DEFENDER, FIGHT, PHASES, SHOOTING, THEIRS, YOURS,
                                          PlanStore, TestPackage, UnitPlan, active_weapons, offered_keys)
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
PLAN_TRIALS = 2_000         # trials of the army plan's sequences (at most those of the run)
SWINGS = {YOURS: "Your swing", THEIRS: "Their swing"}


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
        self._options: dict[tuple, object] = {}        # (swing, role, unit, phase) -> what UWUr offers it
        self._weapons: dict[tuple, list] = {}
        self._rules: dict[tuple, RuleIndex] = {}        # (swing, role, unit) -> the texts of what it is offered
        self._support: dict[tuple, list] = {}           # (swing, role, unit) -> the units that can support it
        self.saved = {ATTACKER: selection.attacker, DEFENDER: selection.defender}   # the lists as saved
        # the units split, per side (saved with the tests; the Field Holomap follows the plan made with them)
        self.splits = {role: valid(self.ctx.engine, army, self.store.splits(army, role))
                       for role, army in self.saved.items()}
        self.shown = {role: split_list(self.ctx.engine, army, self.splits[role]) for role, army in self.saved.items()}

        self.swing = YOURS                              # the swing on show
        self.body = QHBoxLayout(self)
        self.body.setContentsMargins(8, 8, 8, 8)
        self.body.setSpacing(8)
        self.mid = self._build_middle()
        # each swing's attackers and defenders: the lists as the launcher has them, then the other way round
        self.panels = {sw: [self._panel(self._list_of(sw, ATTACKER), ATTACKER, sw),
                            self._panel(self._list_of(sw, DEFENDER), DEFENDER, sw)] for sw in (YOURS, THEIRS)}
        for w in (self.panels[YOURS][0], self.panels[THEIRS][0], self.mid, self.panels[YOURS][1],
                  self.panels[THEIRS][1]):
            self.body.addWidget(w, 1)
        self._show_swing()
        self._count_later()

    @property
    def left(self) -> UnitPlanPanel:
        """The swing on show's attackers."""
        return self.panels[self.swing][0]

    @property
    def right(self) -> UnitPlanPanel:
        return self.panels[self.swing][1]

    @staticmethod
    def _list_of(swing: str, role: str) -> str:
        """Which of the launcher's lists (ATTACKER: yours, DEFENDER: his) has this role in a swing."""
        return role if swing == YOURS else (DEFENDER if role == ATTACKER else ATTACKER)

    def _panel(self, lst: str, role: str, swing: str) -> UnitPlanPanel:
        p = UnitPlanPanel(self, self.shown[lst], role, swing)
        p.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)        # thirds, whatever they hold
        return p

    def set_swing(self, swing: str):
        """Show one swing's units and tests: yours (your units attack) or theirs (his units attack)."""
        self.swing = swing
        self._show_swing()
        self.plans_changed(save=False)

    def _show_swing(self):
        for sw, (left, right) in self.panels.items():
            left.setVisible(sw == self.swing)
            right.setVisible(sw == self.swing)
        for sw, b in self.swing_btns.items():
            b.setChecked(sw == self.swing)

    def split_units(self, panel, choices: dict[int, str] | None = None):
        """Choose a list's units to split (the dialog, unless `choices` are given): its panels (in both swings)
        are made again on the split list. The tests are kept per unit name: a split unit's halves have tests of
        their own."""
        lst = self._list_of(panel.swing, panel.role)
        if self._running or self._counting:
            return
        if choices is None:
            dialog = SplitDialog(self, self.ctx.engine, self.saved[lst], self.splits[lst])
            if dialog.exec() != QDialog.Accepted:
                return
            choices = dialog.choices
        if choices == self.splits[lst]:
            return
        self.splits[lst] = dict(choices)
        self.store.set_splits(self.saved[lst], lst, choices)
        self.shown[lst] = split_list(self.ctx.engine, self.saved[lst], choices)
        for cache in (self._options, self._rules, self._support):        # keyed by unit index: the places moved
            cache.clear()
        self._weapons.clear()
        for sw, pair in self.panels.items():
            for k, old in enumerate(pair):
                if self._list_of(sw, old.role) != lst:
                    continue
                new = self._panel(lst, old.role, sw)
                new.setVisible(sw == self.swing)
                self.body.replaceWidget(old, new)
                old.hide()
                old.deleteLater()
                pair[k] = new
        self._save_timer.start(SAVE_DELAY)
        self._count_later()

    # ------------------------------------------------------------------ middle column
    def _build_middle(self) -> Panel:
        f = Panel()
        col = QVBoxLayout(f)
        col.setContentsMargins(10, 10, 10, 10)
        col.setSpacing(0)
        top = QHBoxLayout()
        from command_center.ui.bridge_host import servitor_button
        top.addWidget(button("← Command Center", self.back))
        top.addWidget(servitor_button(self))
        top.addStretch(1)
        col.addLayout(top)
        col.addSpacing(10)
        col.addWidget(label("Engagement Optimizer", "h2"))
        col.addWidget(label("Every ticked attacker is tested against every ticked defender: each attacker test "
                            "(in each of its phases) against each defender test, as UWUr plays them. A test uses "
                            "all it selects together. Two swings: your units into theirs, and theirs into yours, each "
                            "with its own tests.", "muted", wrap=True))
        col.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.swing_btns = {}
        for sw, text in SWINGS.items():
            b = button(text, lambda sw=sw: self.set_swing(sw))
            b.setCheckable(True)
            row.addWidget(b)
            self.swing_btns[sw] = b
        row.addStretch(1)
        col.addLayout(row)
        self.swing_note = label("", "muted", wrap=True)
        col.addWidget(self.swing_note)
        col.addSpacing(8)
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
        specs = {sw: self.specs_for(sw) for sw in SWINGS}
        counts = {sw: len(build_cases(a, d)) for sw, (a, d, _) in specs.items()}
        lines = []
        for sw, (a, d, default) in specs.items():
            lines.append(f"{SWINGS[sw]}{' (with nothing selected)' if default else ''}: {len(a)} attacker(s) × "
                         f"{len(d)} defender(s)  →  {counts[sw]:,} tests")
        self.summary.setText("\n".join(lines))
        default = specs[THEIRS][2]
        self.swing_note.setText(
            "" if self.swing == YOURS else
            ("Not set yet: their units attack with nothing selected (those better in melee than at shooting "
             "charge), yours defend with nothing selected. Tick their units here and give them tests (and yours "
             "defender tests) to make it yours." if default else
             "Their units attack yours with the tests you give them; your units defend with theirs."))
        atts, defs, _ = specs[self.swing]
        t = self.plan_tree
        t.clear_rows()
        for a in atts:
            t.add_row(("Attacker", a.name, sum(len(v) for v in a.tests.values())))
        for d in defs:
            t.add_row(("Defender", d.name, len(d.tests[PHASES[0]])))
        n = counts[YOURS] + counts[THEIRS]
        if not self._running:
            self.run_btn.setEnabled(bool(counts[YOURS]))
        self._n_cases = n

    def _count_later(self):
        """Count the tests without making the window wait: what UWUr offers each included unit in each phase
        (its tests keep only that) is asked on a thread of its own, then the tests are counted (_counted).
        Hundreds of matchups for two full lists with saved tests: seconds."""
        keys = []
        for panel in (p for pair in self.panels.values() for p in pair):
            for i in panel.selected_units():
                for test in panel.plan(i).tests:
                    for ph in PHASES:
                        key = (panel.swing, panel.role, i, ph, tuple(test.support))
                        if key not in self._options and key not in keys:
                            keys.append(key)
        if not keys:
            self.plans_changed(save=False)
            return
        self._counting = True
        self.summary.setText(COUNTING)
        self.run_btn.setEnabled(False)
        ctx = self.ctx
        armies = {(sw, role): self._armies(role, sw) for sw in SWINGS for role in (ATTACKER, DEFENDER)}

        def work():         # another thread: nothing of the window is touched in here
            with ctx.sim_lock:
                return {k: options_against(ctx.sim_engine, *armies[k[0], k[1]], *k[1:]) for k in keys}
        task = Task(work)
        task.done.connect(self._counted)
        task.begin()

    def _counted(self, found, error):
        self._counting = False
        for key, opts in (found or {}).items():
            self._options.setdefault(key, opts)
        self.plans_changed(save=False)      # what failed is asked again here

    # ------------------------------------------------------------------ what UWUr offers
    def _armies(self, role: str, swing: str | None = None) -> tuple[SavedList, SavedList]:
        """(the unit's list, the other list) of a role in a swing (the one on show), as the panels show them
        (split)."""
        swing = swing or self.swing
        return self.shown[self._list_of(swing, role)], self.shown[self._list_of(swing, ATTACKER if role == DEFENDER
                                                                                else DEFENDER)]

    def unit_support(self, role: str, index: int, swing: str | None = None) -> list:
        """The units of a unit's list UWUr says can support it, in either phase: (label, uwur SupportOption)."""
        swing = swing or self.swing
        key = (swing, role, index)
        if key not in self._support:
            army, found = self._armies(role, swing)[0], {}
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

    def unit_options(self, role: str, index: int, phase: str | None = None, support: tuple = (),
                     swing: str | None = None):
        """What UWUr offers a unit in its matchups against the other list's units (all of them: its tests are
        made before its opponents are chosen), in a phase or in either; support: the labels of the units of
        its list supporting it (what they lend is offered too); swing: the one on show unless given."""
        support, swing = tuple(support), swing or self.swing
        if phase is None:
            return merge_options([o for ph in PHASES if (o := self.unit_options(role, index, ph, support, swing))])
        key = (swing, role, index, phase, support)
        if key not in self._options:
            self._options[key] = options_against(self.ctx.engine, *self._armies(role, swing), role, index, phase,
                                                 support)
        return self._options[key]

    def unit_rules(self, role: str, index: int, swing: str | None = None) -> RuleIndex:
        """The texts of the rules a unit's options name: its own and its opponents' (every unit of the other
        list: a board state it is offered can be one of their rules')."""
        swing = swing or self.swing
        key = (swing, role, index)
        if key not in self._rules:
            mine, others = self._armies(role, swing)
            helpers = [mine.side(o.unit) for _, o in self.unit_support(role, index, swing)]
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

    def build_specs(self, swing: str | None = None) -> tuple[list[AttackerSpec], list[DefenderSpec]]:
        """A swing's (the one on show unless given) attackers and defenders, with their tests."""
        swing = swing or self.swing
        left, right = self.panels[swing]

        def offered(role, i, ph, test):
            support = self.unit_support(role, i, swing)
            helpers = [o.name for u, o in support if u in test.support]
            return offered_keys(self.unit_options(role, i, ph, tuple(test.support), swing), role,
                                [u for u, _ in support], helpers)

        def helpers(role, i) -> dict[str, dict]:
            army = self._armies(role, swing)[0]
            return {u: army.units[o.unit].to_dict() for u, o in self.unit_support(role, i, swing)}

        atts: list[AttackerSpec] = []
        for i in left.selected_units():
            army, p = left.army, left.plan(i)
            tests = {ph: [t.within(offered(ATTACKER, i, ph, t)) for t in p.tests if ph in t.phases] for ph in PHASES}
            tests = {ph: pkgs for ph, pkgs in tests.items() if pkgs}
            weapons = {ph: active_weapons(self.weapons(army, i, ph), p, ph) for ph in tests}
            atts.append(AttackerSpec(army.labels[i], left.points[i], army.side(i).to_dict(), weapons, tests,
                                     helpers(ATTACKER, i)))
        defs: list[DefenderSpec] = []
        for i in right.selected_units():
            army, p = right.army, right.plan(i)
            tests = {ph: [t.within(offered(DEFENDER, i, ph, t)) for t in p.tests] for ph in PHASES}
            defs.append(DefenderSpec(army.labels[i], right.points[i], army.side(i).to_dict(), tests,
                                     helpers(DEFENDER, i)))
        return atts, defs

    def reverse_specs(self) -> tuple[list[AttackerSpec], list[DefenderSpec]]:
        """His swing when it isn't set: the units of his ticked in your swing attacking yours, with nothing
        selected (UWUr's default weapons), charged in the Fight phase; yours defending with nothing selected."""
        mine, his = self.panels[YOURS]
        atts = []
        for i in his.selected_units():
            weapons = {ph: active_weapons(self.weapons(his.army, i, ph), UnitPlan(), ph) for ph in PHASES}
            atts.append(AttackerSpec(his.army.labels[i], his.points[i], his.army.side(i).to_dict(), weapons,
                                     {SHOOTING: [TestPackage()], FIGHT: [TestPackage(flags=[CHARGED])]}))
        defs = [DefenderSpec(mine.army.labels[i], mine.points[i], mine.army.side(i).to_dict(),
                             {ph: [TestPackage()] for ph in PHASES}) for i in mine.selected_units()]
        return atts, defs

    def specs_for(self, swing: str) -> tuple[list[AttackerSpec], list[DefenderSpec], bool]:
        """A swing's attackers and defenders, and whether his swing is made of the defaults (reverse_specs: none
        of his units ticked as attackers in it). Your units with no defender test ticked defend with nothing
        selected."""
        atts, defs = self.build_specs(swing)
        if swing == YOURS:
            return atts, defs, False
        r_atts, r_defs = self.reverse_specs()
        default = not atts
        return (r_atts if default else atts), (defs or r_defs), default

    def strat_cp(self, army: SavedList) -> dict[str, int]:
        """What each stratagem of a list costs (CP)."""
        return {s.name: s.cp for s in self._stratagems(army)}

    def _stratagems(self, army: SavedList) -> list:
        engine, spec = self.ctx.engine, army.spec
        return [*engine.core_stratagems(), *engine.stratagems(spec.view, spec.detachments)]

    def strat_durations(self, army: SavedList) -> tuple[set[str], set[str]]:
        """A list's stratagems one use of which covers a unit's shooting and fight in a turn (played in a phase it
        may be: Instant of Grace, until the next Command phase), and those lasting for one attacking unit
        (Armour of Contempt), from UWUr's reading of their durations."""
        from uwur.api import catalog
        lasting, one_attack = set(), set()
        for st in self._stratagems(army):
            lasts = catalog.duration(st)
            if lasts == "attack":
                one_attack.add(st.name)
            for ph in st.phases:
                for turn in ("your", "opponent"):
                    covered = catalog.covers(lasts, ph, turn)
                    if any({(t, "shooting"), (t, "fight")} <= covered for t in ("your", "opponent")):
                        lasting.add(st.name)
        return lasting, one_attack

    def gather(self, trials: int) -> PlanInputs:
        """Both swings' tests, and what the army plan needs besides."""
        atts, defs, _ = self.specs_for(YOURS)
        cases = build_cases(atts, defs, YOURS)
        r_atts, r_defs, default = self.specs_for(THEIRS)
        cases += build_cases(r_atts, r_defs, THEIRS, len(cases))
        (our_lasting, our_one), (their_lasting, their_one) = (self.strat_durations(self.saved[ATTACKER]),
                                                              self.strat_durations(self.saved[DEFENDER]))
        return PlanInputs(cases, {**{d.name: d.points for d in r_defs}, **{a.name: a.points for a in atts}},
                          {**{a.name: a.points for a in r_atts}, **{d.name: d.points for d in defs}},
                          {**{d.name: d.side for d in r_defs}, **{a.name: a.side for a in atts}},
                          {**{a.name: a.side for a in r_atts}, **{d.name: d.side for d in defs}},
                          self.strat_cp(self.saved[ATTACKER]), self.strat_cp(self.saved[DEFENDER]), our_lasting,
                          their_lasting, our_one, their_one, default, min(trials, PLAN_TRIALS))

    # ------------------------------------------------------------------ running
    def run(self):
        if self._running or self._counting:
            return
        self._trials = trials = TRIALS.get(self.trials_box.currentText(), 5_000)
        inputs = self.gather(trials)
        cases = inputs.cases
        if not any(c.direction == YOURS for c in cases):
            return
        self._run_splits = {role: dict(c) for role, c in self.splits.items()}
        self._run_inputs = inputs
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

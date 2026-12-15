"""Results explorer for the Engagement Optimizer: army plan, matrix, rankings and a table, with filters and hideable
data points. Every view reads the same ResultSet, so hiding or filtering applies everywhere.
The matrix and rankings show one phase, or the total of both (Shooting + Fight).

The army plan (analysis/planner.py) is made on a thread of its own when the window opens, and again on
"Make the plan": it runs tests of its own (the second round, his turns), kept for the next plan."""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QSlider, QSpinBox, QSplitter, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from command_center.analysis.army_plans import PlanEntry, PlanTarget, SavedPlan, units_of
from command_center.lists.split import to_json
from command_center.analysis.planner import Cancelled, PlanInputs, Planner, Settings, score
from command_center.analysis.results import ATT_MODES, DEF_MODES, DIMS, METRICS, PHASE_VIEWS, TOTAL, Agg, ResultSet
from command_center.analysis.sweep import TestRecord, run_sweep, to_csv
from command_center.ui.charts import INK_3, SLOTS, BarChart, BarItem, Heatmap, StemChart
from command_center.ui.screen import screen_height
from command_center.ui.theme import C
from command_center.ui.widgets import Combo, Panel, Table, button, label
from command_center.ui.worker import Task

if TYPE_CHECKING:
    from command_center.ui.registry import Selection
    from command_center.ui.tools.optimizer.window import OptimizerWindow

PHASE_COLOR = {"Shooting": SLOTS[0], "Fight": SLOTS[1]}
LEGEND = [("Shooting", SLOTS[0]), ("Fight", SLOTS[1])]
MIXED = INK_3
PLAN, MATRIX, INTO, FROM, TABLE = range(5)        # the tabs, in their order
STATUS_TIP = ("Unanswered: none of your units does much to it, even buffed · Under-answered: not dealt with in "
              "two rounds · Buff-dependent: dealt with only with stratagems · Fragile: only one of your units can "
              "deal with it · Overcommitted: little value, much sent at it · Answered")
FILTERS_WIDTH = 290         # the filters' panel, to begin with: its edge can be dragged


def _inv(d: dict[str, str]) -> dict[str, str]:
    return {v: k for k, v in d.items()}


def _tab(margin: int = 8) -> tuple[QWidget, QVBoxLayout]:
    tab = QWidget()
    col = QVBoxLayout(tab)
    col.setContentsMargins(margin, margin, margin, margin)
    col.setSpacing(0)
    return tab, col


class ResultsWindow(QWidget):
    def __init__(self, parent: "OptimizerWindow", records: list[TestRecord], selection: "Selection",
                 splits: dict | None = None, inputs: PlanInputs | None = None):
        """splits: the units split in the run the records come from, per role (index -> rule): saved with
        the army plan, for the Field Holomap to split them too; inputs: what the army plan is made from
        (None: no plan)."""
        super().__init__(parent, Qt.Window)             # a window of its own, above the Optimizer's
        self.setWindowTitle(f"Command Center 40K — Engagement Optimizer results ({len(records):,} tests)")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setMinimumWidth(1100)
        screen_height(self, 1500, parent)
        self.rs = ResultSet(records)
        self.all_records = records                  # with the variants the plan needs (TestRecord.implicit)
        self.inputs = inputs
        self.ctx, self.workers = parent.ctx, parent.workers
        self.plan = None
        self._planning = self._closing = False
        self._plan_cache: dict = {}                 # the plan's own tests, kept for the next plan
        self.selection = selection
        self.splits = {role: to_json(c) for role, c in (splits or {}).items() if c}
        self.plans = parent.ctx.army_plans          # the army plan is saved there for other windows
        saved = self.plans.get(selection.attacker.path, selection.defender.path)
        self._saved = saved.settings if saved else {}   # reopening starts from the saved plan's settings
        self.settings = Settings.from_dict(self._saved)
        self.pair_selected: tuple[str, str] | None = None
        self._ready = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 10)
        outer.setSpacing(8)

        # ---- top bar -------------------------------------------------------------------------
        top = QHBoxLayout()
        top.setSpacing(4)

        def choice(text: str, values: list[str], chosen: str) -> Combo:
            top.addWidget(label(text))
            cb = Combo()
            cb.addItems(values)
            cb.setCurrentText(chosen)
            cb.activated.connect(lambda _i: self.refresh())
            top.addWidget(cb)
            top.addSpacing(10)
            return cb
        self.phase_view = choice("Phase", list(PHASE_VIEWS.values()),
                                 PHASE_VIEWS.get(self._saved.get("phase"), PHASE_VIEWS[TOTAL]))
        self.metric_box = choice("Metric", [m.label for m in METRICS.values()], METRICS["dmg_mean"].label)
        self.att_mode = choice("Attacker tests", list(ATT_MODES.values()),
                               ATT_MODES.get(self._saved.get("attacker_tests"), ATT_MODES["best"]))
        self.def_mode = choice("Defender tests", list(DEF_MODES.values()),
                               DEF_MODES.get(self._saved.get("defender_tests"), DEF_MODES["mean"]))
        top.addStretch(1)
        self.count_lbl = label("", "muted")
        top.addWidget(self.count_lbl)
        top.addSpacing(10)
        self.unhide_btn = button("Show hidden", self.unhide)
        top.addWidget(self.unhide_btn)
        top.addWidget(button("Export CSV…", self.export))
        outer.addLayout(top)

        # ---- body: filters | views ---------------------------------------------------------------
        body = QSplitter(Qt.Horizontal)
        outer.addWidget(body, 1)
        side = Panel()
        col = QVBoxLayout(side)
        col.setContentsMargins(8, 8, 8, 8)
        col.setSpacing(0)
        col.addWidget(label("Filters", "h2"))
        col.addWidget(label("Click to include / exclude", "muted"))
        col.addSpacing(4)
        self.filters = QTreeWidget()
        self.filters.setHeaderHidden(True)
        self.filters.setSelectionMode(QTreeWidget.NoSelection)
        self.filters.setFocusPolicy(Qt.NoFocus)
        self.filters.itemClicked.connect(lambda item, _col: self.toggle_filter(*item.data(0, Qt.UserRole)))
        col.addWidget(self.filters, 1)
        body.addWidget(side)

        self.nb = QTabWidget()
        body.addWidget(self.nb)
        body.setStretchFactor(1, 1)                     # the views take what a wider window adds
        body.setSizes([FILTERS_WIDTH, 10 * FILTERS_WIDTH])
        self._build_plan_tab()
        self._build_matrix_tab()
        self._build_rank_tab("into")
        self._build_rank_tab("from")
        self._build_table_tab()
        self.nb.currentChanged.connect(lambda _i: self.refresh())

        self._fill_filters()
        self._ready = True
        self.refresh()
        self.make_plan()

    # ------------------------------------------------------------------ settings
    @property
    def metric_key(self) -> str:
        return next(k for k, m in METRICS.items() if m.label == self.metric_box.currentText())

    @property
    def phase(self) -> str:
        return _inv(PHASE_VIEWS)[self.phase_view.currentText()]

    @property
    def am(self) -> str:
        return _inv(ATT_MODES)[self.att_mode.currentText()]

    @property
    def dm(self) -> str:
        return _inv(DEF_MODES)[self.def_mode.currentText()]

    # ------------------------------------------------------------------ filters
    def _fill_filters(self):
        t = self.filters
        t.clear()
        self._filter_items: dict[tuple, QTreeWidgetItem] = {}
        bold = QFont(t.font())
        bold.setBold(True)
        for dim, title in DIMS.items():
            head = self._filter_items[dim, None] = QTreeWidgetItem([title])
            head.setData(0, Qt.UserRole, (dim, None))
            head.setFont(0, bold)
            t.addTopLevelItem(head)
            for v in self.rs.values(dim):
                item = self._filter_items[dim, v] = QTreeWidgetItem([v])
                item.setToolTip(0, v)                   # in full: a test's name is often wider than the panel
                item.setData(0, Qt.UserRole, (dim, v))
                head.addChild(item)
            head.setExpanded(True)
        self._paint_filters()

    def _paint_filters(self):
        for dim, title in DIMS.items():
            vals = self.rs.values(dim)
            ex = self.rs.excluded[dim]
            mark = "☑" if not ex else ("☐" if len(ex) >= len(vals) else "◐")
            self._filter_items[dim, None].setText(0, f"{mark}  {title}")
            for v in vals:
                on = v not in ex
                item = self._filter_items[dim, v]
                item.setText(0, f"{'☑' if on else '☐'}  {v}")
                item.setForeground(0, QColor(C["ink"] if on else C["dim"]))

    def toggle_filter(self, dim: str, value: str | None):
        """Include or exclude a value of a filter; with no value, every value of the filter at once."""
        ex = self.rs.excluded[dim]
        if value is not None:
            ex.symmetric_difference_update({value})
        elif ex:
            ex.clear()
        else:
            ex.update(self.rs.values(dim))
        self._paint_filters()
        self.refresh()

    # ------------------------------------------------------------------ hiding
    def hide_records(self, records: list[TestRecord]):
        self.rs.hidden.update(r.id for r in records)
        self.refresh()

    def unhide(self):
        self.rs.hidden.clear()
        self.refresh()

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export the tests shown", "optimizer_results.csv", "CSV (*.csv)")
        if path:
            to_csv(self.rs.visible(), path)

    # ------------------------------------------------------------------ army plan tab
    MU_STEP = 10            # the value slider moves by this many percent

    def _build_plan_tab(self):
        tab, col = _tab()
        self.nb.addTab(tab, "Army plan")
        col.addWidget(label("Army plan: two battle rounds, from your turn", "h2"))
        col.addWidget(label(
            "Your turns: each unit gets a target to shoot and one to charge, and your stratagems are spent within "
            "your CP, each once per phase, where they change the most. Every enemy unit is targeted first if you "
            "have the units for it, then the value removed counts. Your opponent answers with his defensive "
            "stratagems within his CP. Their turns: his units, as your turn left them, attack yours. Charges and "
            "cover are weighed by their likelihood; the turns are played by UWUr, damage carried over. Uses the "
            "tests that pass the filters and aren't hidden.", "muted", wrap=True))
        col.addSpacing(6)
        s = self.settings
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(label("A unit's value:  its points"))
        self.mu_slider = QSlider(Qt.Horizontal)                 # one notch per step: it can only stand on a step
        self.mu_slider.setRange(0, 100 // self.MU_STEP)
        self.mu_slider.setPageStep(1)
        self.mu_slider.setFixedWidth(200)
        self.mu_slider.setValue(round(100 * (1 - s.mu) / self.MU_STEP))
        self.mu_slider.valueChanged.connect(lambda _v: self._settings_changed())
        self.mu_slider.setToolTip("What a unit removes of the other army, weighted by the value of what it removes "
                                  "(both armies' values made from each other), against its points")
        row.addWidget(self.mu_slider)
        row.addWidget(label("its value in this game"))
        self.mu_lbl = label("", "muted")
        row.addWidget(self.mu_lbl)
        row.addStretch(1)
        col.addLayout(row)
        col.addSpacing(4)

        def spin(lo, hi, value, suffix="", tip=""):
            sb = QSpinBox()
            sb.setRange(lo, hi)
            sb.setValue(value)
            sb.setSuffix(suffix)
            sb.setToolTip(tip)
            sb.valueChanged.connect(lambda _v: self._settings_changed())
            return sb
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(label("CP at the start"))
        self.cp_start = spin(0, 20, s.cp_start, tip="Both sides' CP for fighting when the plan starts")
        row.addWidget(self.cp_start)
        row.addWidget(label("gained per round"))
        self.cp_gain = spin(0, 10, s.cp_gain)
        row.addWidget(self.cp_gain)
        row.addWidget(label("spent elsewhere per round"))
        self.cp_other = spin(0, 10, s.cp_other, tip="On mobility, actions...: not on the fight")
        row.addWidget(self.cp_other)
        row.addStretch(1)
        col.addLayout(row)
        col.addSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(label("Likelihood: charge"))
        self.p_charge = spin(0, 100, round(100 * s.charged), "%", "A test that has charged: how often the charge is made")
        row.addWidget(self.p_charge)
        row.addWidget(label("cover"))
        self.p_cover = spin(0, 100, round(100 * s.cover), "%", "A defender test in cover (not MONSTER / VEHICLE)")
        row.addWidget(self.p_cover)
        row.addWidget(label("cover (monster, vehicle)"))
        self.p_cover_big = spin(0, 100, round(100 * s.cover_big), "%")
        row.addWidget(self.p_cover_big)
        row.addStretch(1)
        col.addLayout(row)
        col.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.plan_btn = button("Make the plan", self.make_plan, "accent")
        row.addWidget(self.plan_btn)
        self.plan_status = label("", "muted", wrap=True)
        row.addWidget(self.plan_status, 1)
        col.addLayout(row)
        self.plan_summary = label("", wrap=True)
        col.addWidget(self.plan_summary)
        col.addSpacing(4)

        self.plan_tabs = QTabWidget()
        col.addWidget(self.plan_tabs, 1)
        def table(columns, widths):
            t = Table([c[:2] for c in columns], widths, rows=8, selectable=False)
            for i, c in enumerate(columns):
                if len(c) > 2:
                    t.headerItem().setToolTip(i, c[2])
            return t
        self.plan_turns = table([("turn", "Turn"), ("unit", "Unit"), ("shoot", "Shoots"),
                                 ("fight", "Charges / fights"), ("strat", "Stratagems")], [140, -230, -230, -230, -200])
        self.plan_tabs.addTab(self.plan_turns, "By turn")
        self.plan_units = table([
            ("unit", "Unit"), ("pts", "Pts"), ("value", "Value", "Its value in this plan (points, or this game's)"),
            ("status", "Status", STATUS_TIP),
            ("answer", "Round 1", "What your first turn does to it: share removed and chance to destroy it, mixed"),
            ("r1", "Gone R1", "The chance it is destroyed by the end of round 1"),
            ("r2", "Gone R2", "... by the end of round 2"),
            ("ideal", "Best alone", "The most any one of your units does to it alone, stratagems bought"),
            ("nobuy", "No CP", "What your first turn does to it with no stratagem"),
            ("red", "Answers", "How many of your units deal with it alone (half of it, at least)"),
            ("profile", "Profile")],
            [-220, 44, 52, 128, 64, 66, 66, 76, 56, 64, -200])
        self.plan_tabs.addTab(self.plan_units, "Their units")
        self.plan_profiles = table([("profile", "Profile"), ("units", "Units"),
                                    ("best", "Best alone", "The most any one of your units does to one of them"),
                                    ("gone", "Gone", "The best chance one of them is destroyed by the end"),
                                    ("status", "Statuses")], [-240, -320, 84, 60, -200])
        self.plan_tabs.addTab(self.plan_profiles, "Profiles")
        self.plan_mine = table([
            ("unit", "Unit"), ("pts", "Pts"), ("value", "Value", "Its value in this plan (points, or this game's)"),
            ("does", "In the plan", "The value your first turn loses without it"),
            ("best", "Alone, at best", "The most value it removes alone, on its best target"),
            ("regret", "Regret", "Alone at best, less what it does in the plan: sent to cover a gap"),
            ("edge", "Edge", "On its main target: how much more it does than your next best unit")],
            [-240, 46, 56, 90, 110, 70, 70])
        self.plan_tabs.addTab(self.plan_mine, "Your units")
        self._show_mu()

    def _show_mu(self):
        self.mu_lbl.setText(f"{round(100 * self.read_settings().mu)}% points")

    def read_settings(self) -> Settings:
        return Settings(mu=1 - self.mu_slider.value() * self.MU_STEP / 100, cp_start=self.cp_start.value(),
                        cp_gain=self.cp_gain.value(), cp_other=self.cp_other.value(),
                        charged=self.p_charge.value() / 100, cover=self.p_cover.value() / 100,
                        cover_big=self.p_cover_big.value() / 100)

    def _settings_changed(self):
        self._show_mu()
        if self.plan:
            self.plan_status.setText("The settings changed: make the plan again to use them.")

    def _visible_key(self) -> tuple:
        return tuple(sorted(r.id for r in self.rs.visible()))

    def make_plan(self):
        """Make the army plan on a thread of its own (it runs tests of its own: the second round, his turns)."""
        if self._planning or not self.inputs:
            if not self.inputs:
                self.plan_status.setText("No army plan for these results: run the tests again.")
            return
        vis = self.rs.visible()
        mine = {a for a in (r.attacker for r in vis)}
        his = {d for d in (r.defender for r in vis)}
        if not mine or not his:
            self.plan_status.setText("Nothing to plan: all tests are filtered out or hidden.")
            return
        inp = replace(self.inputs, mine={u: p for u, p in self.inputs.mine.items() if u in mine},
                      his={u: p for u, p in self.inputs.his.items() if u in his},
                      reverse_atts=[a for a in self.inputs.reverse_atts if a.name in his],
                      reverse_defs=[d for d in self.inputs.reverse_defs if d.name in mine])
        allowed = ({(r.attacker, r.phase, r.att_key) for r in vis}, {(r.defender, r.phase, r.def_key) for r in vis})
        settings = self.read_settings()
        ctx, workers, records, cache = self.ctx, self.workers, self.all_records, self._plan_cache
        self._planning = True
        self._plan_for = self._visible_key()
        self.plan_btn.setEnabled(False)
        self.plan_status.setText("Planning…")
        task = Task(lambda: None)

        def run_cases(cases):
            if workers > 1:
                return run_sweep(cases, inp.trials, workers, cancelled=lambda: self._closing)
            with ctx.sim_lock:
                return run_sweep(cases, inp.trials, 1, cancelled=lambda: self._closing, engine=ctx.sim_engine)

        def run_sequence(defender, attacks, trials, seed):
            with ctx.sim_lock:
                return ctx.sim_engine.sequence(defender, attacks, trials, seed)

        def profile(side):
            from uwur.api import Side
            with ctx.sim_lock:
                return ctx.sim_engine.profile(Side.from_dict(side))

        def work():         # another thread: the window only hears of it through the task's signals
            planner = Planner(inp, records, settings, run_cases, run_sequence, profile,
                              progress=task.step.emit, cancelled=lambda: self._closing, cache=cache, allowed=allowed)
            return planner.run()
        task.work = work
        task.step.connect(self._plan_progress)
        task.done.connect(self._planned)
        task.begin()

    def _plan_progress(self, text):
        self.plan_status.setText(f"Planning… {text}")

    def _planned(self, plan, error):
        self._planning = False
        self.plan_btn.setEnabled(True)
        if error:
            if not isinstance(error, Cancelled):
                self.plan_status.setText(f"The plan failed: {error}")
            return
        self.plan = plan
        self.settings = plan.settings
        self.plan_status.setText("Some sequences failed (estimated instead): " + "; ".join(plan.errors[:3])
                                 if plan.errors else "")
        self._show_plan()
        self._save_plan(plan)

    def _show_plan(self):
        plan = self.plan
        if not plan:
            return
        rep = plan.report
        cp = " + ".join(str(c) for c in rep["cp"])
        their_cp = " + ".join(str(c) for c in rep["enemy_cp"])
        gaps = [p["profile"] for p in rep["profiles"] if p["gap"]]
        self.plan_summary.setText(
            f"Value removed {rep['removed']:.0f} · value lost {rep['lost']:.0f} (two rounds) · your CP {cp} · "
            f"his CP answering {their_cp}" + (f"\nProfiles left poorly dealt with: {'; '.join(gaps)}" if gaps else ""))
        pct = lambda v: f"{v:.0%}"                      # noqa: E731
        t = self.plan_turns
        t.clear_rows()
        for turn in plan.turns:
            name = f"Round {turn.round} · {'yours' if turn.side == 'ours' else 'theirs'}"
            units = dict.fromkeys(u for u, _ in turn.choice)
            for u in units:
                shoot, fight = turn.choice.get((u, "shooting")), turn.choice.get((u, "fight"))
                strats = [f"{x} ({o.phase})" for o in (shoot, fight) if o for x in o.strats]
                t.add_row((name, u, shoot.target if shoot else "–", fight.target if fight else "–", ", ".join(strats)),
                          color=None if turn.side == "ours" else C["muted"])
            for (d, ph), rr in sorted(turn.response.items()):
                t.add_row((f"Round {turn.round} · answer", d, "", "", f"{', '.join(rr)} ({ph})"), color=C["warn"])
        t = self.plan_units
        t.clear_rows()
        bad = {"Unanswered", "Under-answered"}
        for u in sorted(rep["units"], key=lambda u: -u["value"]):
            gone = u["gone"] + [0.0] * (2 - len(u["gone"]))
            t.add_row((u["unit"], u["points"], f"{u['value']:.0f}", u["status"], pct(u["answer"]), pct(gone[0]),
                       pct(gone[1]), pct(u["ideal"]), pct(u["without_buys"]), u["redundancy"], u["profile"]),
                      color=C["warn"] if u["status"] in bad else (C["muted"] if u["status"] == "Answered" else None))
        t = self.plan_profiles
        t.clear_rows()
        for p in rep["profiles"]:
            t.add_row((p["profile"], ", ".join(p["units"]), pct(p["best"]), pct(p["gone"]), ", ".join(p["statuses"])),
                      color=C["warn"] if p["gap"] else None)
        t = self.plan_mine
        t.clear_rows()
        for m in sorted(rep["mine"], key=lambda m: -m["contribution"]):
            t.add_row((m["unit"], m["points"], f"{m['value']:.0f}", f"{m['contribution']:.0f}", f"{m['best']:.0f}",
                       f"{m['regret']:.0f}", "" if m["edge"] is None else f"{m['edge']:+.0%}"))

    def _save_plan(self, plan):
        """Keep the plan of this pair of lists up to date in the shared store (and on disk): each unit's 1st and
        2nd target are its first turn's, the most valuable first."""
        t1 = next((t for t in plan.turns if t.side == "ours"), None)
        entries, targeted = [], set()
        att_pts, def_pts = self.inputs.mine, self.inputs.his
        for u in plan.values_mine:
            opts = [o for (a, _), o in (t1.choice.items() if t1 else []) if a == u and o]
            ranked = sorted(opts, key=lambda o: -t1.targets[o.target].value * score(
                plan.settings.lam, *t1.targets[o.target].outcome([o.dist(())])))
            names = list(dict.fromkeys(o.target for o in ranked))[:2]
            targeted |= set(names)

            def target(d):
                share, _ = t1.targets[d].outcome([o.dist(()) for o in opts if o.target == d])
                return PlanTarget(d, units_of(d), round(share, 4),
                                  round(share * def_pts.get(d, 0) * 100 / max(1, att_pts.get(u, 0)), 2))
            entries.append(PlanEntry(u, units_of(u), *[target(d) for d in names], *[None] * (2 - len(names))))
        self.plans.put(SavedPlan(
            self.selection.attacker.path.name, self.selection.defender.path.name, entries,
            [d for d in plan.values_his if d not in targeted], plan.settings.to_dict(), splits=self.splits))

    def closeEvent(self, event):
        self._closing = True                # a plan under way stops at its next step
        super().closeEvent(event)

    # ------------------------------------------------------------------ matrix tab
    def _build_matrix_tab(self):
        tab, col = _tab()
        self.nb.addTab(tab, "Matrix")
        self.matrix_title = label("", "h2")
        col.addWidget(self.matrix_title)
        col.addWidget(label("Rows: attackers · columns: defenders. Hover for details, click a cell to list every "
                            "test behind it, right-click a cell to hide that pairing.", "muted"))
        col.addSpacing(4)
        pw = QSplitter(Qt.Vertical)
        col.addWidget(pw, 1)
        self.heat = Heatmap(on_click=self._cell_click, on_right_click=self._cell_hide)
        pw.addWidget(self.heat)
        detail, dcol = _tab(0)
        self.detail_title = label("Click a cell to see its tests.", "muted")
        dcol.addWidget(self.detail_title)
        dcol.addSpacing(2)
        self.detail = BarChart(on_click=lambda key: self.hide_records([key]))
        dcol.addWidget(self.detail, 1)
        pw.addWidget(detail)
        pw.setSizes([3000, 2000])                       # shares of the height: three fifths to the matrix
        self._matrix_cache = None

    def _refresh_matrix(self):
        m = METRICS[self.metric_key]
        atts, defs, cells = self.rs.matrix(self.metric_key, self.am, self.dm, self.phase)
        values = [[c.value if c else None for c in row] for row in cells]
        tips = [[self._cell_tip(a, d, c, m) for d, c in zip(defs, row)] for a, row in zip(atts, cells)]
        self._matrix_cache = (atts, defs, cells)
        self.matrix_title.setText(f"{self.phase_view.currentText()}: {m.label} — {self.att_mode.currentText().lower()}, "
                                  f"{self.def_mode.currentText().lower()}")
        self.heat.set_data(atts, defs, values, tips, fmt=m.fmt, caption=m.label)
        self._refresh_detail()

    @staticmethod
    def _scenario_text(r: TestRecord) -> str:
        return f"{r.phase} · {r.att_test} (vs {r.def_test})"

    @staticmethod
    def _source(agg: Agg) -> str:
        """Which test a phase value comes from."""
        if not agg.record:
            return "average of attacker tests"
        r = agg.record
        return r.att_test + (f" (vs {r.def_test})" if agg.exact else " (over defender tests)")

    def _cell_tip(self, a, d, agg: Agg | None, m) -> list[str]:
        if not agg:
            return [f"{a}  →  {d}", "no visible tests"]
        lines = [f"{a}  →  {d}", f"{m.label}: {m.fmt(agg.value)}" + (" (Shooting + Fight)" if agg.parts else "")]
        for ph, p in agg.parts.items():
            lines.append(f"  {ph}: {m.fmt(p.value)} · {self._source(p)}")
        if not agg.parts:
            lines.append(f"{agg.record.phase if agg.record else self.phase}: {self._source(agg)}")
        lines.append(f"{len(agg.records)} test(s) · click for details")
        return lines

    def _cell_click(self, i, j):
        atts, defs, _ = self._matrix_cache
        self.pair_selected = (atts[i], defs[j])
        self._refresh_detail()

    def _cell_hide(self, i, j):
        atts, defs, cells = self._matrix_cache
        if cells[i][j]:
            self.hide_records(cells[i][j].records)

    def _refresh_detail(self):
        if not self.pair_selected:
            self.detail.set_data([], empty_text="Click a cell to list its tests.")
            return
        a, d = self.pair_selected
        m = METRICS[self.metric_key]
        recs = [r for r in self.rs.visible() if r.attacker == a and r.defender == d
                and self.phase in (TOTAL, r.phase)]
        recs.sort(key=lambda r: -getattr(r, m.key))
        self.detail_title.setText(f"{a}  →  {d}: every visible test (click a bar to hide it)")
        self.detail.set_data([self._bar(r, m, f"{r.phase} · {r.att_test}", f"vs {r.def_test}") for r in recs],
                             fmt=m.fmt, legend=LEGEND, empty_text="All tests of this pairing are hidden.")

    def _bar(self, r: TestRecord, m, text: str, sub: str, key=None, value=None) -> BarItem:
        v = getattr(r, m.key) if value is None else value
        lo = getattr(r, m.lo) if m.lo and value is None else None
        hi = getattr(r, m.hi) if m.hi and value is None else None
        tip = [f"{r.attacker}  →  {r.defender}", f"{r.phase} · {r.att_test} · defender: {r.def_test}",
               f"{m.label}: {m.fmt(v)}" + (f"  (90% of games: {m.fmt(lo)}–{m.fmt(hi)})" if lo is not None else ""),
               f"damage {r.dmg_mean:.1f} · slain {r.slain_mean:.1f}/{r.models} · destroyed {r.p_wipe:.0%}",
               f"points removed {r.pts_removed:.0f} of {r.def_points} ({r.pts_per_100:.1f} per 100 pts)",
               "click to hide"]
        return BarItem(key if key is not None else r, text, v, lo, hi, PHASE_COLOR.get(r.phase, MIXED), sub, tip)

    def _agg_bar(self, agg: Agg, m, text: str, sub: str, key) -> BarItem:
        """Bar for an aggregated value; the spread is only shown when the value is one exact test."""
        bi = self._bar(agg.record, m, text, sub, key=key)
        if not agg.exact:
            bi.value, bi.lo, bi.hi = agg.value, None, None
            bi.tip[1] = f"{agg.record.phase} · {agg.record.att_test} · over {len(agg.records)} defender test(s)"
            bi.tip[2] = f"{m.label}: {m.fmt(agg.value)} (average)"
            bi.tip[3:5] = ["tests: " + ", ".join(sorted({r.def_test for r in agg.records}))]
        return bi

    def _total_bar(self, agg: Agg, m, text: str, a: str, d: str) -> BarItem:
        """Bar for a pair's Shooting + Fight total, stacked by phase."""
        whole = sum(p.value for p in agg.parts.values()) or 1.0
        prefix = {"best": "best: ", "worst": "worst: "}.get(self.am, "")
        sub = prefix + " + ".join(f"{ph} {m.fmt(p.value)}" for ph, p in agg.parts.items())
        capped = m.cap is not None and agg.value < whole - 1e-9
        tip = [f"{a}  →  {d}", f"{m.label}: {m.fmt(agg.value)} (Shooting + Fight"
                               + (", capped at the whole unit)" if capped else ")")]
        tip += [f"{ph}: {m.fmt(p.value)} · {self._source(p)}" for ph, p in agg.parts.items()]
        if all(p.record for p in agg.parts.values()):
            key = ("tests", a, d, tuple((ph, p.record.att_test) for ph, p in agg.parts.items()))
            tip.append("click to hide these tests: the next best take their place")
        else:
            key = ("pair", a, d)
            tip.append("click to hide this pairing")
        return BarItem(key, text, agg.value, color=MIXED, sublabel=sub, tip=tip,
                       segments=[(p.value / whole, PHASE_COLOR[ph]) for ph, p in agg.parts.items()])

    # ------------------------------------------------------------------ ranking tabs
    TESTS_SHOWN = {"Best": "best", "Worst": "worst", "All": None, "Average": "mean"}     # None: every test

    def _build_rank_tab(self, mode: str):
        tab, col = _tab()
        self.nb.addTab(tab, "Best attackers into…" if mode == "into" else "Best targets for…")
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(label("Defender" if mode == "into" else "Attacker"))
        pivot = Combo()
        pivot.setMinimumContentsLength(40)
        pivot.activated.connect(lambda _i: self.refresh())
        bar.addWidget(pivot)
        # the tests shown for each unit: its best, its worst, their average (the "Attacker tests" choice of
        # the top bar, which this sets and follows), or every one of them
        bar.addSpacing(12)
        bar.addWidget(label("Tests"))
        shown = Combo()
        shown.addItems(list(self.TESTS_SHOWN))
        shown.setCurrentText(self._tests_shown())
        shown.activated.connect(lambda _i, shown=shown: self.show_tests(shown.currentText()))
        bar.addWidget(shown)
        bar.addStretch(1)
        col.addLayout(bar)
        col.addSpacing(4)
        col.addWidget(label("Best first, from the left. Click a stem to hide it: the unit's next best test "
                            "takes its place. Totals are stacked Shooting + Fight. Whiskers: 90% of games "
                            "(one test only).", "muted"))
        col.addSpacing(2)
        chart = StemChart(on_click=lambda key, m=mode: self._rank_hide(m, key))
        col.addWidget(chart, 1)
        setattr(self, f"rank_{mode}", (pivot, shown, chart))

    def _tests_shown(self) -> str:
        """The "Attacker tests" choice of the top bar, as the ranking tabs name it."""
        return _inv(self.TESTS_SHOWN)[self.am]

    def show_tests(self, choice: str):
        """A ranking tab's choice of tests. Best, Worst and Average are the top bar's "Attacker tests": set
        there, for every view; All only spreads this tab's units into their tests."""
        mode = self.TESTS_SHOWN[choice]
        if mode:
            self.att_mode.setCurrentText(ATT_MODES[mode])
        self.refresh()

    def _refresh_rank(self, mode: str):
        pivot_box, shown, chart = getattr(self, f"rank_{mode}")
        every = self.TESTS_SHOWN.get(shown.currentText(), "best") is None
        if not every:
            shown.setCurrentText(self._tests_shown())      # follows the top bar
        m = METRICS[self.metric_key]
        vis = self.rs.visible()
        pivots = list(dict.fromkeys((r.defender if mode == "into" else r.attacker) for r in vis))
        pivot = pivot_box.currentText()
        pivot_box.clear()
        pivot_box.addItems(pivots)
        if pivot not in pivots:
            pivot = pivots[0] if pivots else ""
        pivot_box.setCurrentText(pivot)
        groups = self.rs.by_pair(vis)
        items: list[BarItem] = []
        others = list(dict.fromkeys((r.attacker if mode == "into" else r.defender) for r in vis))
        for o in others:
            a, d = (o, pivot) if mode == "into" else (pivot, o)
            recs = groups.get((a, d))
            if not recs:
                continue
            if every:
                for ph, test, agg in self.rs.scenarios(a, d, m.key, self.dm, recs, self.phase):
                    items.append(self._agg_bar(agg, m, o, f"{ph} · {test}", ("records", tuple(agg.records))))
            else:
                agg = self.rs.pair(a, d, m.key, self.am, self.dm, recs, self.phase)
                if not agg:
                    continue
                if agg.parts:
                    bi = self._total_bar(agg, m, o, a, d)
                elif agg.record:
                    rep = agg.record
                    prefix = {"best": "best: ", "worst": "worst: "}.get(self.am, "")
                    bi = self._agg_bar(agg, m, o, f"{prefix}{rep.phase} · {rep.att_test}",
                                       ("best", a, d, rep.phase, rep.att_test))
                else:
                    bi = BarItem(("pair", a, d), o, agg.value, color=MIXED, sublabel="average of tests",
                                 tip=[f"{a}  →  {d}", f"{m.label}: {m.fmt(agg.value)} (average)", "click to hide"])
                items.append(bi)
        items.sort(key=lambda it: -it.value)
        chart.set_data(items, fmt=m.fmt, legend=LEGEND + ([("average", MIXED)] if self.am == "mean" else []),
                       empty_text="Nothing to show: all tests are filtered out or hidden.")

    def _rank_hide(self, mode: str, key):
        vis = self.rs.visible()
        if isinstance(key, TestRecord):
            self.hide_records([key])
        elif key[0] == "records":
            self.hide_records(list(key[1]))
        elif key[0] == "best":                  # hide that test of the pair (all defender tests)
            _, a, d, ph, test = key
            self.hide_records([r for r in vis if r.attacker == a and r.defender == d and r.phase == ph
                               and r.att_test == test])
        elif key[0] == "tests":                 # a total: hide the test behind each phase
            _, a, d, tests = key
            self.hide_records([r for r in vis if r.attacker == a and r.defender == d and (r.phase, r.att_test) in tests])
        elif key[0] == "pair":
            _, a, d = key
            self.hide_records([r for r in vis if r.attacker == a and r.defender == d])

    # ------------------------------------------------------------------ table tab
    COLS = [("on", "✓", 26), ("attacker", "Attacker", -170), ("defender", "Defender", -150), ("phase", "Phase", 64),
            ("att_test", "Attacker test", -130), ("def_test", "Defender test", -110), ("dmg_mean", "Dmg", 50),
            ("slain_mean", "Slain", 50), ("frac_wounds", "Wounds %", 64), ("p_wipe", "Destroyed", 70),
            ("pts_removed", "Pts", 50), ("pts_per_100", "Pts/100", 60)]

    def _build_table_tab(self):
        tab, col = _tab()
        self.nb.addTab(tab, "All tests")
        col.addWidget(label("Every test that passes the filters. Click ✓ to hide / show a row, click a header to sort.",
                            "muted"))
        col.addSpacing(4)
        self.table = Table([(k, t) for k, t, _ in self.COLS], [w for _, _, w in self.COLS], rows=12, selectable=False)
        self.table.sort_by_heading(lambda column: self.sort(self.COLS[column][0]))
        self.table.itemClicked.connect(self._table_click)
        col.addWidget(self.table, 1)
        self._sort_key, self._sort_desc = "dmg_mean", True

    def sort(self, key: str):
        """Sort the table by a column: a second time, the other way round."""
        if key == "on":
            return
        self._sort_desc = not self._sort_desc if key == self._sort_key else key not in (
            "attacker", "defender", "phase", "att_test", "def_test")
        self._sort_key = key
        self._refresh_table()

    def _refresh_table(self):
        t = self.table
        t.clear_rows()
        rows = [r for r in self.rs.records if self.rs.passes_filters(r)]
        rows.sort(key=lambda r: getattr(r, self._sort_key), reverse=self._sort_desc)
        for r in rows:
            hidden = r.id in self.rs.hidden
            t.add_row(("" if hidden else "✓", r.attacker, r.defender, r.phase, r.att_test, r.def_test,
                       f"{r.dmg_mean:.1f}", f"{r.slain_mean:.1f}", f"{r.frac_wounds:.0%}", f"{r.p_wipe:.0%}",
                       f"{r.pts_removed:.0f}", f"{r.pts_per_100:.1f}"), key=r.id, color=C["dim"] if hidden else None)

    def _table_click(self, item, column: int):
        if column == 0:
            self.toggle_hidden(item.data(0, Qt.UserRole))

    def toggle_hidden(self, record_id: int):
        self.rs.hidden.symmetric_difference_update({record_id})
        self.refresh()

    # ------------------------------------------------------------------ refresh
    def refresh(self):
        if not self._ready:
            return
        vis = self.rs.visible()
        n_hidden = len(self.rs.hidden)
        self.count_lbl.setText(f"{len(vis):,} of {len(self.rs.records):,} tests shown"
                               + (f" · {n_hidden:,} hidden" if n_hidden else ""))
        self.unhide_btn.setEnabled(bool(n_hidden))
        tab = self.nb.currentIndex()
        if tab == PLAN and self.plan and not self._planning and self._plan_for != self._visible_key():
            self.plan_status.setText("Tests were hidden or filtered since this plan: make the plan again to use "
                                     "only those left.")
        if tab == MATRIX:
            self._refresh_matrix()
        elif tab == INTO:
            self._refresh_rank("into")
        elif tab == FROM:
            self._refresh_rank("from")
        elif tab == TABLE:
            self._refresh_table()

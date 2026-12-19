"""Results of the Engagement Optimizer: the army plan, and the matrix to explore the tests behind it, with filters
and hideable data points (the plan uses the tests that pass them). The matrix shows one phase, or the total of
both (Shooting + Fight).

The army plan (analysis/planner.py) is made on a thread of its own when the window opens, and again on
"Make the plan". Both swings' tests are here: the Matrix shows one swing at a time (Swing)."""
from __future__ import annotations

import time
from dataclasses import replace
from html import escape
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QSlider, QSplitter, QTabWidget, QTextBrowser,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from command_center.analysis.army_plans import PlanEntry, PlanTarget, SavedPlan, units_of
from command_center.lists.split import to_json
from command_center.analysis.plan import PHASE_LABEL, THEIRS, YOURS
from command_center.analysis.planner import GOOD, Cancelled, PlanInputs, Planner, Settings, score
from command_center.analysis.results import ATT_MODES, DEF_MODES, DIMS, METRICS, PHASE_VIEWS, TOTAL, Agg, ResultSet
from command_center.analysis.sweep import TestRecord, to_csv
from command_center.analysis.turn_card import VERB, as_text, sentence, turn_card
from command_center.ui.charts import INK_3, SLOTS, BarChart, BarItem, Heatmap
from command_center.ui.richtext import STYLE as RICH_STYLE
from command_center.ui.screen import screen_height
from command_center.ui.theme import C
from command_center.ui.tools.optimizer.turn_map import Link, Node, TurnMap
from command_center.ui.widgets import Combo, Panel, SpinBox, Table, button, label
from command_center.ui.worker import Task

if TYPE_CHECKING:
    from command_center.ui.registry import Selection
    from command_center.ui.tools.optimizer.window import OptimizerWindow

PHASE_COLOR = {"Shooting": SLOTS[0], "Fight": SLOTS[1]}
LEGEND = [("Shooting", SLOTS[0]), ("Fight", SLOTS[1])]
MIXED = INK_3
PLAN, MATRIX = range(2)     # the tabs, in their order
SWINGS = {YOURS: "Your swing", THEIRS: "Their swing"}
ATTENTION = ("Unanswered", "Under-answered", "Buff-dependent", "Fragile", "Overcommitted")   # the worst first
PLAN_HELP = ("Each side swings twice: your units at theirs, then at what that left of them; their units at yours, as if "
             "you had never struck first, then at what that left. A 2nd swing counts for two thirds of the 1st. In "
             "a swing each unit gets a target to shoot and one to charge; the attacker's offensive stratagems go "
             "where they change the most, within its CP (3, and 1 more for the 2nd swing), each at most twice in a "
             "swing and three times in both, as much as can be spent going into the 1st swing; every enemy unit is targeted first if there are the units for it, then "
             "the value removed counts. The defender answers with their defensive stratagems, within their CP (the "
             "same). Charges and cover count by their likelihood; UWUr plays each swing, damage carried over.")
SWING_BUTTONS = [(YOURS, "Your swings"), (THEIRS, "Their swings")]
STATUS_TIP = ("Unanswered: none of your units does much to it, even buffed · Under-answered: your swings don't "
              "deal with it · Buff-dependent: dealt with only with stratagems · Fragile: only one of your units can "
              "deal with it · Overcommitted: little value, much sent at it · Answered")
VALUE_TIP = ("A unit's value: what it is worth in this game, from what it can remove of the other army and its points "
             "(the Settings' slider weighs the two). Each army's values add up to its points, so a share of the "
             "value is a share of the army.")
FILTERS_WIDTH = 290         # the filters' panel, to begin with: its edge can be dragged


def status_reason(u: dict) -> str:
    """Why an enemy unit has its status (Planner.report's unit), in a sentence."""
    pct = lambda v: f"{v:.0%}"                          # noqa: E731
    return {
        "Unanswered": f"none of your units removes even a quarter of it alone, stratagems bought "
                      f"(best: {u['best_by'] or 'none'}, {pct(u['ideal'])}).",
        "Under-answered": f"your two swings don't deal with it: they remove {pct(u['share'])}, destroy it "
                          f"{pct(u['p'])}.",
        "Buff-dependent": f"your 1st swing deals with it ({pct(u['first'])}) only with stratagems: "
                          f"{pct(u['without_buys'])} without.",
        "Fragile": f"only {', '.join(u.get('answerers') or []) or 'one unit'} deals with it alone: lose it, and "
                   f"nothing else does.",
        "Overcommitted": f"worth little ({u['value']:.0f}), much is sent at it.",
        "Answered": f"dealt with: your two swings remove {pct(u['share'])}, destroy it {pct(u['p'])}.",
    }[u["status"]]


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
        self.rs_by = {sw: ResultSet([r for r in records if r.direction == sw]) for sw in SWINGS}
        self.rs = self.rs_by[YOURS]                 # the swing the matrix shows
        self.all_records = records                  # with the variants the plan needs (TestRecord.implicit)
        self.inputs = inputs
        self.ctx = parent.ctx
        self.made_at = time.time()                      # when its tests were run
        self.plan = None
        self.plan_at = 0.0
        self._planning = self._closing = False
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
        self.swing_box = choice("Swing", list(SWINGS.values()), SWINGS[YOURS])
        self.swing_box.activated.disconnect()
        self.swing_box.activated.connect(lambda _i: self.matrix_swing(_inv(SWINGS)[self.swing_box.currentText()]))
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
        self.explore_bar = QWidget()                    # the exploration's settings: not on the army plan's tab
        top.setContentsMargins(0, 0, 0, 0)
        self.explore_bar.setLayout(top)
        outer.addWidget(self.explore_bar)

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
        self.filter_panel = side

        self.nb = QTabWidget()
        body.addWidget(self.nb)
        body.setStretchFactor(1, 1)                     # the views take what a wider window adds
        body.setSizes([FILTERS_WIDTH, 10 * FILTERS_WIDTH])
        self._build_plan_tab()
        self._build_matrix_tab()
        self.nb.currentChanged.connect(lambda _i: self._tab_changed())

        self._fill_filters()
        self._ready = True
        self._tab_changed()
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
        head = QHBoxLayout()
        head.setSpacing(8)
        self.plan_summary = label("", wrap=True)                # the conclusion, in a line
        self.plan_summary.setStyleSheet("font-size: 12pt; font-weight: bold;")
        head.addWidget(self.plan_summary, 1)
        how = label("How it works", "muted")
        how.setToolTip(PLAN_HELP)
        head.addWidget(how, 0, Qt.AlignVCenter)
        from command_center.ui.bridge_host import servitor_button
        head.addWidget(servitor_button(self), 0, Qt.AlignVCenter)
        self.settings_btn = button("Settings", self._toggle_settings)
        self.settings_btn.setCheckable(True)
        head.addWidget(self.settings_btn, 0, Qt.AlignVCenter)
        self.plan_btn = button("Make the plan", self.make_plan, "accent")
        head.addWidget(self.plan_btn, 0, Qt.AlignVCenter)
        col.addLayout(head)
        self.settings_box = self._build_settings()
        self.settings_box.hide()
        col.addWidget(self.settings_box)
        self.plan_status = label("", "muted", wrap=True)
        col.addWidget(self.plan_status)
        self.attention = label("", wrap=True)                   # what needs attention: links to its details
        self.attention.setTextFormat(Qt.RichText)
        self.attention.linkActivated.connect(self.show_unit)
        col.addWidget(self.attention)
        col.addSpacing(6)

        self.plan_tabs = QTabWidget()
        col.addWidget(self.plan_tabs, 1)
        card, ccol = _tab(6)                                    # the plan as orders, in a player's words
        cbar = QHBoxLayout()
        cbar.setSpacing(4)
        cbar.addWidget(label("Your two swings as orders, in the order to give them: the shooting first, then the "
                             "charges. Click a unit for why.", "muted", wrap=True), 1)
        cbar.addWidget(button("Copy", self.copy_card, tip="The turn card as text: to paste, print or keep"))
        ccol.addLayout(cbar)
        ccol.addSpacing(4)
        self.card_view = QTextBrowser()
        self.card_view.setOpenLinks(False)
        self.card_view.anchorClicked.connect(lambda url: self.show_unit(url.toString(), swings=True))
        self.card_view.document().setDefaultStyleSheet(RICH_STYLE)
        self.card_view.document().setDocumentMargin(12)
        self.card_view.setPlainText("No plan yet.")
        ccol.addWidget(self.card_view, 1)
        self.plan_tabs.addTab(card, "Turn card")
        swings, scol = _tab(6)
        self.swings_tab = swings
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.swing_btns = {}
        for sw, text in SWING_BUTTONS:
            b = button(text, lambda sw=sw: self.show_swing(sw))
            b.setCheckable(True)
            bar.addWidget(b)
            self.swing_btns[sw] = b
        bar.addSpacing(10)
        self.swing_caption = label("", "muted", wrap=True)      # what the swing spends
        bar.addWidget(self.swing_caption, 1)
        scol.addLayout(bar)
        scol.addSpacing(4)
        split = QSplitter(Qt.Horizontal)
        self.turn_map = TurnMap(on_select=self.show_unit)
        split.addWidget(self.turn_map)
        self.details = QTextBrowser()
        self.details.setOpenLinks(False)
        self.details.anchorClicked.connect(lambda url: self.show_unit(url.toString()))
        self.details.document().setDefaultStyleSheet(RICH_STYLE)
        self.details.document().setDocumentMargin(12)
        split.addWidget(self.details)
        split.setStretchFactor(0, 1)
        split.setSizes([1000, 380])
        scol.addWidget(split, 1)
        self.plan_tabs.addTab(swings, "Swings")

        def table(columns, widths):
            t = Table([c[:2] for c in columns], widths, rows=8, selectable=False)
            for i, c in enumerate(columns):
                if len(c) > 2:
                    t.headerItem().setToolTip(i, c[2])
            t.itemClicked.connect(lambda item, _c: self.show_unit(item.data(0, Qt.UserRole), swings=True))
            return t
        self.plan_units = table([
            ("unit", "Unit"), ("pts", "Pts"), ("value", "Value", "Its value in this plan (points, or this game's)"),
            ("status", "Status", STATUS_TIP),
            ("share", "Removed", "What your two swings remove of it (expected)"),
            ("p", "Destroyed", "The chance your two swings destroy it"),
            ("ideal", "Best alone", "The most any one of your units does to it alone, stratagems bought"),
            ("nobuy", "No CP", "What your 1st swing does to it with no stratagem"),
            ("red", "Answers", "How many of your units deal with it alone (half of it, at least)"),
            ("profile", "Profile")],
            [-220, 44, 52, 128, 64, 70, 76, 56, 64, -200])
        self.plan_tabs.addTab(self.plan_units, "Their units")
        self.plan_mine = table([
            ("unit", "Unit"), ("pts", "Pts"), ("value", "Value", "Its value in this plan (points, or this game's)"),
            ("does", "In your swings", "The value your swings lose without it (the 2nd counting for two thirds)"),
            ("best", "Alone, at best", "The most value it removes alone, on its best target"),
            ("regret", "Regret", "Alone at best, less what it does in the plan: sent to cover a gap"),
            ("edge", "Edge", "On its main target: how much more it does than your next best unit"),
            ("lost", "Their swings", "What their two swings remove of it, and the chance they destroy it")],
            [-240, 46, 56, 96, 110, 70, 70, 110])
        self.plan_tabs.addTab(self.plan_mine, "Your units")
        self.plan_profiles = table([("profile", "Profile"), ("units", "Units"),
                                    ("best", "Best alone", "The most any one of your units does to one of them"),
                                    ("gone", "Destroyed", "The best chance your swing destroys one of them"),
                                    ("status", "Statuses")], [-240, -320, 84, 70, -200])
        self.plan_tabs.addTab(self.plan_profiles, "Profiles")
        self._swing = YOURS
        self._details_help()
        self._show_mu()

    def _build_settings(self) -> Panel:
        s = self.settings
        box = Panel()
        col = QVBoxLayout(box)
        col.setContentsMargins(10, 8, 10, 8)
        col.setSpacing(6)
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

        def spin(lo, hi, value, suffix="", tip=""):
            sb = SpinBox(lo, hi, value, suffix, tip)
            sb.valueChanged.connect(lambda _v: self._settings_changed())
            return sb
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(label("CP to attack"))
        self.cp_attack = spin(0, 20, s.cp_attack, tip="The attacker's CP for offensive stratagems (the 2nd swing adds 1)")
        row.addWidget(self.cp_attack)
        row.addWidget(label("CP to answer"))
        self.cp_defend = spin(0, 20, s.cp_defend, tip="The defender's CP for defensive stratagems (the 2nd swing adds 1)")
        row.addWidget(self.cp_defend)
        row.addWidget(label("uses of a stratagem in a swing"))
        self.uses = spin(1, 6, s.uses, tip="How many times each stratagem may be used in a swing (2: two turns' "
                                           "worth); the 2nd swing adds one use over both")
        row.addWidget(self.uses)
        row.addWidget(label("2nd swing counts"))
        self.second = spin(0, 100, round(100 * s.second), "%", "What a 2nd swing counts for, against the 1st")
        row.addWidget(self.second)
        row.addStretch(1)
        col.addLayout(row)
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
        col.addWidget(label("The plan uses the tests that pass the filters of the Matrix tab and aren't hidden.",
                            "muted"))
        return box

    def _toggle_settings(self):
        self.settings_box.setVisible(self.settings_btn.isChecked())

    def _show_mu(self):
        self.mu_lbl.setText(f"{round(100 * self.read_settings().mu)}% points")

    def read_settings(self) -> Settings:
        return Settings(mu=1 - self.mu_slider.value() * self.MU_STEP / 100, cp_attack=self.cp_attack.value(),
                        cp_defend=self.cp_defend.value(), uses=self.uses.value(), second=self.second.value() / 100,
                        charged=self.p_charge.value() / 100, cover=self.p_cover.value() / 100,
                        cover_big=self.p_cover_big.value() / 100)

    def _settings_changed(self):
        self._show_mu()
        if self.plan:
            self.plan_status.setText("The settings changed: make the plan again to use them.")

    def _visible_key(self) -> tuple:
        return tuple(sorted(r.id for rs in self.rs_by.values() for r in rs.visible()))

    def make_plan(self):
        """Make the army plan on a thread of its own (UWUr plays each swing's sequences)."""
        if self._planning or not self.inputs:
            if not self.inputs:
                self.plan_status.setText("No army plan for these results: run the tests again.")
            return
        vis = {sw: rs.visible() for sw, rs in self.rs_by.items()}
        if not vis[YOURS]:
            self.plan_status.setText("Nothing to plan: all your swing's tests are filtered out or hidden.")
            return
        mine = {r.attacker for r in vis[YOURS]} | {r.defender for r in vis[THEIRS]}
        his = {r.defender for r in vis[YOURS]} | {r.attacker for r in vis[THEIRS]}
        keep = lambda d, units: {u: v for u, v in d.items() if u in units}       # noqa: E731
        inp = replace(self.inputs, mine=keep(self.inputs.mine, mine), his=keep(self.inputs.his, his),
                      sides_mine=keep(self.inputs.sides_mine, mine), sides_his=keep(self.inputs.sides_his, his))
        allowed = {sw: ({(r.attacker, r.phase, r.att_key) for r in v}, {(r.defender, r.phase, r.def_key) for r in v})
                   for sw, v in vis.items()}
        settings = self.read_settings()
        ctx, records = self.ctx, self.all_records
        self._planning = True
        self._plan_for = self._visible_key()
        self.plan_btn.setEnabled(False)
        self.plan_status.setText("Planning…")
        task = Task(lambda: None)

        def run_sequence(defender, attacks, trials, seed):
            with ctx.sim_lock:
                return ctx.sim_engine.sequence(defender, attacks, trials, seed)

        def profile(side):
            from uwur.api import Side
            with ctx.sim_lock:
                return ctx.sim_engine.profile(Side.from_dict(side))

        def work():         # another thread: the window only hears of it through the task's signals
            return Planner(inp, records, settings, run_sequence, profile, progress=task.step.emit,
                           cancelled=lambda: self._closing, allowed=allowed).run()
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
        self.plan_at = time.time()                      # when it was made (the Servitor's bridge says so)
        self.settings = plan.settings
        self.plan_status.setText("Some sequences failed (estimated instead): " + "; ".join(plan.errors[:3])
                                 if plan.errors else "")
        self._show_plan()
        self._save_plan(plan)

    # ---- the plan on show
    def _show_plan(self):
        plan = self.plan
        if not plan:
            return
        y, t = plan.report[YOURS], plan.report[THEIRS]
        self._his = {u["unit"]: u for u in y["targets"]}            # his units, as your swing's targets
        self._mine = {a["unit"]: a for a in y["attackers"]}         # yours, as its attackers
        self._mine_hit = {u["unit"]: u for u in t["targets"]}       # yours, as his swing's targets
        self._his_att = {a["unit"]: a for a in t["attackers"]}
        pct = lambda v: f"{v:.0%}"                      # noqa: E731

        def share(removed: float, targets: list[dict]) -> str:
            whole = sum(u["value"] for u in targets)
            return f"{pct(removed / whole)} of " if whole else ""
        self.plan_summary.setText(
            f"Your swings remove {share(y['removed'], y['targets'])}their army ({y['removed']:.0f} value) · "
            f"their swings remove {share(t['removed'], t['targets'])}yours ({t['removed']:.0f})")
        self.plan_summary.setToolTip(VALUE_TIP)
        self.card = turn_card(plan.report)
        orders = sentence(self.card, self._unit_link, whole=False)
        lines = ["<b>Your plan:</b>" + orders.removeprefix("Your plan:")]
        attention = sorted((u for u in y["targets"] if u["status"] in ATTENTION),
                           key=lambda u: (ATTENTION.index(u["status"]), -u["value"]))
        if attention:
            items = [f'<a href="his:{escape(u["unit"])}" style="color:{C["warn"]}">{escape(u["unit"])}</a> '
                     f'<span style="color:{C["muted"]}">{u["status"].lower()}</span>' for u in attention[:6]]
            more = f" and {len(attention) - 6} more" if len(attention) > 6 else ""
            lines.append("<b>Needs attention:</b> " + " · ".join(items) + more)
        else:
            lines.append(f'<span style="color:{C["good"]}">Every one of their units is dealt with.</span>')
        risk = sorted((u for u in t["targets"] if u["p"] >= GOOD), key=lambda u: -u["value"])
        if risk:
            items = [f'<a href="mine:{escape(u["unit"])}" style="color:{C["accent"]}">{escape(u["unit"])}</a> '
                     f'<span style="color:{C["muted"]}">destroyed {pct(u["p"])}</span>' for u in risk[:6]]
            more = f" and {len(risk) - 6} more" if len(risk) > 6 else ""
            lines.append("<b>Your units at risk in their swings:</b> " + " · ".join(items) + more)
        gaps = [p for p in y["profiles"] if p["gap"]]
        if gaps:
            lines.append("<b>Your army struggles against:</b> " + " · ".join(
                f'{escape(p["profile"])} <span style="color:{C["muted"]}">({escape(", ".join(p["units"]))})</span>'
                for p in gaps[:4]))
        self.attention.setText("<br>".join(lines))
        self._fill_card()
        self._fill_tables()
        self.show_swing(self._swing)

    @staticmethod
    def _unit_link(unit: str, side: str) -> str:
        color = C["accent"] if side == "mine" else C["warn"]
        return f'<a href="{side}:{escape(unit)}" style="color:{color}">{escape(unit)}</a>'

    def _fill_card(self):
        """The turn card: the plan in a sentence, then each swing's numbered orders, what they do to each target
        and what the opponent may answer with, the units with nothing to do; what to watch out for."""
        card, link, pct = self.card, self._unit_link, lambda v: f"{v:.0%}"     # noqa: E731
        h = [f"<p>{sentence(card, link)}</p>"]
        for sw in card.swings:
            title = "1st swing" if sw.k == 0 else "2nd swing, at what the 1st left"
            h.append(f"<h3>{title}</h3><p class='meta'>You spend {sw.cp} CP"
                     + (f", they answer with {sw.enemy_cp} CP" if sw.enemy_cp else "") + "</p>")
            if not sw.strikes:
                h.append("<p>Nothing worth attacking.</p>")
            for s in sw.strikes:
                rows = []
                for o in s.orders:
                    strats = (f' — <b>{escape(", ".join(o.strats))}</b> ({o.cp} CP)' if o.strats else "")
                    rows.append(f"<b>{o.n}.</b> {VERB[o.phase]} {link(s.target, 'his')} with {link(o.unit, 'mine')}"
                                f"{strats} <span class='meta'>alone {pct(o.alone)} · {escape(o.test)}</span>")
                answer = (f'<br><span style="color:{C["warn"]}">They may answer with {escape("; ".join(s.answers))}'
                          "</span>" if s.answers else "")
                h.append("<p>" + "<br>".join(rows) + f"<br>&nbsp;&nbsp;→ removes {pct(s.share)} of it, destroys it "
                         f"{pct(s.p)}" + (" (if still there)" if sw.k else "") + answer + "</p>")
            if sw.idle:
                h.append("<p class='meta'>Nothing to do: " + ", ".join(link(u, "mine") for u in sw.idle) + "</p>")
        if card.dangers:
            h.append("<h3>Watch out</h3><p>" + "<br>".join(
                f"{link(d.unit, 'mine')}: destroyed {pct(d.p)}" + (f", mostly by {link(d.by, 'his')}" if d.by else "")
                for d in card.dangers) + "</p>")
        self.card_view.setHtml("".join(h))

    def card_text(self) -> str:
        """The turn card as text (as_text), titled with the two lists."""
        if not self.plan:
            return ""
        title = f"{self.selection.attacker.path.stem} against {self.selection.defender.path.stem}"
        return as_text(self.card, title)

    def copy_card(self):
        from PySide6.QtWidgets import QApplication
        if self.plan:
            QApplication.clipboard().setText(self.card_text())

    def _fill_tables(self):
        y = self.plan.report[YOURS]
        pct = lambda v: f"{v:.0%}"                      # noqa: E731
        t = self.plan_units
        t.clear_rows()
        for u in sorted(y["targets"], key=lambda u: -u["value"]):
            t.add_row((u["unit"], u["points"], f"{u['value']:.0f}", u["status"], pct(u["share"]), pct(u["p"]),
                       pct(u["ideal"]), pct(u["without_buys"]), u["redundancy"], u["profile"]),
                      key=f"his:{u['unit']}",
                      color=C["warn"] if u["status"] in ATTENTION[:2] else (C["muted"] if u["status"] == "Answered" else None))
        t = self.plan_mine
        t.clear_rows()
        for m in sorted(y["attackers"], key=lambda m: -m["contribution"]):
            hit = self._mine_hit.get(m["unit"])
            t.add_row((m["unit"], m["points"], f"{m['value']:.0f}", f"{m['contribution']:.0f}", f"{m['best']:.0f}",
                       f"{m['regret']:.0f}", "" if m["edge"] is None else f"{m['edge']:+.0%}",
                       f"−{pct(hit['share'])} · gone {pct(hit['p'])}" if hit else ""), key=f"mine:{m['unit']}",
                      color=C["accent"] if hit and hit["p"] >= GOOD else None)
        t = self.plan_profiles
        t.clear_rows()
        for p in y["profiles"]:
            t.add_row((p["profile"], ", ".join(p["units"]), pct(p["best"]), pct(p["gone"]), ", ".join(p["statuses"])),
                      key=f"his:{p['units'][0]}", color=C["warn"] if p["gap"] else None)

    def show_swing(self, swing: str):
        """A side's two swings on the map: who attacks what in each, and what they do to each unit."""
        self._swing = swing
        for key, b in self.swing_btns.items():
            b.setChecked(key == swing)
        if not self.plan:
            self.swing_caption.setText("")
            self.turn_map.set_turn([], [], [], True, "No plan yet.")
            return
        rep = self.plan.report[swing]
        parts = rep["swings"]
        yours = swing == YOURS
        who, other = ("You spend", "they answer with") if yours else ("They spend", "you answer with")
        captions = []
        for k, part in enumerate(parts):
            bought = [x for a in part["attacks"] for x in a["strats"]]
            answered = [x for a in part["answers"] for x in a["strats"]]
            captions.append(f"{'1st' if k == 0 else '2nd'}: {who.lower()} {part['cp']} CP"
                            + (f" ({', '.join(bought)})" if bought else "") + f", {other} {part['enemy_cp']} CP"
                            + (f" ({', '.join(answered)})" if answered else ""))
        caption = " · ".join(captions) + f" · the 2nd at what the 1st left, counting for {self.plan.settings.second:.0%}"
        if not yours and self.inputs and self.inputs.theirs_default:
            caption += " · their swings aren't set: their units with nothing selected, those better in melee charging"
        self.swing_caption.setText(caption)
        acting = {a["attacker"] for part in parts for a in part["attacks"]}
        answers: dict[str, list[str]] = {}
        for k, part in enumerate(parts):
            for x in part["answers"]:
                answers.setdefault(x["target"], []).append(
                    f"{', '.join(x['strats'])} ({x['phase']}{', 2nd' if k else ''}"
                    f"{', vs ' + x['against'] if x.get('against') else ''})")
        hit_color = QColor(C["good"] if yours else C["accent"])
        shades = [hit_color.name(), hit_color.darker(175).name()]          # 1st swing, 2nd: darker
        combined = {u["unit"]: u for u in rep["targets"]}

        def node(u: str, side: str, value: float, status: str | None) -> Node:
            target = (side == "his") == yours                   # the side being hit
            sub = f"value {value:.0f}"
            left, losses, gone, badges, faint = None, [], 0.0, [], False
            tip = [u, sub]
            if target and any(u in part["results"] for part in parts):
                remaining = 1.0
                for k, part in enumerate(parts):
                    r = part["results"].get(u)
                    if r:
                        losses.append((remaining * r["share"], shades[k]))
                        tip.append(f"{'1st' if k == 0 else '2nd'} swing: removes {r['share']:.0%}"
                                   + (" of what was left" if k else "") + f", destroys it {r['p']:.0%}")
                        remaining *= 1 - r["share"]
                left, gone = remaining, combined[u]["p"] if u in combined else 0.0
                badges = answers.get(u, [])
            elif not target and u not in acting:
                sub += " · does nothing"
                faint = True
            mark = C["warn"] if side == "his" and status in ATTENTION[:4] else None
            tip += ([status] if status else []) + ["click for the details"]
            return Node(f"{side}:{u}", u, sub, left, losses, gone, badges, faint, mark, tip)
        left = [node(m["unit"], "mine", m["value"], None) for m in sorted(self.plan.report[YOURS]["attackers"],
                                                                          key=lambda m: -m["value"])]
        right = [node(u["unit"], "his", u["value"], u["status"]) for u in sorted(self.plan.report[YOURS]["targets"],
                                                                                 key=lambda u: -u["value"])]
        links = []
        for k, part in enumerate(parts):
            for a in part["attacks"]:
                src, dst = (f"mine:{a['attacker']}", f"his:{a['target']}") if yours else \
                    (f"his:{a['attacker']}", f"mine:{a['target']}")
                strats = ", ".join(a["strats"])
                links.append(Link(src, dst, a["phase"], a["alone"], strats,
                                  [f"{a['attacker']}  →  {a['target']}", f"{'1st' if k == 0 else '2nd'} swing",
                                   f"{PHASE_LABEL[a['phase']]}: {a['test']}", f"alone: {a['alone']:.0%}"]
                                  + ([f"stratagems: {strats}"] if strats else []), second=k == 1))
        self.turn_map.set_turn(left, right, links, yours)

    def _details_help(self):
        self.details.setHtml(
            "<h3>Reading the plan</h3>"
            "<p>Your units on the left, theirs on the right. In your swings the arrows go from yours to theirs, in "
            f'their swings the other way: <span style="color:{SLOTS[0]}">blue</span> to shoot, '
            f'<span style="color:{SLOTS[1]}">orange</span> to charge, solid in the 1st swing, dashed in the 2nd, '
            "wider for what it does alone. Stratagems bought are written on them.</p>"
            "<p>Each unit hit has a bar: what is expected to be left of it (light), what the 2nd swing removes "
            "(darker) and what the 1st removes "
            f'(<span style="color:{C["good"]}">green</span> on theirs, <span style="color:{C["accent"]}">red</span> '
            "on yours), with its chance to be destroyed, and the stratagems its side answered with.</p>"
            "<p>An orange edge marks a unit of theirs that needs attention. Click a unit for why.</p>"
            f'<p class="meta">{escape(PLAN_HELP)}</p>')

    def show_unit(self, key: str | None, swings: bool = False):
        """A unit's details, next to the map: the conclusion about it, and what it rests on."""
        if not key or not self.plan:
            return
        if swings:
            self.plan_tabs.setCurrentWidget(self.swings_tab)
        self.turn_map.select(key)
        side, _, name = key.partition(":")
        rep = self.plan.report
        pct = lambda v: f"{v:.0%}"                      # noqa: E731
        h = [f"<h3>{escape(name)}</h3>"]

        def attacks_on(sw: str, u: str) -> list[str]:
            lines = [line for k, part in enumerate(rep[sw]["swings"]) if (line := swing_on(part, k, u))]
            hit = next((x for x in rep[sw]["targets"] if x["unit"] == u), None)
            if hit and lines:
                lines.append(f'<p>Both swings: remove {pct(hit["share"])}, destroy it {pct(hit["p"])}.</p>')
            return lines or ["<p>Nothing is sent at it.</p>"]

        def swing_on(r: dict, k: int, u: str) -> str:
            atts = [a for a in r["attacks"] if a["target"] == u]
            if not atts:
                return ""
            parts = [f'{escape(a["attacker"])} <span class="meta">({"shoots" if a["phase"] == "shooting" else "charges"}'
                     f', alone {pct(a["alone"])}{", " + escape(", ".join(a["strats"])) if a["strats"] else ""})</span>'
                     for a in atts]
            line = f"<p><b>{'1st' if k == 0 else '2nd'}:</b> " + "; ".join(parts)
            answers = [f"{', '.join(x['strats'])} ({x['phase']}"
                       + (f", against {x['against']} only)" if x.get("against") else ")")
                       for x in r["answers"] if x["target"] == u]
            if answers:
                line += f'<br><span style="color:{C["warn"]}">answered with {escape("; ".join(answers))}</span>'
            res = r["results"].get(u)
            if res:
                line += (f'<br>→ removes {pct(res["share"])}, destroyed {pct(res["p"])}'
                         + (" (of what the 1st left, if still there)" if k else ""))
            return line + "</p>"

        def own_attacks(sw: str, u: str) -> list[str]:
            out = []
            for k, part in enumerate(rep[sw]["swings"]):
                atts = [a for a in part["attacks"] if a["attacker"] == u]
                if atts:
                    out.append(f"<p><b>{'1st' if k == 0 else '2nd'}:</b> " + "; ".join(
                        f'{"shoots" if a["phase"] == "shooting" else "charges"} {escape(a["target"])} '
                        f'<span class="meta">(alone {pct(a["alone"])}; {escape(a["test"])})</span>' for a in atts)
                        + "</p>")
            return out

        if side == "his":
            u = self._his.get(name)
            if not u:
                return
            color = C["warn"] if u["status"] in ATTENTION else C["good"]
            h.append(f'<p><b style="color:{color}">{u["status"]}</b> — {escape(status_reason(u))}</p>')
            h.append(f'<p class="meta">{u["points"]} pts · value {u["value"]:.0f} · {escape(u["profile"])}</p>')
            h.append("<h4>Your swings at it</h4>")
            h += attacks_on(YOURS, name)
            h.append("<h4>Why</h4><ul>")
            h.append(f"<li>Best alone: {escape(u['best_by'] or '–')} ({pct(u['ideal'])}, stratagems bought)</li>")
            h.append(f"<li>Your 1st swing without stratagems: {pct(u['without_buys'])}</li>")
            ans = u.get("answerers") or []
            h.append(f"<li>Your units dealing with it alone: {escape(', '.join(ans)) if ans else 'none'}</li></ul>")
            theirs = own_attacks(THEIRS, name)
            h.append("<h4>In their swings</h4>")
            h += theirs or ["<p>Nothing worth its while.</p>"]
            a = self._his_att.get(name)
            if a and not a.get("charges", True):
                h.append('<p class="meta">It doesn\'t charge: it shoots harder than it fights.</p>')
        else:
            m = self._mine.get(name)
            if not m:
                return
            h.append(f'<p class="meta">{m["points"]} pts · value {m["value"]:.0f}</p>')
            h.append("<h4>In your swings</h4>")
            h += own_attacks(YOURS, name) or ["<p>Nothing to do: no target worth its while.</p>"]
            h.append("<h4>Why</h4><ul>")
            h.append(f"<li>What your swings lose without it: {m['contribution']:.0f}</li>")
            if m.get("best_target"):
                h.append(f"<li>Alone, at best: {m['best']:.0f} on {escape(m['best_target'])}"
                         + (f" (regret {m['regret']:.0f}: sent where it is needed more)" if m["regret"] > 0.5 else "")
                         + "</li>")
            if m["edge"] is not None:
                h.append(f"<li>On its main target, against your next best unit: {m['edge']:+.0%}</li>")
            h.append("</ul><h4>Their swings at it</h4>")
            h += attacks_on(THEIRS, name)
        self.details.setHtml("".join(h))

    def _save_plan(self, plan):
        """Keep the plan of this pair of lists up to date in the shared store (and on disk): each unit's 1st and
        2nd target are its targets in your swing, the most valuable first."""
        sw = plan.swings[YOURS][0]
        entries, targeted = [], set()
        att_pts, def_pts = self.inputs.mine, self.inputs.his
        for u in plan.values_mine:
            opts = [o for (a, _), o in sw.choice.items() if a == u and o]
            ranked = sorted(opts, key=lambda o: -sw.targets[o.target].value * score(
                plan.settings.lam, *sw.targets[o.target].outcome([o.dist(())])))
            names = list(dict.fromkeys(o.target for o in ranked))[:2]
            targeted |= set(names)

            def target(d):
                share, p = sw.targets[d].outcome([o.dist(()) for o in opts if o.target == d])
                return PlanTarget(d, units_of(d), round(share, 4),
                                  round(share * def_pts.get(d, 0) * 100 / max(1, att_pts.get(u, 0)), 2), round(p, 4))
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

    # ------------------------------------------------------------------ refresh
    def matrix_swing(self, swing: str):
        """The matrix (and its filters) on one swing's tests: yours, or his."""
        self.swing_box.setCurrentText(SWINGS[swing])
        self.rs = self.rs_by[swing]
        self.pair_selected = None
        self._fill_filters()
        self.refresh()

    def _tab_changed(self):
        """The army plan's tab is about the conclusions: the exploration's settings and filters only show on the
        other tabs."""
        exploring = self.nb.currentIndex() != PLAN
        self.explore_bar.setVisible(exploring)
        self.filter_panel.setVisible(exploring)
        self.refresh()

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

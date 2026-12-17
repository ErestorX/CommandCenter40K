"""The Armies Auspex tool: pick one unit per side and see what UWUr makes of one attacking the other."""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget
from uwur.api import Conditions

from command_center.lists.split import Choices, split_list
from command_center.ui.options import rule_index
from command_center.ui.registry import Selection, register_tool
from command_center.ui.split_dialog import SplitDialog
from command_center.ui.tools.auspex.army_panel import ArmyPanel
from command_center.ui.tools.auspex.results_panel import ResultsPanel
from command_center.ui.toolwindow import ToolWindow
from command_center.ui.worker import Task

if TYPE_CHECKING:
    from command_center.ui.app import App

DELAY = 150         # ms after the last change before the duel runs: one run for a burst of changes


class AuspexWindow(ToolWindow):
    """Attacker army | results | defender army, split in thirds."""

    title_text = "Armies Auspex"

    def __init__(self, app: "App", selection: Selection):
        super().__init__(app, selection)
        self.phase = "shooting"
        self._gen = 0                       # the latest duel asked for: older ones' results are dropped
        self.last_duel: dict | None = None  # the duel on show, as asked and as UWUr answered (the Servitor's bridge)
        self._ready = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.run)
        self.armies = [selection.attacker, selection.defender]           # as saved
        self.splits: list[Choices] = [{}, {}]                            # the units split, per side: none at first
        self.states: list[dict | None] = [None, None]
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.body: QWidget | None = None
        self.build()

    def build(self):
        if self.body is not None:
            self.box.removeWidget(self.body)
            self.body.hide()                # not drawn under the new one until it is gone
            self.body.deleteLater()
        self._ready = False
        self.body = QWidget()
        row = QHBoxLayout(self.body)
        row.setContentsMargins(8, 8, 8, 8)
        row.setSpacing(8)
        self.results = ResultsPanel(self)
        self.left = ArmyPanel(self, self.shown(0), "attacker", self.states[0])
        self.right = ArmyPanel(self, self.shown(1), "defender", self.states[1])
        for panel in (self.left, self.results, self.right):
            panel.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)     # thirds, whatever they hold
            row.addWidget(panel, 1)
        self.box.addWidget(self.body)
        self._ready = True
        self.left.set_phase(self.phase)     # its range box: Engagement in the fight phase
        self.left.on_unit()
        self.right.on_unit()
        self.unit_changed()

    def shown(self, k: int):
        """Side k's list as the panels show it: with the units the user split."""
        return split_list(self.ctx.engine, self.armies[k], self.splits[k])

    def swap(self):
        self.states = [self.right.state(), self.left.state()]
        self.armies.reverse()
        self.splits.reverse()
        self.build()

    def split_units(self, panel: ArmyPanel, choices: Choices | None = None):
        """Choose a side's units to split (the dialog, unless `choices` are given); its panel is made again,
        its unit the first one (the units' places changed), its ticked options kept."""
        k = 0 if panel is self.left else 1
        if choices is None:
            dialog = SplitDialog(self, self.ctx.engine, self.armies[k], self.splits[k])
            if dialog.exec() != QDialog.Accepted:
                return
            choices = dialog.choices
        if choices == self.splits[k]:
            return
        self.states = [self.left.state(), self.right.state()]
        self.states[k]["unit"] = None
        self.splits[k] = dict(choices)
        self.build()

    def set_phase(self, phase: str):
        self.phase = phase
        self.results.phase_buttons[phase].setChecked(True)
        self.left.set_phase(phase)
        self.unit_changed()

    def unit_changed(self):
        """A side's unit, the phase or a supporting unit changed: what the matchup offers (with what the
        ticked supporting units lend), and the attacker's weapons."""
        if not self._ready or self.left.index is None or self.right.index is None:
            return
        engine = self.ctx.engine
        helpers = []
        for panel in (self.left, self.right):
            offers = panel.support_offers(self.phase)
            panel.options.set_support(offers)
            helpers += [panel.army.side(o.unit) for _, o in offers]
        try:
            opts = engine.options(self.left.side(False), self.right.side(False), self.phase)
        except ValueError:
            opts = None
        if opts is not None:
            rules = rule_index(engine, [self.left.side(False), self.right.side(False), *helpers])    # the options' texts
            self.left.set_options(opts, rules)
            self.right.set_options(opts, rules)
        self.refresh_weapons()
        self.schedule()

    def refresh_weapons(self):
        side = self.left.side(False)
        if not self._ready or side is None:
            return
        try:
            choices = self.ctx.engine.weapons(side, self.phase)
        except ValueError:
            choices = []
        self.left.set_weapons(choices)

    def conditions(self) -> Conditions:
        return Conditions(phase=self.phase, distance=self.left.distance(),
                          flags=sorted(self.left.flags() | self.right.flags()), allocation=self.right.allocation(),
                          precision_target=self.right.precision_target())

    def schedule(self):
        """Something the duel depends on changed: run it again, shortly. A duel still under way is for
        what was there before: its result will be dropped."""
        if self._ready:
            self._gen += 1
            self._timer.start(DELAY)

    def run(self):
        self._timer.stop()
        att, dfn = self.left, self.right
        if att.index is None or dfn.index is None:
            return
        title = f"{att.name}  →  {dfn.name}"
        self._gen += 1
        gen, trials = self._gen, self.ctx.settings.trials
        weapons = att.selected_weapons()
        if not weapons:
            self.results.empty(title, f"No {'melee' if self.phase == 'fight' else 'ranged'} weapons selected.")
            return
        attacker, defender, cond = att.side(), dfn.side(), self.conditions()
        self._asked = (gen, att.army, att.index, dfn.army, dfn.index, attacker, defender, cond, weapons, trials)
        self.results.busy(title)
        ctx = self.ctx

        def work():   # another thread: nothing of the window is touched in here
            t0 = time.perf_counter()
            try:
                with ctx.sim_lock:
                    r = ctx.sim_engine.duel(attacker, defender, cond, weapons=weapons, trials=trials)
                return gen, title, r, None, time.perf_counter() - t0
            except Exception as e:  # noqa: BLE001 - shown in the results panel
                return gen, title, None, e, 0.0
        task = Task(work)
        task.done.connect(self._simulated)
        task.begin()

    def _simulated(self, outcome, error):
        if error:
            return
        gen, title, result, failed, seconds = outcome
        if gen != self._gen:                # asked for again since: this one is out of date
            return
        if failed:
            self.results.empty(title, f"Error: {failed}")
        elif not result.pools:
            self.results.empty(title, "None of these weapons can attack this target (out of range, or not visible).")
        else:
            self.results.show_result(title, result, seconds)
            self.right.show_result(result)
            asked = getattr(self, "_asked", None)
            if asked and asked[0] == gen:                   # what is on show, as it was asked (the Servitor's bridge)
                self.last_duel = dict(zip(("attacker_list", "attacker_index", "defender_list", "defender_index",
                                           "attacker", "defender", "conditions", "weapons", "trials"), asked[1:]),
                                      result=result, at=time.time())


def open_duel(app: "App", attacker, attacker_index: int, defender, defender_index: int, phase: str = "shooting",
              flags=(), distance: float | None = None, stratagems=()) -> tuple[AuspexWindow, list[str]]:
    """Open the Auspex on one duel, set up as asked (the Servitor's bridge, the Field Holomap): the two lists
    (SavedList) and their units, the phase, the distance (the shooting phase's), board states and the
    attacker's stratagems, each ticked on the side it belongs to if this matchup offers it. The window, and
    what wasn't offered."""
    win = app.open_tool("auspex", Selection(attacker, defender))
    for panel, index in ((win.left, attacker_index), (win.right, defender_index)):
        panel.units_tree.select(index)
        panel.on_unit()
    if phase != win.phase:
        win.set_phase(phase)
    if distance is not None and phase == "shooting":
        win.left._range_box.setEditText(f'{distance:g}"')
    missing = []
    for key in [f"flag:{f}" for f in flags] + [f"strat:{s}" for s in stratagems]:
        panel = win.right if key.startswith("flag:target.") else win.left
        if key in panel.options.offered:
            panel.options.set_ticked(key, True)
        elif key in win.right.options.offered:
            win.right.options.set_ticked(key, True)
        else:
            missing.append(key.split(":", 1)[1])
    win.schedule()
    return win, missing


@register_tool("auspex", "Armies Auspex", "One unit (with its Leader/Support) against another: expected damage, "
               "models slain and the full distribution, with the rules UWUr applies.", order=10)
def open_auspex(app: "App", selection: Selection) -> AuspexWindow:
    return AuspexWindow(app, selection)

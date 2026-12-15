"""Split Units: the dialog the Armies Auspex and the Engagement Optimizer open from an army's Split Units
button. Each unit UWUr can split is a line: a tick box when one rule splits it, a choice among its rules
(or none) when several do. A TRANSPORT's rule says how many the list has: a Venom splits one unit."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from command_center.lists.split import Choices, split_options, split_problem, transports
from command_center.lists.store import SavedList
from command_center.ui.widgets import Combo, Tick, button, label

NO_SPLIT = "No split"


def rule_label(option, have: dict) -> str:
    """"Combat Squads", or "Venom (the list has 2)" for a transport's rule."""
    if not option.transport:
        return option.rule
    n = have.get(option.rule, 0)
    return f"{option.rule} (the list has {n}: {'one unit' if n == 1 else f'{n} units'})"


def split_tip(option) -> str:
    """The two units a split makes, model by model."""
    lines = []
    for part in option.parts:
        models = ", ".join(f"{n} {m}" for m, n in (part.counts or {}).items() if n)
        lines.append(f"{part.name}: {models}")
    return "\n".join(lines)


class SplitDialog(QDialog):
    """army: the list as saved (not split); choices: what is split now. After exec(), `choices` holds the
    user's (when accepted)."""

    def __init__(self, parent: QWidget, engine, army: SavedList, choices: Choices):
        super().__init__(parent)
        self.setWindowTitle(f"Split Units: {army.title}")
        self.engine, self.army = engine, army
        self.choices: Choices = dict(choices)
        self.ticks: dict[int, Tick] = {}
        self.combos: dict[int, Combo] = {}
        col = QVBoxLayout(self)
        col.setSpacing(8)
        col.addWidget(label("Units that can be split in two in the Declare Battle Formations step, by a rule of "
                            "their own or by a TRANSPORT of the list (one unit per transport). Hover a unit for "
                            "the two units it makes.", "muted", wrap=True))
        found = split_options(engine, army)
        by_unit: dict[int, list] = {}
        for o in found:
            by_unit.setdefault(o.unit, []).append(o)
        have = transports(army)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        for row, (i, opts) in enumerate(sorted(by_unit.items())):
            name = army.labels[i]
            tip = "\n\n".join(f"{o.rule}:\n{split_tip(o)}" for o in opts)
            if len(opts) == 1:
                tick = self.ticks[i] = Tick(f"{name}  ·  {rule_label(opts[0], have)}")
                tick.setChecked(self.choices.get(i) == opts[0].rule)
                tick.setToolTip(tip)
                tick.toggled.connect(lambda on, i=i, rule=opts[0].rule: self._set(i, rule if on else None))
                grid.addWidget(tick, row, 0, 1, 2)
            else:
                lab = label(name)
                lab.setToolTip(tip)
                grid.addWidget(lab, row, 0)
                combo = self.combos[i] = Combo()
                combo.addItem(NO_SPLIT, None)
                for o in opts:
                    combo.addItem(rule_label(o, have), o.rule)
                combo.setCurrentIndex(max(0, combo.findData(self.choices.get(i))))
                combo.setToolTip(tip)
                combo.currentIndexChanged.connect(lambda _k, i=i, c=combo: self._set(i, c.currentData()))
                grid.addWidget(combo, row, 1)
        if not by_unit:
            grid.addWidget(label("No unit of this list can be split.", "muted"), 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        scroll.setMinimumWidth(460)
        col.addWidget(scroll, 1)
        self.problem = label("", "warn", wrap=True)
        col.addWidget(self.problem)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button("Cancel", self.reject))
        self.ok = button("Split", self.accept, "accent")
        bar.addWidget(self.ok)
        col.addLayout(bar)
        self.resize(560, min(520, 160 + 34 * max(1, len(by_unit))))
        self._check()

    def _set(self, i: int, rule: str | None):
        if rule:
            self.choices[i] = rule
        else:
            self.choices.pop(i, None)
        self._check()

    def _check(self):
        problem = split_problem(self.engine, self.army, self.choices) if self.choices else None
        self.problem.setText(problem or "")
        self.problem.setVisible(bool(problem))
        self.ok.setEnabled(problem is None)


def split_button(army: SavedList, on_click) -> QWidget:
    """The Split Units button, next to an army's eye button: how many units are split, if any."""
    n = sum(1 for u in army.units if u.split and u.split.part == 1)
    return button(f"Split Units ({n})" if n else "Split Units", on_click,
                  tip="Split units in two (Combat Squads, a Venom...) in the Declare Battle Formations step")

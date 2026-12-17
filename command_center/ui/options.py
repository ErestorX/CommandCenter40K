"""What UWUr says matters for one side of a matchup, as tick boxes and drop-downs: the units of its list that
can support it (uwur.api.Engine.support_options), board states, optional rules, rule choices and stratagems
(uwur.api.SituationOptions): every effect comes from a rule or a stratagem of the lists. The Armies Auspex
shows it for a duel, the Engagement Optimizer to make a unit's tests of it.

What is ticked or chosen is kept when the options are shown again (another unit, another phase), for as
long as it is offered; what is no longer offered is remembered, and not used. Hovering an option shows the
text of its rule (a RuleIndex of the sides' rules: rule_index)."""
from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from command_center.rules_text import LENT, humanize, offers_flag, rule_tooltip, tooltip
from command_center.ui.widgets import Combo, Tick, TickGrid, label

if TYPE_CHECKING:
    from uwur.api import SituationOptions, SupportOption

NO_CHOICE = "—"                  # a rule choice not made
CORE_STATE = "A board state the core rules use."
LASTS = {"attack": "for one attacking unit's attacks", "phase": "until the end of the phase",
         "turn": "until the end of the turn", "command": "until the start of your next Command phase",
         "battle": "until the end of the battle"}            # how long a stratagem's effect lasts (Resource.lasts)
SCOPE = {"friendly": "helps this unit", "enemy": "hinders its opponent", "friendly/enemy": "helps this unit, "
         "hinders its opponent"}


class RuleIndex:
    """The rules a matchup's options name, by name: their texts for the options' tooltips. A name is found
    as written, whatever its case, or as UWUr's slug of it; an optional step some rule tests ("used:war_cry")
    finds that rule."""

    def __init__(self):
        self._by: dict[str, tuple[object, str]] = {}
        self._used: dict[str, tuple[object, str]] = {}          # an optional step -> the rule testing it

    @staticmethod
    def _keys(name: str) -> list[str]:
        from uwur.db import slug
        return [name, name.lower(), slug(name)]

    def add(self, rule, source: str = "") -> None:
        from uwur.api.catalog import walk
        from uwur.conditions import Flag
        for key in self._keys(rule.name):
            self._by.setdefault(key, (rule, source))
        for e in rule.effects:
            for c in walk(e.condition):
                if isinstance(c, Flag) and c.name.startswith("used."):
                    self._used.setdefault(c.name[5:], (rule, source))

    def get(self, name: str):
        """(rule, where it comes from), or None. A rule a supporting unit lends is found by its own name, from
        that unit."""
        keys = self._keys(name)
        found = next((table[k] for table in (self._by, self._used) for k in keys if k in table), None)
        if found is None and (m := LENT.match(name)):
            rule, _ = self.get(m.group(1)) or (None, "")
            return (rule, m.group(2)) if rule is not None else None
        return found

    def part(self, name: str) -> str:
        """A rule's tooltip part (its name alone when it isn't known)."""
        found = self.get(name)
        return rule_tooltip(*found) if found else f"<b>{name}</b>"


def rule_index(engine, sides) -> RuleIndex:
    """The rules of the sides (uwur.api.Side) of a matchup: those in play for their units (their abilities,
    army and detachment rules, enhancements) and the stratagems they can use."""
    index = RuleIndex()
    for side in sides:
        if side is None:
            continue
        try:
            for r in engine.rules(side):
                index.add(r.rule, r.source)
            for st in engine.stratagems(side.view, side.detachments):
                index.add(st)
        except ValueError:                  # a unit UWUr can't build: no texts for it
            continue
    return index


def support_tooltip(option: "SupportOption", rules: RuleIndex) -> str:
    """What a supporting unit lends: each rule, what it does for the unit, its range and its text."""
    parts = [f"<b>{escape(option.name)}</b>: taken to be within range of its auras."]
    for lr in option.rules:
        how = [SCOPE.get(lr.scope, lr.scope)]
        if lr.range:
            how.append(f'within {lr.range}"')
        if lr.optional:
            how.append("optional: tick it in Optional rules")
        if lr.flags:
            how.append("needs " + ", ".join(humanize(f) for f in lr.flags))
        parts.append(f"<i>{escape(' · '.join(how))}</i><br>" + rules.part(lr.name))
    return tooltip(*parts)


class OptionsBox(QScrollArea):
    """One side's options. `changed` is emitted with the key of what the user changed ("flag:attacker.charged",
    "rule:<optional rule>", "strat:<stratagem>", "choice:<rule>", "support:<unit label>").
    A supporting unit lends its rules to the duel: the options to show are UWUr's for the side with it."""

    changed = Signal(str)

    def __init__(self, role: str):
        super().__init__()
        self.role = role
        self.ticked: set[str] = set()                # "flag:…", "rule:…", "strat:…", "support:…"
        self.chosen: dict[str, str | list[str]] = {}
        self.support_offers: list[tuple[str, "SupportOption"]] = []     # (unit label, what it can lend)
        self.offered: set[str] = set()               # what is shown now
        self.hidden_flags: set[str] = set()          # flags the window sets itself ("attacker.engaged": its range box)
        self._ticks: dict[str, Tick] = {}            # its tick box, by key
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self._host = QWidget()
        self._col = QVBoxLayout(self._host)
        self._col.setContentsMargins(0, 0, 0, 0)
        self._col.setSpacing(2)
        self.setWidget(self._host)

    # ---------------- what is selected ----------------
    def _on(self, kind: str) -> list[str]:
        return [k.split(":", 1)[1] for k in sorted(self.ticked & self.offered) if k.startswith(kind + ":")]

    def flags(self) -> list[str]:
        return self._on("flag")

    def activated(self) -> list[str]:
        return self._on("rule")

    def stratagems(self) -> list[str]:
        return self._on("strat")

    def selections(self) -> dict[str, str | list[str]]:
        return {r: v for r, v in self.chosen.items() if f"choice:{r}" in self.offered and v not in (NO_CHOICE, [], "")}

    def support(self) -> list[str]:
        """The labels of the supporting units ticked (of those offered), in the list's order."""
        return [lab for lab, _ in self.support_offers if f"support:{lab}" in self.ticked]

    def helpers(self) -> list[str]:
        """The names of the units ticked to support this one, as UWUr names the rules they lend."""
        return [o.name for lab, o in self.support_offers if f"support:{lab}" in self.ticked]

    def set_support(self, offers: list[tuple[str, "SupportOption"]]):
        """The units that can support this one (shown with the next show_options)."""
        self.support_offers = list(offers)

    def set_selected(self, flags=(), rules=(), stratagems=(), choices=None, support=()):
        """Tick and choose these, and nothing else (none: clear it all)."""
        self.ticked = ({f"flag:{f}" for f in flags} | {f"rule:{r}" for r in rules}
                       | {f"strat:{s}" for s in stratagems} | {f"support:{u}" for u in support})
        self.chosen = dict(choices or {})
        if self._last is not None:
            self.show_options(self._last)

    # ---------------- shown ----------------
    _last: "SituationOptions | None" = None
    _rules: RuleIndex = RuleIndex()

    def show_options(self, opts: "SituationOptions", rules: RuleIndex | None = None):
        """rules: the texts the tooltips show (none: the last ones given)."""
        self._last = opts
        self._rules = rules = rules or self._rules
        col = self._col
        _clear(col)
        self.offered = set()
        self._ticks = {}
        role = self.role

        grid: list[TickGrid] = []                   # the section's tick boxes: in columns

        def section(title: str):
            col.addWidget(label(title, "muted"))
            grid[:] = [TickGrid()]
            col.addWidget(grid[0])

        def tick(key: str, text: str, tip: str = ""):
            self.offered.add(key)
            t = Tick(text)
            t.setChecked(key in self.ticked)
            if tip:
                t.setToolTip(tooltip(tip))
            t.toggled.connect(lambda on, key=key: self.set_ticked(key, on))
            self._ticks[key] = t
            grid[0].add(t)

        if self.support_offers:
            section("Supporting units (lend their auras and abilities)")
            for lab, option in self.support_offers:
                self.offered.add(f"support:{lab}")
                t = Tick(lab)
                t.setChecked(f"support:{lab}" in self.ticked)
                t.setToolTip(support_tooltip(option, rules))
                t.toggled.connect(lambda on, key=f"support:{lab}": self.set_ticked(key, on))
                self._ticks[f"support:{lab}"] = t
                grid[0].add(t)
        flags = [f for f in opts.flags
                 if f not in self.hidden_flags and offers_flag(role, f, opts.flags[f], self.helpers())]
        if flags:
            section("Board state")
            for f in flags:
                tested = opts.flags[f]
                tick(f"flag:{f}", humanize(f), "<br>".join(["<i>Used by:</i>", *(rules.part(r) for r in tested)])
                     if tested else CORE_STATE)
        optional = opts.optional.get(role, [])
        if optional:
            section("Optional rules (used this time)")
            for r in optional:
                tick(f"rule:{r}", humanize(r) if r == r.lower() else r, rules.part(r))
        choices = opts.choices.get(role, {})
        if choices:
            section("Rule choices")
            for rule, ch in choices.items():
                self.offered.add(f"choice:{rule}")
                tip = tooltip(rules.part(rule))
                if ch.picks > 1:
                    head = label(f"{rule} (up to {ch.picks})")
                    head.setToolTip(tip)
                    col.addWidget(head)
                    picks = TickGrid()
                    col.addWidget(picks)
                    picked = self.chosen.get(rule) or []
                    picked = picked if isinstance(picked, list) else [picked]
                    for lab in ch.labels:
                        t = Tick(humanize(lab))
                        t.setToolTip(tip)
                        t.setChecked(lab in picked)
                        t.toggled.connect(lambda on, rule=rule, lab=lab, n=ch.picks: self.pick(rule, lab, on, n))
                        picks.add(t)
                    continue
                row = QHBoxLayout()
                row.setSpacing(4)
                name = label(rule)
                name.setToolTip(tip)
                row.addWidget(name)
                box = Combo()
                box.setToolTip(tip)
                box.addItem(NO_CHOICE, NO_CHOICE)
                for lab in ch.labels:
                    box.addItem(humanize(lab) if ch.kind == "option" else lab, lab)
                box.setCurrentIndex(max(0, box.findData(self.chosen.get(rule, NO_CHOICE))))
                box.activated.connect(lambda _i, rule=rule, box=box: self.choose(rule, box.currentData()))
                row.addWidget(box)
                row.addStretch(1)
                col.addLayout(row)
        strats = opts.stratagems.get(role, [])
        if strats:
            section("Stratagems")
            costs = {r.name: r for r in getattr(opts, "resources", {}).get(role, []) if r.kind == "stratagem"}
            for s in strats:
                r = costs.get(s)
                lasts = f"<i>Lasts {LASTS[r.lasts]}.</i><br>" if r is not None and r.lasts in LASTS else ""
                tick(f"strat:{s}", f"{s} · {r.cp} CP" if r is not None else s, lasts + rules.part(s))
        if not self.offered:
            col.addWidget(label("Nothing to choose for this unit here.", "muted", wrap=True))
        col.addStretch(1)

    # ---------------- changed by the user (or a test) ----------------
    def set_ticked(self, key: str, on: bool):
        """Tick or untick one (by the user, or from here: its box follows)."""
        (self.ticked.add if on else self.ticked.discard)(key)
        box = self._ticks.get(key)
        if box is not None and box.isChecked() != on:
            box.blockSignals(True)
            box.setChecked(on)
            box.blockSignals(False)
        self.changed.emit(key)

    def choose(self, rule: str, value: str):
        self.chosen[rule] = value
        self.changed.emit(f"choice:{rule}")

    def pick(self, rule: str, lab: str, on: bool, picks: int):
        """A rule letting several options be picked together: one more, or one less (the oldest goes
        when there would be too many)."""
        picked = self.chosen.get(rule) or []
        picked = [p for p in (picked if isinstance(picked, list) else [picked]) if p != lab]
        if on:
            picked = (picked + [lab])[-picks:]
        self.chosen[rule] = picked
        self.changed.emit(f"choice:{rule}")


def merge_options(all_opts: list["SituationOptions"]) -> "SituationOptions | None":
    """Several matchups' options as one: everything any of them offers (a unit's tests, made before its
    opponents are known)."""
    from uwur.api import Choice, SituationOptions
    if not all_opts:
        return None
    out = SituationOptions()
    for o in all_opts:
        for f, rules in o.flags.items():
            have = out.flags.setdefault(f, [])
            have += [r for r in rules if r not in have]
        for side in ("attacker", "defender"):
            have = out.optional.setdefault(side, [])
            have += [r for r in o.optional.get(side, []) if r not in have]
            strats = out.stratagems.setdefault(side, [])
            strats += [s for s in o.stratagems.get(side, []) if s not in strats]
            for rule, ch in o.choices.get(side, {}).items():
                mine = out.choices.setdefault(side, {}).setdefault(rule, Choice(rule, ch.kind, [], side, ch.picks))
                mine.labels += [x for x in ch.labels if x not in mine.labels]
    return out


def _clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _clear(item.layout())

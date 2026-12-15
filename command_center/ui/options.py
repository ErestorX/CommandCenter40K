"""What UWUr says matters for one side of a matchup, as tick boxes and drop-downs: the units of its list that
can support it (uwur.api.Engine.support_options), board states, optional rules, rule choices and stratagems
(uwur.api.SituationOptions), and extra effects (ready-made or written in UWUr's DSL). The Armies Auspex shows
it for a duel, the Engagement Optimizer to make a unit's tests of it.

What is ticked or chosen is kept when the options are shown again (another unit, another phase), for as
long as it is offered; what is no longer offered is remembered, and not used. Hovering an option shows the
text of its rule (a RuleIndex of the sides' rules: rule_index)."""
from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from command_center.rules_text import (EXTRA_PRESETS, LENT, extra_label, extra_problem, humanize, offers_flag,
                                       rule_tooltip, tooltip)
from command_center.ui.widgets import Combo, Tick, button, label, restyle

if TYPE_CHECKING:
    from uwur.api import SituationOptions, SupportOption

NO_CHOICE = "—"                  # a rule choice not made
CORE_STATE = "A board state the core rules use."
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
    "rule:<optional rule>", "strat:<stratagem>", "choice:<rule>", "support:<unit label>", "extra:<effect>").
    A supporting unit lends its rules to the duel: the options to show are UWUr's for the side with it."""

    changed = Signal(str)

    def __init__(self, role: str):
        super().__init__()
        self.role = role
        self.ticked: set[str] = set()                # "flag:…", "rule:…", "strat:…", "support:…", "extra:…"
        self.chosen: dict[str, str | list[str]] = {}
        self.custom: list[str] = []                  # extra effects the user wrote, besides the presets
        self.support_offers: list[tuple[str, "SupportOption"]] = []     # (unit label, what it can lend)
        self.offered: set[str] = set()               # what is shown now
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

    def extras(self) -> list[str]:
        """The extra effects ticked, in UWUr's DSL."""
        return [e for e in self._extra_offers() if f"extra:{e}" in self.ticked]

    def helpers(self) -> list[str]:
        """The names of the units ticked to support this one, as UWUr names the rules they lend."""
        return [o.name for lab, o in self.support_offers if f"support:{lab}" in self.ticked]

    def _extra_offers(self) -> list[str]:
        return [e for _, e in EXTRA_PRESETS.get(self.role, [])] + self.custom

    def set_support(self, offers: list[tuple[str, "SupportOption"]]):
        """The units that can support this one (shown with the next show_options)."""
        self.support_offers = list(offers)

    def set_selected(self, flags=(), rules=(), stratagems=(), choices=None, support=(), extras=()):
        """Tick and choose these, and nothing else (none: clear it all)."""
        self.ticked = ({f"flag:{f}" for f in flags} | {f"rule:{r}" for r in rules}
                       | {f"strat:{s}" for s in stratagems} | {f"support:{u}" for u in support}
                       | {f"extra:{e}" for e in extras})
        self.chosen = dict(choices or {})
        self.custom += [e for e in extras if e not in self._extra_offers()]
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

        def section(title: str):
            col.addWidget(label(title, "muted"))

        def tick(key: str, text: str, tip: str = ""):
            self.offered.add(key)
            t = Tick(text)
            t.setChecked(key in self.ticked)
            if tip:
                t.setToolTip(tooltip(tip))
            t.toggled.connect(lambda on, key=key: self.set_ticked(key, on))
            self._ticks[key] = t
            col.addWidget(t)

        if self.support_offers:
            section("Supporting units (lend their auras and abilities)")
            for lab, option in self.support_offers:
                self.offered.add(f"support:{lab}")
                t = Tick(lab)
                t.setChecked(f"support:{lab}" in self.ticked)
                t.setToolTip(support_tooltip(option, rules))
                t.toggled.connect(lambda on, key=f"support:{lab}": self.set_ticked(key, on))
                self._ticks[f"support:{lab}"] = t
                col.addWidget(t)
        flags = [f for f in opts.flags if offers_flag(role, f, opts.flags[f], self.helpers())]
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
                    picked = self.chosen.get(rule) or []
                    picked = picked if isinstance(picked, list) else [picked]
                    for lab in ch.labels:
                        t = Tick(humanize(lab))
                        t.setToolTip(tip)
                        t.setChecked(lab in picked)
                        t.toggled.connect(lambda on, rule=rule, lab=lab, n=ch.picks: self.pick(rule, lab, on, n))
                        col.addWidget(t)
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
            for s in strats:
                tick(f"strat:{s}", s, rules.part(s))
        if not self.offered:
            col.addWidget(label("UWUr offers nothing to choose for this unit here.", "muted", wrap=True))
        section("Extra effects (a buff from outside the list, or a what if)")
        for effect in self._extra_offers():
            tick(f"extra:{effect}", extra_label(effect),
                 f"<b>{escape(extra_label(effect))}</b><br>In UWUr's rules language: <code>{escape(effect)}</code>")
        self._add_extra_row(col)
        col.addStretch(1)

    def _add_extra_row(self, col):
        """A line to write another extra effect in UWUr's DSL."""
        row = QHBoxLayout()
        row.setSpacing(4)
        self.extra_edit = edit = QLineEdit()
        edit.setPlaceholderText("off: reroll hit ones" if self.role == "attacker" else "def: hit-1")
        edit.setToolTip(tooltip("An effect in UWUr's rules language (its docs/encoding.md): <code>off:</code> this "
                                "unit's attacks, <code>def:</code> the attacks against it, <code>self:</code> its "
                                "characteristics. E.g. <code>off: hit+1, AP improve 1</code>, "
                                "<code>def: core Feel No Pain 5+</code>, <code>self: InSv best 4</code>."))
        edit.returnPressed.connect(self.add_extra)
        edit.textEdited.connect(lambda _t: (restyle(edit, state=None), self.extra_note.setVisible(False)))
        row.addWidget(edit, 1)
        row.addWidget(button("Add", self.add_extra))
        col.addLayout(row)
        self.extra_note = label("", "warn", wrap=True)
        self.extra_note.setVisible(False)
        col.addWidget(self.extra_note)

    def add_extra(self, text: str | None = None) -> str:
        """Add the extra effect written (or given), ticked. Why it can't be ("" when it was added)."""
        effect = " ".join((self.extra_edit.text() if text is None else text).split())
        if not effect:
            return "nothing written"
        problem = extra_problem(effect)
        if problem:
            restyle(self.extra_edit, state="bad")
            self.extra_note.setText(f"UWUr can't use this: {problem}")
            self.extra_note.setVisible(True)
            return problem
        if effect not in self._extra_offers():
            self.custom.append(effect)
        self.ticked.add(f"extra:{effect}")
        self.show_options(self._last)
        self.changed.emit(f"extra:{effect}")
        return ""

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

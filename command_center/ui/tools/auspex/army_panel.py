"""One side of the Armies Auspex window: an army, its selected unit (with the characters the list attaches
to it), and role-specific options: the weapons in firing order for the attacker, the wound allocation order
for the defender, and for both what UWUr says matters in this matchup (board states, optional rules, rule
choices, stratagems)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from command_center.lists.store import SavedList
from command_center.rules_text import ability_label, flag_side, humanize
from command_center.ui.theme import C
from command_center.ui.views.rules import show_list_rules, show_unit_rules
from command_center.ui.widgets import Combo, EyeButton, Panel, Table, Tick, button, label

if TYPE_CHECKING:
    from uwur.api import SituationOptions

    from command_center.ui.tools.auspex.window import AuspexWindow

NO_CHOICE = "—"                  # a rule choice not made


def faction_name(engine, army: SavedList) -> str:
    try:
        return engine.faction(army.spec.view).name
    except ValueError:
        return army.spec.view


class ArmyPanel(Panel):
    """One third of the Armies Auspex window."""

    RANGE_ANY = "∞"
    RANGES = [RANGE_ANY, '1"', '6"', '9"', '12"', '18"', '24"', '36"', '48"']

    def __init__(self, win: "AuspexWindow", army: SavedList, role: str, state: dict | None = None):
        super().__init__()
        self.win, self.army, self.role = win, army, role
        self.engine = win.ctx.engine
        self.index: int | None = None               # the selected unit, in the list
        self.ticked: set[str] = set((state or {}).get("ticked", ()))    # "flag:…", "rule:…", "strat:…"
        self.chosen: dict[str, str | list[str]] = dict((state or {}).get("chosen", {}))
        self.offered: set[str] = set()               # what the matchup offers now: ticked keys of others are kept, unused
        self.weapon_order: list[str] = []            # weapon names, in firing order
        self.checked: dict[tuple[str, str], bool] = {}      # (weapon, profile) -> fires
        self.choices = []                            # uwur WeaponChoice of the phase, as the table shows them
        self.order: list[str] = []                   # defender: model types, in allocation order
        attacker = role == "attacker"

        col = QVBoxLayout(self)
        col.setContentsMargins(10, 10, 10, 10)
        col.setSpacing(0)
        col.addWidget(label("ATTACKER" if attacker else "DEFENDER", "att" if attacker else "def"))
        col.addWidget(label(faction_name(self.engine, army), "h2"))
        head = QHBoxLayout()
        sub = "  ·  ".join(x for x in (army.name, f"{army.spec.points} pts" if army.spec.points else "",
                                       ", ".join(army.spec.detachments)) if x)
        head.addWidget(label(sub, "muted", wrap=True), 1)
        head.addWidget(EyeButton(lambda: show_list_rules(self.win, self.engine, self.army),
                                 "Army rules, detachments and stratagems"), 0, Qt.AlignTop)
        col.addLayout(head)
        col.addSpacing(6)

        self.units_tree = Table([("unit", "Unit"), ("n", "Models"), ("pts", "Pts")], [-200, 60, 50], rows=4)
        for i, (spec, name) in enumerate(zip(army.units, army.labels)):
            try:
                built = self.engine.build(army.side(i), army.spec.selections)
                self.units_tree.add_row((name, len(built.unit.models), built.points), key=i)
            except ValueError as e:
                item = self.units_tree.add_row((f"{name}  (can't be built)", "", ""), key=i, color=C["dim"])
                item.setToolTip(0, str(e))
        self.units_tree.itemSelectionChanged.connect(self.on_unit)
        col.addWidget(self.units_tree, 2)
        col.addSpacing(6)

        mh = QHBoxLayout()
        mh.setSpacing(4)
        mh.addWidget(label("Models", "muted"))
        mh.addWidget(EyeButton(self._show_rules, "Abilities of every model in the unit"))
        mh.addStretch(1)
        col.addLayout(mh)
        col.addSpacing(2)
        self.models_tree = Table([("m", "Model"), ("n", "#"), ("mv", "M"), ("t", "T"), ("sv", "Sv"), ("inv", "Inv"),
                                  ("w", "W")], [-150, 34, 40, 34, 40, 40, 34], rows=3, fixed=True, selectable=False)
        col.addWidget(self.models_tree)
        col.addSpacing(6)

        if attacker:
            wh = QHBoxLayout()
            wh.addWidget(label("Weapons, in firing order (click to include / exclude, drag to reorder; "
                               "profiles of one weapon are exclusive)", "muted", wrap=True), 1)
            wh.addWidget(button("Reset order", self._reset_weapon_order), 0, Qt.AlignBottom)
            col.addLayout(wh)
            self.weapons_tree = Table([("on", "✓"), ("n", "#"), ("w", "Weapon"), ("r", "Range"), ("a", "A"),
                                       ("sk", "Skill"), ("s", "S"), ("ap", "AP"), ("d", "D"), ("kw", "Abilities")],
                                      [24, 28, -130, 44, 38, 38, 30, 32, 44, -110], rows=4)
            self.weapons_tree.itemClicked.connect(lambda item, _col: self._toggle_weapon(item))
            self.weapons_tree.allow_reorder()
            self.weapons_tree.reordered.connect(self._weapons_reordered)
            col.addWidget(self.weapons_tree, 3)
        else:
            col.addWidget(self._build_allocation(), 3)
        col.addSpacing(4)
        self.note = label("", "muted", wrap=True)
        col.addWidget(self.note)
        col.addSpacing(4)
        col.addWidget(self._build_options(attacker), 2)

        first = (state or {}).get("unit")
        if first is None and army.units:
            first = next((i for i, u in enumerate(army.units) if u.attached), 0)
        if first is not None and first < len(army.units):
            self.units_tree.select(first)               # shown; the window calls on_unit() once it is built

    # ---------------- the unit ----------------
    def side(self, full: bool = True):
        """The selected unit as a side of the matchup: with what is ticked and chosen in this panel (full),
        or as the list has it."""
        if self.index is None:
            return None
        if not full:
            return self.army.side(self.index)
        on = lambda kind: [k.split(":", 1)[1] for k in sorted(self.ticked & self.offered) if k.startswith(kind + ":")]
        chosen = {r: v for r, v in self.chosen.items() if f"choice:{r}" in self.offered and v not in (NO_CHOICE, [], "")}
        return self.army.side(self.index, stratagems=on("strat"), selections=chosen, activated=on("rule"))

    def flags(self) -> set[str]:
        return {k[5:] for k in self.ticked & self.offered if k.startswith("flag:")}

    def built(self):
        side = self.side(False)
        return self.engine.build(side, side.selections) if side else None

    @property
    def name(self) -> str:
        return self.army.labels[self.index] if self.index is not None else ""

    def state(self) -> dict:
        return {"unit": self.index, "ticked": sorted(self.ticked), "chosen": dict(self.chosen)}

    def on_unit(self):
        """The unit selected in the table becomes this side's unit."""
        i = self.units_tree.selected_key()
        if i is None or i == self.index:
            return
        self.index = i
        try:
            built = self.built()
        except ValueError as e:
            self.models_tree.clear_rows()
            self.note.setText(f"This unit can't be built: {e}")
            self.note.setVisible(True)
            self.win.unit_changed()
            return
        rows: dict[tuple[str, str], list] = {}
        for m in built.unit.models:
            key = (m.component, m.name.split("#")[0])
            if key in rows:
                rows[key][1] += 1
            else:
                rows[key] = [m, 1]
        self.models_tree.clear_rows()
        self.models_tree.set_rows(min(5, max(3, len(rows))))
        for (_, kind), (m, n) in rows.items():
            inv = m.stat("InSv")
            self.models_tree.add_row((("★ " if m.is_character else "") + kind, n, f'{m.stat("M")}"', m.stat("T"),
                                      f'{m.stat("Sv")}+', f"{inv}++" if inv else "–", m.stat("W")),
                                     color=C["def"] if m.is_character else None)
        self.note.setText("\n".join(built.notes))
        self.note.setVisible(bool(built.notes))
        if self.role == "attacker":
            self.weapon_order, self.checked = [], {}
        else:
            self._fill_allocation(built, reset=True)
        self.win.unit_changed()

    def _show_rules(self):
        if self.index is not None:
            show_unit_rules(self.win, self.engine, self.side(), self.name)

    # ---------------- what the matchup offers ----------------
    def _build_options(self, attacker: bool) -> QGroupBox:
        box = QGroupBox("Attacker: situation and rules" if attacker else "Defender: situation and rules")
        outer = QVBoxLayout(box)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(4)
        if attacker:
            row = QHBoxLayout()
            row.setSpacing(4)
            row.addWidget(label("Distance to the target"))
            rng = self._range_box = Combo()
            rng.addItems(self.RANGES)
            rng.setEditable(True)
            rng.setInsertPolicy(Combo.NoInsert)
            rng.setMinimumContentsLength(4)
            rng.setToolTip("Inches between the units. ∞: in range, but within no half range or \"within X\" band.\n"
                           "Weapons out of range don't shoot; Rapid Fire, Melta and auras within X apply when close enough.")
            rng.activated.connect(lambda _i: self.win.schedule())
            rng.editTextChanged.connect(lambda _text: self._on_range())
            row.addWidget(rng)
            row.addStretch(1)
            outer.addLayout(row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self._options_host = QWidget()
        self._options_col = QVBoxLayout(self._options_host)
        self._options_col.setContentsMargins(0, 0, 0, 0)
        self._options_col.setSpacing(2)
        scroll.setWidget(self._options_host)
        outer.addWidget(scroll, 1)
        return box

    def distance(self) -> float | None:
        if self.role != "attacker":
            return None
        try:
            return self.parse_range(self._range_box.currentText())
        except ValueError:
            return None

    def _on_range(self):
        try:
            self.parse_range(self._range_box.currentText())
            ink = C["ink"]
        except ValueError:
            ink = C["warn"]                     # not a distance: ignored
        self._range_box.lineEdit().setStyleSheet(f"color: {ink};")
        self.win.schedule()

    @classmethod
    def parse_range(cls, text: str) -> float | None:
        """'∞' or nothing: None; '18"' or '18': 18.0. Else ValueError."""
        t = text.strip().rstrip('"').strip().replace(",", ".")
        if t in ("", cls.RANGE_ANY):
            return None
        d = float(t)
        if d < 0:
            raise ValueError(text)
        return d

    def set_options(self, opts: "SituationOptions"):
        """Show what UWUr says matters for this side in the matchup. What was ticked or chosen is kept,
        for as long as it is offered (and remembered when it isn't)."""
        col = self._options_col
        while col.count():
            item = col.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                _clear(item.layout())
        self.offered = set()
        role = self.role

        def section(title: str):
            col.addWidget(label(title, "muted"))

        def tick(key: str, text: str, tip: str = ""):
            self.offered.add(key)
            t = Tick(text)
            t.setChecked(key in self.ticked)
            if tip:
                t.setToolTip(tip)
            t.toggled.connect(lambda on, key=key: self._ticked(key, on))
            col.addWidget(t)
            return t

        flags = [f for f in opts.flags if flag_side(f) == role]
        if flags:
            section("Board state")
            for f in flags:
                rules = opts.flags[f]
                tick(f"flag:{f}", humanize(f), ("Tested by: " + ", ".join(rules)) if rules else "")
        optional = opts.optional.get(role, [])
        if optional:
            section("Optional rules (used this time)")
            for r in optional:
                tick(f"rule:{r}", humanize(r) if r == r.lower() else r)
        choices = opts.choices.get(role, {})
        if choices:
            section("Rule choices")
            for rule, ch in choices.items():
                self.offered.add(f"choice:{rule}")
                if ch.picks > 1:
                    col.addWidget(label(f"{rule} (up to {ch.picks})"))
                    picked = self.chosen.get(rule) or []
                    picked = picked if isinstance(picked, list) else [picked]
                    for lab in ch.labels:
                        t = Tick(humanize(lab))
                        t.setChecked(lab in picked)
                        t.toggled.connect(lambda on, rule=rule, lab=lab, n=ch.picks: self._picked(rule, lab, on, n))
                        col.addWidget(t)
                    continue
                row = QHBoxLayout()
                row.setSpacing(4)
                row.addWidget(label(rule))
                box = Combo()
                box.addItem(NO_CHOICE, NO_CHOICE)
                for lab in ch.labels:
                    box.addItem(humanize(lab) if ch.kind == "option" else lab, lab)
                current = self.chosen.get(rule, NO_CHOICE)
                box.setCurrentIndex(max(0, box.findData(current)))
                box.activated.connect(lambda _i, rule=rule, box=box: self._chose(rule, box.currentData()))
                row.addWidget(box)
                row.addStretch(1)
                col.addLayout(row)
        strats = opts.stratagems.get(role, [])
        if strats:
            section("Stratagems")
            for s in strats:
                tick(f"strat:{s}", s)
        if not self.offered:
            col.addWidget(label("Nothing to choose for this unit in this matchup.", "muted", wrap=True))
        col.addStretch(1)

    def _ticked(self, key: str, on: bool):
        (self.ticked.add if on else self.ticked.discard)(key)
        if key.startswith("flag:"):
            self.win.refresh_weapons()          # [CLOSE-QUARTERS] weapons follow "engaged"
        self.win.schedule()

    def _chose(self, rule: str, value: str):
        self.chosen[rule] = value
        self.win.schedule()

    def _picked(self, rule: str, lab: str, on: bool, picks: int):
        picked = self.chosen.get(rule) or []
        picked = [p for p in (picked if isinstance(picked, list) else [picked]) if p != lab]
        if on:
            picked = (picked + [lab])[-picks:]
        self.chosen[rule] = picked
        self.win.schedule()

    # ---------------- allocation (defender only) ----------------
    def _build_allocation(self) -> QGroupBox:
        box = QGroupBox("Wound allocation order (drag to reorder)")
        col = QVBoxLayout(box)
        col.setContentsMargins(6, 6, 6, 6)
        col.setSpacing(4)
        self.alloc_tree = Table([("i", "#"), ("m", "Models"), ("sv", "Save"), ("w", "W")], [30, -170, 70, 36], rows=3)
        self.alloc_tree.allow_reorder()
        self.alloc_tree.reordered.connect(self._reordered)
        col.addWidget(self.alloc_tree, 1)
        row = QHBoxLayout()
        row.addWidget(label("CHARACTER models come last, whatever the order.", "muted", wrap=True), 1)
        row.addWidget(button("Reset order", self._reset_order))
        col.addLayout(row)
        return box

    def _fill_allocation(self, built, reset=True):
        """The unit's model types that are not CHARACTERs: the most numerous first, single models after."""
        kinds: dict[str, list] = {}
        for m in built.unit.models:
            if not m.is_character:
                kinds.setdefault(m.name.split("#")[0], []).append(m)
        default = sorted(kinds, key=lambda k: -len(kinds[k]))
        if reset or sorted(self.order) != sorted(default):
            self.order = default
        self._kinds = kinds
        self._show_allocation()

    def _show_allocation(self):
        t = self.alloc_tree
        t.clear_rows()
        for i, kind in enumerate(self.order):
            m = self._kinds[kind][0]
            inv = m.stat("InSv")
            t.add_row((i + 1, f"{kind} ×{len(self._kinds[kind])}", f'{m.stat("Sv")}+' + (f" / {inv}++" if inv else ""),
                       m.stat("W")), key=kind)

    def _reset_order(self):
        built = self.built()
        if built:
            self._fill_allocation(built, reset=True)
            self.win.schedule()

    def _reordered(self):
        self.order = self.alloc_tree.keys()
        self._show_allocation()
        self.win.schedule()

    def allocation(self) -> list[str]:
        return list(self.order) if self.role == "defender" else []

    # ---------------- weapons (attacker only) ----------------
    def set_weapons(self, choices):
        """This phase's weapons (uwur WeaponChoice), shown in firing order: a weapon new to the table goes
        last, ticked if UWUr fires it by default (one profile of several: the first)."""
        self.choices = choices
        for w in choices:
            if w.name not in self.weapon_order:
                self.weapon_order.append(w.name)
                for p in w.profiles:
                    self.checked.setdefault((w.name, p), p == w.default)
        self._show_weapons()

    def _phase_weapons(self):
        by_name = {w.name: w for w in self.choices}
        return [by_name[n] for n in self.weapon_order if n in by_name]

    def _rows(self) -> list[tuple]:
        """(weapon choice, profile) per row of the table."""
        return [(w, p) for w in self._phase_weapons() for p in w.profiles]

    def _profile(self, weapon: str, profile: str):
        built = self.built()
        for m in built.unit.models if built else []:
            for w in m.weapons:
                if w.name == weapon:
                    return next((p for p in w.profiles if p.name == profile), None)
        return None

    def _show_weapons(self):
        t = self.weapons_tree
        t.clear_rows()
        for i, (w, prof) in enumerate(self._rows()):
            on = self.checked.get((w.name, prof), False)
            p = self._profile(w.name, prof)
            if p is None:
                continue
            rng = "Melee" if p.range is None else f'{p.range}"'
            item = t.add_row(("✓" if on else "", w.count, prof, rng, str(p.A), f"{p.skill}+" if p.skill else "N/A", p.S,
                              str(p.AP), str(p.D), ", ".join(ability_label(a) for a in p.abilities)),
                             key=i, color=None if on else C["dim"])
            if w.default is None and not on:
                item.setToolTip(2, "Off by default: [CLOSE-QUARTERS], while the unit isn't engaged and has other ranged weapons")
        if not t.keys():
            t.add_row(("", "", "No weapons for this phase", "", "", "", "", "", "", ""))

    def selected_weapons(self) -> list[str]:
        """The weapons that fire, in firing order, as uwur.api's duel takes them ("Weapon:Profile")."""
        out = []
        for w in self._phase_weapons():
            prof = next((p for p in w.profiles if self.checked.get((w.name, p))), None)
            if prof:
                out.append(w.arg(prof))
        return out

    def toggle_weapon(self, row: int):
        rows = self._rows()
        if not 0 <= row < len(rows):
            return
        w, prof = rows[row]
        on = not self.checked.get((w.name, prof), False)
        for p in w.profiles:                    # profiles of one weapon are alternatives
            self.checked[(w.name, p)] = False
        self.checked[(w.name, prof)] = on
        self._show_weapons()
        self.weapons_tree.select(row)
        self.win.schedule()

    def _toggle_weapon(self, item):
        row = item.data(0, Qt.UserRole)
        if row is not None:
            self.toggle_weapon(row)

    def _weapons_reordered(self):
        """A row was dragged to another place: the weapons fire in the table's order (a weapon's profiles
        stay together, where its first row went)."""
        rows = self._rows()
        moved = [rows[k][0].name for k in self.weapons_tree.keys() if k is not None and k < len(rows)]
        names = list(dict.fromkeys(moved))
        others = [n for n in self.weapon_order if n not in names]
        self.weapon_order = names + others
        self._show_weapons()
        self.win.schedule()

    def _reset_weapon_order(self):
        self.weapon_order = [w.name for w in self.choices] + [n for n in self.weapon_order
                                                             if n not in {w.name for w in self.choices}]
        self._show_weapons()
        self.win.schedule()


def _clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _clear(item.layout())

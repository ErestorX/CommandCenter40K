"""One side of the Armies Auspex window: an army, its selected unit (with the characters the list attaches
to it), and role-specific options: the weapons in firing order for the attacker, the wound allocation order
for the defender (model by model, with each one's chance to survive), and for both what UWUr says matters in
this matchup (the list's units that can support this one, board states, optional rules, rule choices,
stratagems)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QVBoxLayout

from command_center.analysis.plan import alternatives_hint, hunter_hint, type_picked
from command_center.lists.store import SavedList, faction_name
from command_center.rules_text import ability_label
from command_center.ui.options import OptionsBox
from command_center.ui.split_dialog import split_button
from command_center.ui.theme import C
from command_center.ui.views.rules import show_list_rules, show_unit_rules
from command_center.ui.widgets import Combo, EyeButton, Panel, Table, button, label, pct

if TYPE_CHECKING:
    from uwur.api import DuelResult, SituationOptions

    from command_center.ui.tools.auspex.window import AuspexWindow


class ArmyPanel(Panel):
    """One third of the Armies Auspex window."""

    RANGE_ANY = "∞"
    ENGAGEMENT = "Engagement"                   # engaged with the target, 2" away: close-quarters shooting
    ENGAGEMENT_RANGE = 2.0
    RANGES = [ENGAGEMENT, RANGE_ANY, '2"', '6"', '9"', '12"', '18"', '24"', '36"', '48"']

    def __init__(self, win: "AuspexWindow", army: SavedList, role: str, state: dict | None = None):
        super().__init__()
        self.win, self.army, self.role = win, army, role
        self.engine = win.ctx.engine
        self.index: int | None = None               # the selected unit, in the list
        self.options = OptionsBox(role)
        if role == "attacker":
            self.options.hidden_flags = {"attacker.engaged"}        # the range box's Engagement
        self.options.ticked = set((state or {}).get("ticked", ()))
        self.options.chosen = dict((state or {}).get("chosen", {}))
        self.options.changed.connect(self._option_changed)
        self.weapon_order: list[str] = []            # weapon names, in firing order
        self.checked: dict[tuple[str, str], bool] = {}      # (weapon, profile) -> fires
        self.choices = []                            # uwur WeaponChoice of the phase, as the table shows them
        self.rows: dict[str, list] = {}              # defender: allocation rows (identical models), by key
        self.order: list[str] = []                   # defender: the rows, in allocation order
        self.chosen_order = False                    # defender: the user ordered them (else UWUr's order)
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
        self.split_btn = split_button(army, lambda: self.win.split_units(self))
        head.addWidget(self.split_btn, 0, Qt.AlignTop)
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
        self.units_tree.fit_rows(3, 6)
        col.addWidget(self.units_tree)
        col.addSpacing(6)

        mh = QHBoxLayout()
        mh.setSpacing(4)
        mh.addWidget(label("Models", "muted"))
        mh.addWidget(EyeButton(self._show_rules, "Abilities of every model in the unit"))
        mh.addStretch(1)
        col.addLayout(mh)
        col.addSpacing(2)
        self.models_tree = Table([("m", "Model"), ("n", "#"), ("mv", "M"), ("t", "T"), ("sv", "Sv"), ("inv", "Inv"),
                                  ("w", "W")], [-150, 34, 40, 34, 40, 40, 34], rows=3, selectable=False)
        self.models_tree.fit_rows(1, 5)
        col.addWidget(self.models_tree)
        col.addSpacing(6)

        if attacker:
            wh = QHBoxLayout()
            head = label("Weapons, in firing order (hover for how)", "muted")
            head.setToolTip("Click a weapon to include or exclude it (the profiles of one weapon are exclusive), "
                            "drag it to change the order they fire in.\nEach model (not MONSTER or VEHICLE) shoots its "
                            "[CLOSE-QUARTERS] weapons or its other ranged weapons: with both ticked, UWUr picks the "
                            "type it has more of\n(the other weapons on a tie). Ticking a weapon selects its type for "
                            "every model.")
            wh.addWidget(head, 1)
            wh.addWidget(button("Reset order", self._reset_weapon_order), 0, Qt.AlignBottom)
            col.addLayout(wh)
            self.weapons_tree = Table([("on", "✓"), ("n", "#"), ("w", "Weapon"), ("r", "Range"), ("a", "A"),
                                       ("sk", "Skill"), ("s", "S"), ("ap", "AP"), ("d", "D"), ("kw", "Abilities")],
                                      [24, 28, -130, 44, 46, 38, 30, 32, 50, -110], rows=4)      # dice: "D6+3" whole
            self.weapons_tree.headerItem().setToolTip(1, "How many models carry it")
            self.weapons_tree.headerItem().setToolTip(0, "Fired (click a row to fire it or not; drag rows to change "
                                                         "the firing order)")
            self.weapons_tree.itemClicked.connect(lambda item, _col: self._toggle_weapon(item))
            self.weapons_tree.allow_reorder()
            self.weapons_tree.reordered.connect(self._weapons_reordered)
            self.weapons_tree.fit_rows(2, 10)
            col.addWidget(self.weapons_tree)
        else:
            col.addWidget(self._build_allocation())
        col.addSpacing(4)
        self.note = label("", "muted", wrap=True)
        col.addWidget(self.note)
        col.addSpacing(4)
        col.addWidget(self._build_options(attacker), 1)            # all the room the tables don't need

        first = (state or {}).get("unit")
        if first is None and army.units:
            first = next((i for i, u in enumerate(army.units) if u.attached), 0)
        if first is not None and first < len(army.units):
            self.units_tree.select(first)               # shown; the window calls on_unit() once it is built

    TALL = 900          # px: a panel at least this tall shows more rows of its tables before they scroll

    def resizeEvent(self, event):
        """The tables are as tall as their rows, up to a limit that leaves the situation box room on a
        small screen."""
        super().resizeEvent(event)
        tall = self.height() >= self.TALL
        self.units_tree.fit_rows(3, 6 if tall else 4)
        (self.weapons_tree if self.role == "attacker" else self.alloc_tree).fit_rows(2, 10 if tall else 6)

    # ---------------- the unit ----------------
    def side(self, full: bool = True):
        """The selected unit as a side of the matchup, with the units ticked to support it: with all else
        ticked and chosen in this panel (full), or as the list has it."""
        if self.index is None:
            return None
        o = self.options
        support = [self.army.labels.index(lab) for lab in o.support() if lab in self.army.labels]
        if not full:
            return self.army.side(self.index, support=support)
        return self.army.side(self.index, stratagems=o.stratagems(), selections=o.selections(),
                              activated=o.activated(), support=support)

    def support_offers(self, phase: str) -> list:
        """The units of the list UWUr says can support this one in the phase: (label, uwur SupportOption)."""
        if self.index is None:
            return []
        try:
            found = self.engine.support_options(self.army.spec, self.index, self.role, phase)
        except ValueError:
            return []
        return [(self.army.labels[o.unit], o) for o in found]

    def flags(self) -> set[str]:
        out = set(self.options.flags())
        if self.engaged() and self.win.phase == "shooting":
            out.add("attacker.engaged")
        return out

    def engaged(self) -> bool:
        """The attacker is in Engagement Range of its target (always, in the fight phase)."""
        return self.role == "attacker" and self._range_box.currentText().strip() == self.ENGAGEMENT

    def set_phase(self, phase: str):
        """Fight: Engagement, and nothing else. Back to shooting: ∞."""
        if self.role != "attacker":
            return
        rng = self._range_box
        rng.blockSignals(True)
        rng.setEditText(self.ENGAGEMENT if phase == "fight" else self.RANGE_ANY)
        rng.blockSignals(False)
        rng.setEnabled(phase != "fight")
        self._on_range(schedule=False)

    def built(self):
        side = self.side(False)
        return self.engine.build(side, side.selections) if side else None

    @property
    def name(self) -> str:
        return self.army.labels[self.index] if self.index is not None else ""

    def state(self) -> dict:
        return {"unit": self.index, "ticked": sorted(self.options.ticked), "chosen": dict(self.options.chosen)}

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
            key = (m.component, m.type)
            if key in rows:
                rows[key][1] += 1
            else:
                rows[key] = [m, 1]
        self.models_tree.clear_rows()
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
            rng.setCurrentText(self.RANGE_ANY)
            rng.setInsertPolicy(Combo.NoInsert)
            rng.setMinimumContentsLength(len(self.ENGAGEMENT) + 3)     # its wide letters
            rng.setToolTip("Inches between the units. Engagement: engaged (2\"), only [CLOSE-QUARTERS] weapons shoot;\n"
                           "the only choice in the fight phase. ∞: in range, but within no half range or \"within X\" band.\n"
                           "Weapons out of range don't shoot; Rapid Fire, Melta and auras within X apply when close enough.")
            rng.activated.connect(lambda _i: self.win.schedule())
            rng.editTextChanged.connect(lambda _text: self._on_range())
            row.addWidget(rng)
            row.addStretch(1)
            outer.addLayout(row)
        outer.addWidget(self.options, 1)
        return box

    def distance(self) -> float | None:
        if self.role != "attacker":
            return None
        try:
            return self.parse_range(self._range_box.currentText())
        except ValueError:
            return None

    def _on_range(self, schedule: bool = True):
        try:
            self.parse_range(self._range_box.currentText())
            ink = C["ink"]
        except ValueError:
            ink = C["warn"]                     # not a distance: ignored
        self._range_box.lineEdit().setStyleSheet(f"color: {ink};")
        if schedule:
            self._show_weapons()                # in or out of Engagement: the weapons' hints
            self.win.schedule()

    @classmethod
    def parse_range(cls, text: str) -> float | None:
        """'∞' or nothing: None; 'Engagement': 2.0; '18"' or '18': 18.0. Else ValueError."""
        t = text.strip().rstrip('"').strip().replace(",", ".")
        if t in ("", cls.RANGE_ANY):
            return None
        if t == cls.ENGAGEMENT:
            return cls.ENGAGEMENT_RANGE
        d = float(t)
        if d < 0:
            raise ValueError(text)
        return d

    def set_options(self, opts: "SituationOptions", rules=None):
        """Show what UWUr says matters for this side in the matchup; rules: their texts (ui.options.RuleIndex)."""
        self.options.show_options(opts, rules)

    def _option_changed(self, key: str):
        if key.startswith("support:"):
            self.win.unit_changed()             # what it lends changes what the matchup offers
            return
        self.win.schedule()

    # ---------------- allocation (defender only) ----------------
    def _build_allocation(self) -> QGroupBox:
        box = QGroupBox("Wound allocation order (drag to reorder)")
        col = QVBoxLayout(box)
        col.setContentsMargins(6, 6, 6, 6)
        col.setSpacing(4)
        self.alloc_tree = Table([("i", "#"), ("m", "Models"), ("sv", "Save"), ("w", "W"), ("left", "Survives")],
                                [30, -150, 64, 32, 70], rows=3)
        self.alloc_tree.headerItem().setToolTip(4, "Each model's chance to be alive after the attacks (simulated); "
                                                   "for a row of several, how many are left on average")
        self.alloc_tree.allow_reorder()
        self.alloc_tree.reordered.connect(self._reordered)
        self.alloc_tree.fit_rows(2, 8)
        col.addWidget(self.alloc_tree)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(label("Precision attacks go to"))
        self.prec_box = Combo()
        self.prec_box.setMinimumContentsLength(16)
        self.prec_box.setToolTip("The CHARACTER model [PRECISION] attacks are allocated to first, while it lives")
        self.prec_box.activated.connect(lambda _i: self.win.schedule())
        row.addWidget(self.prec_box)
        row.addStretch(1)
        row.addWidget(button("Reset order", self._reset_order))
        col.addLayout(row)
        note = label("After each duel: the order UWUr used, as the rules allow (hover for more).", "muted", wrap=True)
        note.setToolTip("A row is one model, or identical ones. Models of one profile (W, Sv, invulnerable save) are "
                        "allocated together, a wounded one first; CHARACTERs (★) come last.")
        col.addWidget(note)
        return box

    def _fill_allocation(self, built, reset=True):
        """The unit's models in rows, CHARACTERs last; UWUr's order is shown after the first duel."""
        self.rows = model_rows(built.unit.models)
        if reset or sorted(self.order) != sorted(self.rows):
            self.order = self._characters_last(list(self.rows))
            self.chosen_order = False
        self._show_allocation()
        chars = [k for k in self.order if self._is_character(k)]
        chosen = self.prec_box.currentData()
        self.prec_box.clear()
        self.prec_box.addItem("UWUr's choice" if chars else "No CHARACTER", None)
        for k in chars:
            self.prec_box.addItem(k, self.rows[k][0].name)
        self.prec_box.setEnabled(bool(chars))
        if chosen is not None and self.prec_box.findData(chosen) > 0:
            self.prec_box.setCurrentIndex(self.prec_box.findData(chosen))

    def _is_character(self, key: str) -> bool:
        return self.rows[key][0].is_character

    def _characters_last(self, order: list[str]) -> list[str]:
        """The same order, CHARACTER rows moved after the others (as UWUr allocates)."""
        return [k for k in order if not self._is_character(k)] + [k for k in order if self._is_character(k)]

    def _show_allocation(self, alive: dict[str, float] | None = None):
        """The rows in order; alive: each model's chance to survive (sim["alive"] of the last duel)."""
        t = self.alloc_tree
        t.clear_rows()
        for i, key in enumerate(self.order):
            models = self.rows[key]
            m, n = models[0], len(models)
            inv = m.stat("InSv")
            left = ""
            if alive and all(x.name in alive for x in models):
                kept = sum(alive[x.name] for x in models)
                left = pct(kept) if n == 1 else f"{kept:.1f} of {n}"
            t.add_row((i + 1, ("★ " if m.is_character else "") + key + (f" ×{n}" if n > 1 else ""),
                       f'{m.stat("Sv")}+' + (f" / {inv}++" if inv else ""), m.stat("W"), left), key=key,
                      color=C["def"] if m.is_character else None)

    def show_result(self, r: "DuelResult"):
        """After a duel: the rows in the order UWUr allocated to them, and each model's chance to survive."""
        if self.role != "defender" or not self.rows:
            return
        where = {m.name: key for key, models in self.rows.items() for m in models}
        used: list[str] = []
        for x in r.defender.get("instances", []):
            key = where.get(x["name"])
            if key is not None and key not in used:
                used.append(key)
        if sorted(used) == sorted(self.order):          # the same unit's
            self.order = used
            self._show_allocation((r.sim or {}).get("alive"))

    def _reset_order(self):
        built = self.built()
        if built:
            self._fill_allocation(built, reset=True)
            self.win.schedule()

    def _reordered(self):
        """A row was dragged: the table's order, CHARACTER rows put back after the others; UWUr is given it."""
        self.order = self._characters_last(self.alloc_tree.keys())
        self.chosen_order = True
        self._show_allocation()
        self.win.schedule()

    def allocation(self) -> list[str]:
        """The models' names in the order the user chose (none: UWUr's own order)."""
        if self.role != "defender" or not self.chosen_order:
            return []
        return [m.name for key in self.order for m in self.rows[key]]

    def precision_target(self) -> str | None:
        """The CHARACTER model [PRECISION] attacks go to first (None: UWUr's choice)."""
        return self.prec_box.currentData() if self.role == "defender" else None

    # ---------------- weapons (attacker only) ----------------
    def set_weapons(self, choices):
        """This phase's weapons (uwur WeaponChoice), shown in firing order: a weapon new to the table goes
        last, ticked if UWUr fires it by default (one profile of several: the first). Hunter profiles are not
        offered: UWUr uses them against the units they can target."""
        self.choices = choices
        for w in choices:
            if w.name not in self.weapon_order:
                self.weapon_order.append(w.name)
                for p in w.choices():
                    self.checked.setdefault((w.name, p), p == w.default)
        self._show_weapons()

    def _phase_weapons(self):
        by_name = {w.name: w for w in self.choices}
        return [by_name[n] for n in self.weapon_order if n in by_name]

    def _rows(self) -> list[tuple]:
        """(weapon choice, profile) per row of the table: the profiles to choose from."""
        return [(w, p) for w in self._phase_weapons() for p in w.choices()]

    def _profile(self, choice, profile: str):
        """The profile a row shows: of that name, and ranged or melee as the weapon (uwur WeaponChoice) is (a
        Guardian Spear has a ranged and a melee profile, both named "Guardian Spear")."""
        built = self.built()
        for m in built.unit.models if built else []:
            for w in m.weapons:
                if w.name == choice.name:
                    found = next((p for p in w.profiles if p.name == profile and p.is_melee == choice.melee), None)
                    if found:
                        return found
        return None

    def _show_weapons(self):
        t = self.weapons_tree
        t.clear_rows()
        engaged = self.engaged() and self.win.phase == "shooting"
        for i, (w, prof) in enumerate(self._rows()):
            on = self.checked.get((w.name, prof), False)
            p = self._profile(w, prof)
            if p is None:
                continue
            rng = "Melee" if p.range is None else f'{p.range}"'
            item = t.add_row(("✓" if on else "", w.count, prof, rng, str(p.A), f"{p.skill}+" if p.skill else "N/A", p.S,
                              str(p.AP), str(p.D), ", ".join(ability_label(a) for a in p.abilities)),
                             key=i, color=None if on else C["dim"])
            tips = [t for t in (hunter_hint(w), alternatives_hint(w)) if t]
            if engaged and not w.close_quarters:
                tips.append("Engaged: only MONSTER and VEHICLE models shoot it (-1 to hit)")
            if not on:
                tips.append(off_reason(w, engaged))
            if tips:
                for column in (0, 2):
                    item.setToolTip(column, "\n".join(tips))
        if not t.keys():
            t.add_row(("", "", "No weapons for this phase", "", "", "", "", "", "", ""))

    def selected_weapons(self) -> list[str]:
        """The weapons that fire, in firing order, as uwur.api's duel takes them ("Weapon:Profile")."""
        out = []
        for w in self._phase_weapons():
            prof = next((p for p in w.choices() if self.checked.get((w.name, p))), None)
            if prof:
                out.append(w.arg(prof))
        return out

    def toggle_weapon(self, row: int):
        rows = self._rows()
        if not 0 <= row < len(rows):
            return
        w, prof = rows[row]
        on = not self.checked.get((w.name, prof), False)
        alts = [x for x in self.choices if x.name in (getattr(w, "alternatives", None) or [])]
        if not on and any(self.checked.get((x.name, p)) for x in alts for p in x.profiles):
            on = True                           # one of several alternatives ticked: it alone fights
        if on:
            for x in alts:                      # a model fights with one melee weapon: the others off
                for p in x.profiles:
                    self.checked[(x.name, p)] = False
        if on:                                  # its type for every model (24.07)
            turn_on, turn_off = type_picked(self.choices, w)
            for x in self.choices:
                if x.name in turn_off:
                    for p in x.profiles:
                        self.checked[(x.name, p)] = False
                elif x.name in turn_on and not any(self.checked.get((x.name, p)) for p in x.choices()):
                    self.checked[(x.name, x.default or x.choices()[0])] = True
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


def off_reason(choice, engaged: bool) -> str:
    """Why a weapon's row isn't fired, in a line."""
    if len(choice.choices()) > 1:
        return "Not fired: another of its profiles fires (one at a time). Click to fire this one instead."
    if choice.close_quarters and not engaged and not choice.melee:
        return ("Not fired: a [CLOSE-QUARTERS] weapon, off while the unit has other ranged weapons (each model "
                "shoots one type, 24.07). Click to fire it: its type is then fired by every model.")
    return "Not fired. Click to fire it."


def model_label(name: str) -> str:
    """A model's name as shown: "Lieutenant#0" -> "Lieutenant 1"."""
    kind, _, i = name.partition("#")
    return f"{kind} {int(i) + 1}" if i.isdigit() else name


def model_rows(models) -> dict[str, list]:
    """A unit's models (uwur ModelInstance) in rows for the allocation order: identical ones (one model type,
    the same wargear) together, each CHARACTER on its own. A row's key names it: its model type, with the
    wargear that sets it apart when the type has several rows ("Intercessor (Astartes Grenade Launcher)"),
    or a CHARACTER's number ("Lieutenant 2")."""
    groups: dict[tuple, list] = {}
    for m in models:
        gear = tuple(sorted({w.name for w in m.weapons} | {r.name for r in m.rules}))
        groups.setdefault((m.type, m.name if m.is_character else gear), []).append(m)
    rows: dict[str, list] = {}
    for (kind, which), found in groups.items():
        others = [g for k, g in groups if k == kind and g != which]
        if not others:
            key = kind
        elif found[0].is_character:
            key = model_label(which)
        else:
            own = [x for x in which if not all(x in o for o in others if isinstance(o, tuple))]
            key = f"{kind} ({', '.join(own) or 'basic'})"
        n, base = 2, key
        while key in rows:
            key, n = f"{base} {n}", n + 1
        rows[key] = found
    return rows

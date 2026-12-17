"""One side of the Engagement Optimizer: an army list with include toggles, the selected unit's details, and
its tests: selections among what UWUr offers the unit in its matchups (the units of its list supporting it,
board states, optional rules, rule choices, stratagems; and for an attacker, the distance and the
phases)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QHBoxLayout, QMenu, QTabWidget, QVBoxLayout, QWidget

from command_center.analysis.plan import (ATTACKER, PHASE_LABEL, PHASES, YOURS, TestPackage, UnitPlan,
                                          alternatives_hint, hunter_hint, preset_tests, test_count, type_picked,
                                          weapon_key, weapon_on)
from command_center.lists.store import SavedList, faction_name
from command_center.rules_text import ability_label
from command_center.ui.options import OptionsBox
from command_center.ui.split_dialog import split_button
from command_center.ui.theme import C
from command_center.ui.tools.auspex.army_panel import ArmyPanel
from command_center.ui.views.rules import show_list_rules, show_unit_rules
from command_center.ui.widgets import Combo, EyeButton, Panel, Table, Tick, button, label

if TYPE_CHECKING:
    from command_center.ui.tools.optimizer.window import OptimizerWindow

ON = "✓"


PRESETS_TIP = ("Tests made for you from what UWUr offers: nothing selected, then each board state, optional "
               "rule and stratagem alone (rule choices aside: tick those yourself). For the selected unit, the "
               "ticked units or all of them; tests a unit already has aren't added again.")


class UnitPlanPanel(Panel):
    def __init__(self, win: "OptimizerWindow", army: SavedList, role: str, swing: str = YOURS):
        """swing: the one it belongs to (YOURS: your units attack; THEIRS: his)."""
        super().__init__()
        self.win, self.army, self.role, self.swing = win, army, role, swing
        self.engine = win.ctx.engine
        self.store = win.store
        self.index: int | None = None
        self.points: dict[int, int] = {}
        self.buildable: set[int] = set()
        attacker = role == ATTACKER

        col = QVBoxLayout(self)
        col.setContentsMargins(10, 10, 10, 10)
        col.setSpacing(0)
        col.addWidget(label("ATTACKERS" if attacker else "DEFENDERS", "att" if attacker else "def"))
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
        col.addSpacing(4)

        bar = QHBoxLayout()
        bar.setSpacing(4)
        bar.addWidget(label("Tick the units to test (click ✓)", "muted"), 1)
        bar.addWidget(button("All", lambda: self._include_all(True)))
        bar.addWidget(button("None", lambda: self._include_all(False)))
        col.addLayout(bar)
        col.addSpacing(2)

        self.units_tree = Table([("on", "✓"), ("unit", "Unit"), ("pts", "Pts"), ("tests", "Tests")], [30, -200, 46, 46],
                                rows=5)
        for i in range(len(army.units)):
            try:
                self.points[i] = self.engine.build(army.side(i), army.spec.selections).points
                self.buildable.add(i)
            except ValueError:
                self.points[i] = 0
            self.units_tree.add_row(("", "", "", ""), key=i)
            self._refresh_row(i)
        self.units_tree.itemClicked.connect(self._on_units_click)
        self.units_tree.itemSelectionChanged.connect(self._on_select)
        col.addWidget(self.units_tree, 2)
        col.addSpacing(6)

        self.nb = QTabWidget()
        col.addWidget(self.nb, 5)
        self._build_unit_tab(attacker)
        self._build_tests_tab(attacker)

        first = next((i for i in range(len(army.units)) if i in self.buildable), None)
        if first is not None:
            self.units_tree.select(first)
            self._on_select()

    # ------------------------------------------------------------------ units list
    def plan(self, i: int) -> UnitPlan:
        return self.store.get(self.army, self.role, self.army.labels[i])

    def _refresh_row(self, i: int):
        p = self.plan(i)
        name = self.army.labels[i] + ("" if i in self.buildable else "  (can't be built)")
        self.units_tree.set_row(i, (ON if p.included else "", name, self.points[i], test_count(self.role, p)),
                                None if p.included else C["dim"])

    def _include_all(self, on: bool):
        for i in self.buildable:
            self.plan(i).set_included(on, self.role)
            self._refresh_row(i)
        if self.index is not None:
            self._refresh_tests()
        self.win.plans_changed()

    def _on_units_click(self, item, column: int):
        if column == 0:
            self.toggle_unit(item.data(0, Qt.UserRole))

    def toggle_unit(self, i: int):
        """Include a unit in the tests, or take it out (with its tests)."""
        if i not in self.buildable:
            return
        p = self.plan(i)
        p.set_included(not p.included, self.role)
        self._refresh_row(i)
        if i == self.index:
            self._refresh_tests()
        self.win.plans_changed()

    def selected_units(self) -> list[int]:
        return [i for i in sorted(self.buildable) if self.plan(i).included]

    def _on_select(self):
        i = self.units_tree.selected_key()
        if i is None or i not in self.buildable:
            return
        self.index = i
        self._load_unit()

    # ------------------------------------------------------------------ unit tab
    def _build_unit_tab(self, attacker: bool):
        tab = QWidget()
        self.nb.addTab(tab, "Unit")
        col = QVBoxLayout(tab)
        col.setContentsMargins(6, 6, 6, 6)
        col.setSpacing(0)
        mh = QHBoxLayout()
        mh.setSpacing(4)
        mh.addWidget(label("Models", "muted"))
        mh.addWidget(EyeButton(self._show_rules, "Abilities of every model in the unit"))
        mh.addStretch(1)
        col.addLayout(mh)
        col.addSpacing(2)
        self.models_tree = Table([("m", "Model"), ("n", "#"), ("t", "T"), ("sv", "Sv"), ("inv", "Inv"), ("w", "W")],
                                 [-150, 30, 30, 36, 40, 30], rows=3, fixed=True, selectable=False)
        col.addWidget(self.models_tree)
        col.addSpacing(4)
        if attacker:
            col.addWidget(label("Weapons (click to include / exclude; profiles of one weapon are exclusive)", "muted",
                                wrap=True))
            self.weapons_tree = Table([("on", "✓"), ("ph", "Phase"), ("n", "#"), ("w", "Weapon"), ("r", "Range"),
                                       ("a", "A"), ("sk", "Sk"), ("s", "S"), ("ap", "AP"), ("d", "D"), ("kw", "Abilities")],
                                      [24, 52, 26, -120, 40, 38, 32, 28, 30, 44, -90], rows=4)
            self.weapons_tree.itemClicked.connect(lambda item, _col: self.toggle_weapon(item.data(0, Qt.UserRole)))
            col.addWidget(self.weapons_tree, 1)
        else:
            col.addStretch(1)

    def side(self):
        return self.army.side(self.index)

    def built(self):
        return self.engine.build(self.side(), self.army.spec.selections)

    def _load_unit(self):
        built = self.built()
        rows: dict[tuple[str, str], list] = {}
        for m in built.unit.models:
            key = (m.component, m.type)
            if key in rows:
                rows[key][1] += 1
            else:
                rows[key] = [m, 1]
        self.models_tree.clear_rows()
        self.models_tree.set_rows(min(5, max(3, len(rows))))
        for (_, kind), (m, n) in rows.items():
            inv = m.stat("InSv")
            self.models_tree.add_row((("★ " if m.is_character else "") + kind, n, m.stat("T"), f'{m.stat("Sv")}+',
                                      f"{inv}++" if inv else "–", m.stat("W")),
                                     color=C["def"] if m.is_character else None)
        if self.role == ATTACKER:
            self._refresh_weapons()
        self.options.set_support(self.win.unit_support(self.role, self.index, self.swing))
        self._show_options()
        self._refresh_tests()

    def _show_options(self):
        """What UWUr offers the unit, with what the units ticked to support it lend."""
        o = self.options
        o.show_options(self.win.unit_options(self.role, self.index, support=tuple(o.support()), swing=self.swing),
                       self.win.unit_rules(self.role, self.index, self.swing))

    def _show_rules(self):
        if self.index is not None:
            show_unit_rules(self.win, self.engine, self.side(), self.army.labels[self.index])

    # ------------------------------------------------------------------ weapons (attacker)
    def weapon_rows(self) -> list[tuple[str, object, str]]:
        """(phase, uwur WeaponChoice, profile) per row: shooting first. The profiles to choose from only (not
        the Hunter ones: UWUr uses them against the units they can target)."""
        return [(ph, w, p) for ph in PHASES for w in self.win.weapons(self.army, self.index, ph) for p in w.choices()]

    def _profile(self, built, choice, profile: str):
        """The profile a row shows: of that name, and ranged or melee as the weapon (uwur WeaponChoice) is (a
        Guardian Spear has a ranged and a melee profile, both named "Guardian Spear")."""
        for m in built.unit.models:
            for w in m.weapons:
                if w.name == choice.name:
                    found = next((p for p in w.profiles if p.name == profile and p.is_melee == choice.melee), None)
                    if found:
                        return found
        return None

    def _refresh_weapons(self):
        t = self.weapons_tree
        t.clear_rows()
        plan, built = self.plan(self.index), self.built()
        for i, (ph, w, prof) in enumerate(self.weapon_rows()):
            on = weapon_on(plan, ph, w, prof)
            p = self._profile(built, w, prof)
            if p is None:
                continue
            item = t.add_row((ON if on else "", "Shoot" if ph == "shooting" else "Fight", w.count, prof,
                              "Melee" if p.range is None else f'{p.range}"', str(p.A),
                              f"{p.skill}+" if p.skill else "N/A", p.S, str(p.AP), str(p.D),
                              ", ".join(ability_label(a) for a in p.abilities)), key=i, color=None if on else C["dim"])
            tip = "\n".join(t for t in (hunter_hint(w), alternatives_hint(w)) if t)
            if tip:
                item.setToolTip(3, tip)

    def toggle_weapon(self, row: int):
        """Include or exclude the weapon on a row of the table (its other profiles go off)."""
        if row is None or self.index is None:
            return
        ph, w, prof = self.weapon_rows()[row]
        plan = self.plan(self.index)
        on = not weapon_on(plan, ph, w, prof)
        choices = self.win.weapons(self.army, self.index, ph)
        alts = [x for x in choices if x.name in (getattr(w, "alternatives", None) or [])]
        if not on and any(weapon_on(plan, ph, x, p) for x in alts for p in x.choices()):
            on = True                           # one of several alternatives ticked: it alone fights
        if on:
            for x in alts:                      # a model fights with one melee weapon: the others off
                for p in x.profiles:
                    plan.weapons[weapon_key(ph, x.name, p)] = False
        if on:                                  # its type for every model (24.07)
            choices = self.win.weapons(self.army, self.index, ph)
            turn_on, turn_off = type_picked(choices, w)
            for x in choices:
                if x.name in turn_off:
                    for p in x.profiles:
                        plan.weapons[weapon_key(ph, x.name, p)] = False
                elif x.name in turn_on and not any(weapon_on(plan, ph, x, p) for p in x.choices()):
                    plan.weapons[weapon_key(ph, x.name, x.default or x.choices()[0])] = True
        for p in w.profiles:                    # its Hunter profiles too (saved as firing by earlier versions)
            plan.weapons[weapon_key(ph, w.name, p)] = False
        plan.weapons[weapon_key(ph, w.name, prof)] = on
        self._refresh_weapons()
        self.win.plans_changed()

    # ------------------------------------------------------------------ tests tab
    def _build_tests_tab(self, attacker: bool):
        tab = QWidget()
        self.nb.addTab(tab, "Tests")
        col = QVBoxLayout(tab)
        col.setContentsMargins(6, 6, 6, 6)
        col.setSpacing(0)
        col.addWidget(label("Tick what the test is, then Add test: it is all used together. These are what UWUr "
                            "offers this unit against the other list's. Unticking the unit deletes its tests.",
                            "muted", wrap=True))
        col.addSpacing(4)
        self.options = OptionsBox(self.role)
        self.options.changed.connect(self._option_changed)
        col.addWidget(self.options, 3)
        col.addSpacing(4)

        self.phase_ticks: dict[str, Tick] = {}
        self._range_box: Combo | None = None
        if attacker:                            # a row of its own: the buttons keep their room
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(label("Distance"))
            rng = self._range_box = Combo()
            rng.addItems([r for r in ArmyPanel.RANGES if r != ArmyPanel.ENGAGEMENT])     # the Auspex's alone
            rng.setEditable(True)
            rng.setInsertPolicy(Combo.NoInsert)
            rng.setMinimumContentsLength(4)
            rng.setToolTip("Inches to the target. ∞: in range, but within no half range or \"within X\" band.")
            rng.editTextChanged.connect(lambda _text: self._refresh_draft())
            row.addWidget(rng)
            row.addSpacing(8)
            row.addWidget(label("Runs in"))
            for ph in PHASES:
                tick = self.phase_ticks[ph] = Tick(PHASE_LABEL[ph])
                tick.setChecked(True)
                row.addWidget(tick)
            row.addStretch(1)
            col.addLayout(row)
            col.addSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(button("Presets", self._presets_menu, tip=PRESETS_TIP))
        bar.addStretch(1)
        bar.addWidget(button("Clear", self._clear_draft))
        bar.addWidget(button("Add test", self.add_test, "accent"))
        col.addLayout(bar)
        col.addSpacing(2)
        self.draft_label = label("", "muted", wrap=True)
        col.addWidget(self.draft_label)
        col.addSpacing(6)

        col.addWidget(label("Tests for this unit (click one to tick it again above, ✕ to delete it)", "muted"))
        col.addSpacing(2)
        cols = ([("ph", "Phase")] if attacker else []) + [("test", "Test"), ("x", "")]
        widths = ([70] if attacker else []) + [-240, 28]
        self.tests_tree = Table(cols, widths, rows=3, selectable=False)
        self.tests_tree.itemClicked.connect(self._on_tests_click)
        col.addWidget(self.tests_tree, 2)
        self._refresh_draft()

    def distance(self) -> float | None:
        if self._range_box is None:
            return None
        try:
            return ArmyPanel.parse_range(self._range_box.currentText())
        except ValueError:
            return None

    def _option_changed(self, key: str):
        if key.startswith("support:") and self.index is not None:
            self._show_options()
        self._refresh_draft()

    def draft(self) -> TestPackage:
        """The test as ticked."""
        o = self.options
        phases = [ph for ph, tick in self.phase_ticks.items() if tick.isChecked()]
        return TestPackage(o.flags(), o.activated(), o.stratagems(), o.selections(), self.distance(), phases,
                           o.support())

    def _clear_draft(self):
        self.options.set_selected()
        if self.index is not None:
            self._show_options()
        if self._range_box is not None:
            self._range_box.setCurrentIndex(0)
        self._refresh_draft()

    def _refresh_draft(self, message: str = ""):
        self.draft_label.setText(message or f"Next test: {self.draft().label()}")

    def add_test(self):
        """What is ticked becomes a test of the selected unit (which is then included)."""
        if self.index is None:
            return
        pkg = self.draft()
        if self.role == ATTACKER and not pkg.phases:
            self._refresh_draft("Tick Shooting and/or Fight first.")
            return
        p = self.plan(self.index)
        if not p.included:
            p.set_included(True, self.role)
        if not p.add_test(pkg):
            self._refresh_draft("This unit already has that test.")
            return
        self._tests_changed()

    # ---------------- presets
    def _presets_menu(self):
        menu = QMenu(self)
        if self.index is not None:
            menu.addAction(f"Presets for {self.army.labels[self.index]}", lambda: self.add_presets([self.index]))
        ticked = [i for i in self.buildable if self.plan(i).included]
        menu.addAction(f"Presets for every ticked unit ({len(ticked)})", lambda: self.add_presets(ticked))
        menu.addAction(f"Presets for every unit ({len(self.buildable)})", lambda: self.add_presets(list(self.buildable)))
        menu.exec(QCursor.pos())

    def add_presets(self, units: list[int]) -> int:
        """Give units the preset tests (analysis.plan.preset_tests: nothing selected, then each board state,
        optional rule and stratagem UWUr offers them alone), those they don't have yet; they are ticked.
        How many tests were added."""
        added = 0
        for i in units:
            if i not in self.buildable:
                continue
            p = self.plan(i)
            if not p.included:
                p.set_included(True, self.role)
            opts = self.win.unit_options(self.role, i, swing=self.swing)
            added += sum(p.add_test(pkg) for pkg in preset_tests(opts, self.role))
            self._refresh_row(i)
        if self.index is not None:
            self._refresh_tests()
        self.win.plans_changed()
        self._refresh_draft(f"Presets: {added} test{'s' if added != 1 else ''} added to "
                            f"{len(units)} unit{'s' if len(units) != 1 else ''}.")
        return added

    def _phases_text(self, t: TestPackage) -> str:
        return "Both" if set(t.phases) == set(PHASES) else PHASE_LABEL[t.phases[0]]

    def _refresh_tests(self):
        t = self.tests_tree
        t.clear_rows()
        if self.index is None:
            return
        for i, pkg in enumerate(self.plan(self.index).tests):
            t.add_row(((self._phases_text(pkg),) if self.role == ATTACKER else ()) + (pkg.label(), "✕"), key=i)

    def _on_tests_click(self, item, column: int):
        row = item.data(0, Qt.UserRole)
        if column == self.tests_tree.columnCount() - 1:
            self.delete_test(row)
        else:
            self.load_test(row)

    def load_test(self, row: int):
        """Tick a saved test's selections again, to make another from it."""
        pkg = self.plan(self.index).tests[row]
        self.options.set_selected(pkg.flags, pkg.rules, pkg.stratagems, pkg.choices, pkg.support)
        self._show_options()                    # with what its supporting units lend
        if self._range_box is not None:
            self._range_box.setEditText(ArmyPanel.RANGE_ANY if pkg.distance is None else f'{pkg.distance:g}"')
        for ph, tick in self.phase_ticks.items():
            tick.setChecked(ph in pkg.phases)
        self._refresh_draft()

    def delete_test(self, row: int):
        if self.index is not None:
            del self.plan(self.index).tests[row]
            self._tests_changed()

    def _tests_changed(self):
        self._refresh_tests()
        self._refresh_row(self.index)
        self._refresh_draft()
        self.win.plans_changed()

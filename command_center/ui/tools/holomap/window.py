"""The Field Holomap: mission and deployment support. For the two armies' Force Dispositions it shows the
three battlefield layouts of the pairing (right two thirds), the primary mission each player plays
and a compact view of both armies (left third). Ticking a unit puts its base (or the ellipse of the
whole unit) on each map, at a random spot of its side's deployment zone, to be dragged around.

Each layout can be taken off the view (next to the legend). The layouts viewed and the info panel
(legend, options) are placed in the right two thirds so that the boards are as large as they can be
(command_center.deploy.arrange): the panel in a cell next to the boards, in a column on their right, or in a
strip under them.

The game is kept, per pair of lists (command_center.deploy.games): the layouts viewed, the units put on
the maps and, on each layout, where every unit stands and how (turned, in reserve, its formation, its
models), with the Score Oracle's sheet. It is saved a moment after each change and when the window
closes, and is there again the next time the two lists are opened, in this run of the app or another.
What is only a way of looking at the board (measurements, the selected unit's options) is not kept.

Ctrl+Z undoes what was done to the boards (units placed, moved, turned, their models, the layouts viewed),
Ctrl+Y (or Ctrl+Shift+Z) does it again: a burst of changes (a unit put on the three maps) is one step. A
board's Focus shows it alone, as large as the window allows; again, the layouts viewed before."""
from __future__ import annotations

from typing import TYPE_CHECKING

import copy

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from command_center.analysis.army_plans import pair_key
from command_center.deploy.arrange import Rect, arrange
from command_center.lists.split import split_list, to_json
from command_center.ui.registry import Selection, register_tool
from command_center.ui.tools.holomap.map_view import DRAWN, OVERLAYS, Legend, UnitMap
from command_center.ui.tools.holomap.score_oracle import ScoreOracle
from command_center.ui.tools.holomap.side_panel import ROLES, SidePanel
from command_center.ui.toolwindow import ToolWindow
from command_center.ui.widgets import Panel, Tick, button, label

if TYPE_CHECKING:
    from command_center.ui.app import App

GAP = 6                         # between the boards, the info panel and its two parts
SAVE_DELAY = 400                # ms after the last change before the game is saved
UNDO_STEPS = 100                # the changes Ctrl+Z can go back through
CONTROLS_HINT = ("Wheel: zoom  ·  drag the ground: move around  ·  Shift+drag: measure  ·  right-click a unit: its "
                 "menu  ·  Ctrl+Z / Ctrl+Y: undo, redo")
# "Board controls": how to use the boards, by what the user wants to do (title, [(what, how)])
CONTROLS = [
    ("Units", [("Put a unit on the boards", "Click ✓ by its name in the roster (left): it lands in its side's zone"),
               ("Move it", "Drag it: it stops at the board's edges"),
               ("Select it", "Click it; right-click the ground to release it"),
               ("Turn it, change its formation, take models off, send it to the reserves",
                "Right-click it: its menu")]),
    ("Looking around", [("Zoom", "The mouse wheel, around the pointer"),
                        ("Move around a zoomed board", "Drag the ground, or drag with the middle button"),
                        ("See the whole board again", "Double-click the ground"),
                        ("One layout alone, as large as the window allows", "Focus, by its title (again: all of them)"),
                        ("Some layouts only", "Tick them under View, by the legend")]),
    ("Measuring", [("A distance", "Shift + drag, anywhere: the measure stays until the next click, or Esc"),
                   ("Between two units", "Shift + drag from one to the other: it also says the distance edge to edge, "
                                         "as the rules measure"),
                   ("To the objectives", "Select a unit, tick Distances to the objectives"),
                   ("How far it moves, advances, charges", "Select a unit, tick Movement, Advance, Charge")]),
    ("Charges and fights", [("The chance to charge each enemy unit",
                             "Select a unit, tick Charge: over each enemy unit, its chance from where it stands (after its "
                             "move with Movement ticked), its own charge rules and re-rolls included"),
                            ("A duel between two units, as they stand",
                             "Select one, then right-click an enemy unit: Armies Auspex, either attacking, shooting or "
                             "charging (the distance, cover and charge filled in)")]),
    ("The Engagement Optimizer's plan", [("Who aims at whom", "Tick Targets (2nd: the 2nd targets; all: every attacker's)"),
                                         ("What the plan expects", "Written on each arrow: \"1st · 50% · kills 25%\""),
                                         ("What it sees", "Tick Line of Sight: enemy units in it glow; with Targets, the "
                                                          "part reaching them is green")]),
    ("The game", [("Undo, redo", "Ctrl+Z, Ctrl+Y (or Ctrl+Shift+Z): what was done to the boards"),
                  ("The score sheet", "Score Oracle, top left"),
                  ("Ask the Servitor about this game", "Ask the Servitor, top left, or Ctrl+Shift+S"),
                  ("Kept", "The game is saved as you go, per pair of lists, and there again next time")]),
]


class BoardArea(QWidget):
    """Where the boards and the info panel go: it has no layout of its own, the window places them."""

    def __init__(self, win: "HolomapWindow"):
        super().__init__()
        self.win = win

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.win.arrange()


def odds(target) -> str:
    """What the army plan expects of an attack, for its arrow: "40% · kills 25%" (its share of the target's
    wounds, its chance to destroy it; a plan saved without that chance: the share alone)."""
    out = f"{target.frac_wounds:.0%}"
    return out + (f"  ·  kills {target.p_destroyed:.0%}" if target.p_destroyed else "")


class HolomapWindow(ToolWindow):
    title_text = "Field Holomap"

    def __init__(self, app: "App", selection: Selection):
        super().__init__(app, selection)
        self._built = False
        body = QHBoxLayout(self)
        body.setContentsMargins(8, 8, 8, 8)
        body.setSpacing(8)
        plans = self.ctx.army_plans                             # the Engagement Optimizer's army plan, kept live
        self.plan = plans.get(selection.attacker.path, selection.defender.path)
        # the lists as the plan's run had them: its units split (Split Units), else none
        self.splits = {role: self.plan.splits_of(role) if self.plan else {} for role in ROLES}
        self.armies = {role: split_list(self.ctx.engine, army, self.splits[role])
                       for role, army in (("attacker", selection.attacker), ("defender", selection.defender))}
        self.side = SidePanel(self)
        self.board_area = BoardArea(self)                       # the boards and the info panel: placed by arrange
        for part, share in ((self.side, 1), (self.board_area, 2)):
            part.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)      # a third, two thirds
            body.addWidget(part, share)
        self.maps = [UnitMap() for _ in range(3)]
        for m in self.maps:
            m.setParent(self.board_area)
            m.on_select = self._on_select
            m.on_focus = self.focus
            m.charge_odds = self.charge_odds
            m.on_auspex = self.open_auspex
        self.selected: tuple[UnitMap, str] | None = None        # the unit token later functions act on
        self._charge_cache: dict[tuple, float | None] = {}      # (unit key, roll needed) -> chance (UWUr)
        self.placed: dict[str, object] = {}                     # token key -> roster row on the maps
        self._unsubscribe = plans.subscribe(self._on_plan_saved)
        self.oracle: ScoreOracle | None = None                  # the floating score window, when open
        self._arrange_timer = QTimer(self)
        self._arrange_timer.setSingleShot(True)
        self._arrange_timer.timeout.connect(self.arrange)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.save_game)
        self._loading = True                                    # nothing is saved while the game is being put back
        self.game: dict = self.ctx.games.load(selection.attacker.path, selection.defender.path)
        self.info_cell = self._build_info()
        self._built = True
        self.refresh()
        self._update_plan_links()
        self._load_game()
        self._loading = False
        self._before_focus: list[bool] | None = None          # the layouts viewed before a Focus
        self._undo: list[dict] = []                             # the boards as they were, the latest last
        self._redo: list[dict] = []
        self._kept = self.board_state()                         # the boards as last saved: what Ctrl+Z goes back to
        self._burst = False                                     # changes since then, not saved yet
        for m in self.maps:
            m.on_change = self.changed
        for keys, command in ((QKeySequence.Undo, self.undo), (QKeySequence.Redo, self.redo),
                              (QKeySequence("Ctrl+Shift+Z"), self.redo)):
            QShortcut(keys, self, command)
        self._focus_buttons()

    def _build_info(self) -> QWidget:
        """The info panel, in two parts (arrange stacks them or sets them side by side): the board
        (pairing, measurements, legend, the layouts viewed), and the selected unit's options."""
        cell = QWidget(self.board_area)
        self.info_grid = QGridLayout(cell)
        self.info_grid.setContentsMargins(0, 0, 0, 0)
        self.info_grid.setSpacing(GAP)

        top = self.info_top = Panel()
        col = QVBoxLayout(top)
        col.setContentsMargins(10, 10, 10, 10)
        col.setSpacing(0)
        self.pairing = label("", "h2", wrap=True)
        self.pairing.setFixedWidth(330)
        col.addWidget(self.pairing)
        col.addSpacing(2)
        self.info = label("", "muted", wrap=True)
        self.info.setFixedWidth(330)
        col.addWidget(self.info)
        col.addSpacing(6)
        self.measure = Tick("Show table-setup measurements")
        self.measure.toggled.connect(lambda _on: self._toggle_measurements())
        col.addWidget(self.measure)
        col.addSpacing(4)
        self.controls_hint = label(CONTROLS_HINT, "muted", wrap=True)      # how to use the boards: a line, and all of it
        self.controls_hint.setFixedWidth(330)                   # as wide as the lines above: the boards keep their room
        col.addWidget(self.controls_hint)
        col.addSpacing(4)
        col.addWidget(button("Board controls", self.show_controls, tip="Everything the boards can do, and how"),
                      0, Qt.AlignLeft)
        col.addSpacing(6)
        keys = QHBoxLayout()                                    # the legend | the layouts viewed
        keys.setSpacing(18)
        keys.addWidget(Legend())
        view = QVBoxLayout()
        view.setSpacing(2)
        view.addWidget(label("View", "muted"))
        self.shown: list[Tick] = []                             # the layouts being viewed
        for letter in "ABC":
            tick = Tick(f"Layout {letter}")
            tick.setChecked(True)
            tick.toggled.connect(lambda _on: self._toggle_layouts())
            view.addWidget(tick)
            self.shown.append(tick)
        view.addStretch(1)
        keys.addLayout(view)
        keys.addStretch(1)
        col.addLayout(keys)
        col.addStretch(1)

        bottom = self.info_bottom = Panel()
        col = QVBoxLayout(bottom)
        col.setContentsMargins(10, 10, 10, 10)
        col.setSpacing(4)
        col.addWidget(label("Selected unit", "muted"))
        self.overlay_ticks: dict[str, Tick] = {}

        def option_row(lead: str, options: list[tuple[str, str]]):
            row = QHBoxLayout()
            row.setSpacing(12)
            if lead:
                row.addWidget(label(lead))
            for name, text in options:
                tick = self.overlay_ticks[name] = Tick(text)
                tick.toggled.connect(lambda _on: self._toggle_overlays())
                row.addWidget(tick)
            row.addStretch(1)
            col.addLayout(row)

        option_row("Show", [("move", "Movement"), ("advance", "Advance"), ("charge", "Charge")])
        option_row("", [("objectives", "Distances to the objectives")])
        option_row("Show", [("plan", "Targets"), ("plan2", "2nd"), ("planall", "all")])
        option_row("Show", [("sight", "Line of Sight"), ("hidden", "Hidden"), ("ground", "Go to Ground")])
        self.plan_note = label("No Engagement Optimizer army plan for these two lists yet: Targets need one.", "muted",
                               wrap=True)
        col.addWidget(self.plan_note)
        col.addStretch(1)
        self._sub_options()
        return cell

    def show_controls(self):
        """What the boards can do, and how: a window of its own."""
        from html import escape

        from command_center.ui.richtext import RichTextWindow
        w = RichTextWindow(self, "Field Holomap — board controls", width=700)
        w.h1("Board controls")
        for title, rows in CONTROLS:
            w.h2(title)
            w.raw("<table>" + "".join(f"<tr><td><b>{escape(what)}</b></td><td>{escape(how)}</td></tr>"
                                      for what, how in rows) + "</table>")
        w.done()
        return w

    # ---------------------------------------------------------------- the game, kept per pair of lists
    def _load_game(self):
        """Put the saved game back: the layouts viewed, the units on the maps, and each as it was on each layout."""
        game = self.game
        shown = game.get("shown")
        if isinstance(shown, list) and len(shown) == len(self.shown) and any(v is True for v in shown):
            for tick, on in zip(self.shown, shown):
                tick.setChecked(on is True)
        if game.get("splits", {}) != self._splits_json():
            return              # saved with other units split: their rows are other units now
        for key in game.get("units") if isinstance(game.get("units"), list) else []:
            role, _, row = str(key).partition(":")
            if role in self.side.rows and row in self.side.rows[role] and key not in self.placed:
                self.side.toggle(role, row)
        boards = game.get("boards") if isinstance(game.get("boards"), dict) else {}
        for m in self.maps:
            if m.layout_data:
                m.apply_state(boards.get(m.layout_data.get("id")))

    def _splits_json(self) -> dict:
        """The units split (as the army plan's run): kept with the game, whose units are the split lists' rows."""
        return {role: to_json(c) for role, c in self.splits.items() if c}

    def changed(self):
        """Something of the game changed: it is saved shortly, once for a burst of changes, which is one step
        for Ctrl+Z."""
        if not self._loading:
            self._burst = True
            self._save_timer.start(SAVE_DELAY)

    def save_score(self, score: dict):
        """The Score Oracle's sheet, as it is now."""
        self.game["score"] = score
        self.changed()

    def save_game(self):
        """Write the game as it stands: the layouts' units replace those saved for the same layouts, the
        others' (of another pairing of Force Dispositions) are kept."""
        self._save_timer.stop()
        boards = dict(self.game.get("boards")) if isinstance(self.game.get("boards"), dict) else {}
        for m in self.maps:
            if m.layout_data:
                boards[m.layout_data.get("id")] = m.units_state()
        self.game.update(shown=[tick.isChecked() for tick in self.shown], units=list(self.placed), boards=boards,
                         splits=self._splits_json())
        self.ctx.games.save(self.selection.attacker.path, self.selection.defender.path, self.game)
        if self._burst:                                         # one step back for Ctrl+Z
            self._burst = False
            now = self.board_state()
            if now != self._kept:
                self._undo = (self._undo + [self._kept])[-UNDO_STEPS:]
                self._redo.clear()
                self._kept = now

    # ---------------------------------------------------------------- undo, redo
    def board_state(self) -> dict:
        """What Ctrl+Z puts back: the layouts viewed, the units on the maps and each map's units."""
        return copy.deepcopy({"shown": [tick.isChecked() for tick in self.shown], "units": sorted(self.placed),
                              "boards": [m.units_state() if m.layout_data else None for m in self.maps]})

    def undo(self):
        self._step(self._undo, self._redo)

    def redo(self):
        self._step(self._redo, self._undo)

    def _step(self, source: list[dict], other: list[dict]):
        if self._save_timer.isActive():                         # the last changes: a step of their own first
            self.save_game()
        if not source:
            return
        other.append(self._kept)
        self._kept = source.pop()
        self._put_back(self._kept)
        self.save_game()

    def _put_back(self, state: dict):
        """Make the boards as a board_state was."""
        self._loading = True                                    # no step is made of what this does
        try:
            for tick, on in zip(self.shown, state["shown"]):
                tick.setChecked(on)
            wanted = set(state["units"])
            for key in sorted(set(self.placed) ^ wanted):       # put on, or taken off
                role, _, row = key.partition(":")
                if role in self.side.rows and row in self.side.rows[role]:
                    self.side.toggle(role, row)
            for m, units in zip(self.maps, state["boards"]):
                if m.layout_data and units is not None:
                    m.apply_state(units)
        finally:
            self._loading = False
        self._burst = False

    # ---------------------------------------------------------------- the Armies Auspex, from the board
    def open_auspex(self, a_key: str, d_key: str, phase: str, distance: float, cover: bool):
        """The Auspex on two units as they stand: the lists as this window has them (split as the plan's run)."""
        from command_center.ui.tools.auspex.window import open_duel
        (ar, _, arow), (dr, _, drow) = a_key.partition(":"), d_key.partition(":")
        flags = (["target.in_cover"] if cover else []) + (["attacker.charged"] if phase == "fight" else [])
        return open_duel(self.app, self.armies[ar], int(arow[1:]), self.armies[dr], int(drow[1:]), phase, flags,
                         distance if phase == "shooting" else None)

    # ---------------------------------------------------------------- charges
    def charge_odds(self, key: str, needed: float) -> float | None:
        """The chance a unit's charge roll reaches `needed` inches (UWUr: 2D6 with its own modifiers and
        re-rolls); None when UWUr can't say."""
        role, _, row = key.partition(":")
        index = int(row[1:]) if row[1:].isdigit() else None
        army = self.armies.get(role)
        if army is None or index is None or index >= len(army.units):
            return None
        cache = self._charge_cache
        k = (key, round(needed * 4) / 4)                        # to a quarter inch: dragging asks often
        if k not in cache:
            try:
                cache[k] = self.ctx.engine.charge(army.side(index), needed) if needed > 0 else 1.0
            except ValueError:
                cache[k] = None
        return cache[k]

    # ---------------------------------------------------------------- one layout in focus
    def focus(self, m):
        """Show this layout alone; pressed again (it is alone), the layouts viewed before."""
        shown = [tick.isChecked() for tick in self.shown]
        alone = shown == [x is m for x in self.maps]
        wanted = (self._before_focus or [True] * len(self.maps)) if alone else [x is m for x in self.maps]
        self._before_focus = None if alone else shown
        for tick, on in zip(self.shown, wanted):
            tick.blockSignals(True)
            tick.setChecked(on)
            tick.blockSignals(False)
        self._toggle_layouts()

    def _focus_buttons(self):
        shown = [tick.isChecked() for tick in self.shown]
        for m in self.maps:
            alone = shown == [x is m for x in self.maps]
            m.focus_btn.setText("All layouts" if alone else "Focus")

    # ---------------------------------------------------------------- the boards viewed, and their place
    def _toggle_layouts(self):
        for m, tick in zip(self.maps, self.shown):
            if not tick.isChecked() and m.selected:             # no selection left on a board out of view
                m._select(None)
        if hasattr(self, "_before_focus"):                      # not while the window is being made
            self._focus_buttons()
        self.arrange()
        self.changed()

    def _arrange_later(self):
        """Arrange again once the info panel has its new size (its texts changed)."""
        self._arrange_timer.start(0)

    def arrange(self):
        """Place the boards viewed and the info panel in the space they share, the boards as large as
        that allows."""
        if not self._built:
            return
        area, top, bottom = self.board_area, self.info_top, self.info_bottom
        if area.width() < 10 or area.height() < 10:             # not laid out yet
            return
        m0 = self.maps[0]
        (tw, th), (bw, bh) = ((s.width(), s.height()) for s in (top.sizeHint(), bottom.sizeHint()))
        # what a map takes around its board: frame and margins, title, line under it
        chrome = (16, m0.title.sizeHint().height() + m0.sub.sizeHint().height() + 20)
        shown = [m for m, tick in zip(self.maps, self.shown) if tick.isChecked()]
        a = arrange(len(shown), area.width(), area.height(),
                    tall=(max(tw, bw) + GAP, th + bh + 2 * GAP), wide=(tw + bw + 2 * GAP, max(th, bh) + GAP),
                    chrome=chrome, drawn=DRAWN)               # a map draws its reserves under its board

        def put(w: QWidget, rect: Rect):
            x, y, width, height = rect
            w.setGeometry(x + 3, y + 3, max(1, width - 6), max(1, height - 6))
            w.show()
        for m in self.maps:
            if m not in shown:
                m.hide()
        for m, rect in zip(shown, a.boards):
            put(m, rect)
        grid = self.info_grid                                   # its two parts: side by side, or stacked
        grid.removeWidget(top)
        grid.removeWidget(bottom)
        grid.addWidget(top, 0, 0)
        grid.addWidget(bottom, *((0, 1) if a.wide else (1, 0)))
        grid.setRowStretch(0, 1)
        grid.setRowStretch(1, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1 if a.wide else 0)
        put(self.info_cell, a.info)

    def _sub_options(self):
        """Hidden refines line of sight, Go to Ground refines Hidden, 2nd and all refine Targets: each
        only available while the option it refines is on."""
        on = {name: tick.isChecked() for name, tick in self.overlay_ticks.items()}
        for name, usable in (("hidden", on["sight"]), ("ground", on["sight"] and on["hidden"]),
                             ("plan2", on["plan"]), ("planall", on["plan"])):
            self.overlay_ticks[name].setEnabled(usable)

    def _on_select(self, source: UnitMap, key: str | None):
        """One selection for the whole window: selecting on one map clears the others."""
        self.selected = (source, key) if key else None
        for m in self.maps:
            if m is not source:
                m.set_selected(None)
        self.side.show_selected(key.split(":", 1) if key else None)

    def toggle_unit(self, role: str, row, on: bool):
        """Put a roster row on every map (each at its own random spot in the side's zone), or take it off."""
        key = f"{role}:{row.key}"
        for m in self.maps:
            if on:
                m.add_token(key, role, row.name, row.footprint, row.move, row.ranges, row.bases, row.characters)
            else:
                m.remove_token(key)
        if on:
            self.placed[key] = row
        else:
            self.placed.pop(key, None)
        self._update_plan_links()

    # ---------------------------------------------------------------- the Engagement Optimizer's army plan
    def _on_plan_saved(self, plan):
        if plan.key == pair_key(self.selection.attacker.path, self.selection.defender.path):
            self.plan = plan
            self._update_plan_links()

    def _update_plan_links(self):
        """Attacker -> target pairs of the army plan, between units placed on the maps."""
        links = []
        if self.plan:
            defenders = {k: set(row.units)
                         for k, row in self.placed.items() if k.startswith("defender:")}
            for key, row in self.placed.items():
                if not key.startswith("attacker:"):
                    continue
                entry = self.plan.entry_for(row.units[0])
                for rank, target in (("primary", entry and entry.primary), ("secondary", entry and entry.secondary)):
                    if target:
                        hit = next((k for k, labels in defenders.items() if target.units[0] in labels), None)
                        if hit:
                            links.append((key, hit, rank, odds(target)))
        for m in self.maps:
            m.set_plan_links(links)
        self.plan_note.setVisible(not self.plan)                # the note only takes room when needed
        self._arrange_later()

    # ---------------------------------------------------------------- Score Oracle
    def open_score_oracle(self) -> ScoreOracle:
        """The floating score window: one per Field Holomap, brought to the front if already open."""
        if self.oracle is None:
            self.oracle = ScoreOracle(self)
            self.oracle.destroyed.connect(self._oracle_closed)
        self.oracle.show()
        self.oracle.raise_()
        self.oracle.activateWindow()
        return self.oracle

    def _oracle_closed(self):
        self.oracle = None

    def closeEvent(self, event):
        self._unsubscribe()
        self._arrange_timer.stop()
        if self._save_timer.isActive():                         # a change not saved yet
            self.save_game()
        super().closeEvent(event)                               # the Score Oracle is this window's: it closes with it

    def _toggle_overlays(self):
        self._sub_options()
        flags = {name: tick.isChecked() and tick.isEnabled() for name, tick in self.overlay_ticks.items()}
        for m in self.maps:
            m.set_overlays(**flags)

    def _toggle_measurements(self):
        for m in self.maps:
            m.show_measurements = self.measure.isChecked()
            m.draw()

    def refresh(self):
        book = self.ctx.missions
        fd = {role: self.side.disposition(role) for role in ROLES}
        both = all(fd.values())
        for role, other in (("attacker", "defender"), ("defender", "attacker")):
            self.side.show_mission(role, book.primary_mission(fd[role], fd[other]) if both else None)
        if self.oracle is not None:
            self.oracle.refresh()

        if not book.available:
            msg = "No mission data yet: run  python -m command_center fetch"
            layouts = []
        elif not both:
            msg = "Both lists need a Force Disposition (in their Configuration) to show the layouts."
            layouts = []
        else:
            layouts = book.layouts_for(fd["attacker"], fd["defender"])
            msg = "" if layouts else f"No layouts found for {fd['attacker']} vs {fd['defender']}."
        for i, m in enumerate(self.maps):
            m.set_layout(layouts[i] if i < len(layouts) else None, msg if i == 0 else "", self.measure.isChecked())

        if both:
            pairing = (f"{fd['attacker']} (mirror)" if fd["attacker"] == fd["defender"]
                       else f"{fd['attacker']} vs {fd['defender']}")
            self.pairing.setText(pairing)
            self.info.setText(f"{len(layouts)} layouts for this pairing  ·  Event Companion, via rapidingress.com")
        else:
            self.pairing.setText("")
            self.info.setText("")
        self._arrange_later()


@register_tool("holomap", "Field Holomap", "Missions and deployment: the primary missions and the three battlefield "
               "layouts for the two armies' Force Dispositions.", order=30)
def open_holomap(app: "App", selection: Selection) -> HolomapWindow:
    return HolomapWindow(app, selection)

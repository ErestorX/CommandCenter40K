"""The Faction Review's Meta analysis, the right third of its window: the tournament lists pasted for the
faction (view), and what they say (command_center.meta). Detachments and Force Dispositions are bar charts
(pick rate, win rate over it, most successful first), with the five most played detachment combinations
of 3 DP under the detachments'; units are a table ranked by success; then the lists, and the two most
successful archetypes.

The lists come from the user: "Open Listhammer" opens the faction's results in their browser; they open
a player's list there, copy it, and paste it with the player's record in "Add list". The app fetches
nothing from the site."""
from __future__ import annotations

import re
from html import escape
from typing import TYPE_CHECKING
from urllib.parse import quote

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QLineEdit, QMessageBox, QPlainTextEdit, QScrollArea,
                               QTabWidget, QVBoxLayout, QWidget)

from command_center.meta import archetypes, metric
from command_center.meta.lists import Catalogue, EventList, catalogue
from command_center.meta.reader import read_list
from command_center.ui.charts import RateChart, RateItem
from command_center.ui.richtext import RichTextView
from command_center.ui.theme import C
from command_center.ui.widgets import Combo, Table, Tick, TickGrid, button, label, pct

if TYPE_CHECKING:
    from command_center.ui.tools.faction_review.window import FactionReviewWindow

LISTHAMMER = "https://listhammer.info/?faction={}"
RECORD = re.compile(r"^\s*(\d+)\s*[-–/ ]\s*(\d+)(?:\s*[-–/ ]\s*(\d+))?\s*$")
HOW = ("On Listhammer, open a player's list (the icon on the line of their result), copy it, then Add list: paste it "
       "with the player's record. " + str(metric.RELEVANT_LISTS) + " lists or more make a sample worth reading.")
SUCCESS_TIP = ("Success: the share of the faction's wins earned by the lists with it = played x relative win rate.\n"
               "Played: the share of the faction's lists with it (how many players chose it, whatever they scored).\n"
               f"Smoothed: its win rate pulled towards the faction's, as if {metric.SMOOTHING} more games had been played "
               "at the faction's rate:\nthe fewer its games, the closer. A draw counts as half a win. "
               f"Dimmed: in fewer than {metric.FEW_LISTS} lists.")
COLUMNS = [("n", "Name"), ("l", "Lists"), ("p", "Played"), ("w", "Win %"), ("x", "Success")]
WIDTHS = [-130, 42, 54, 52, 60]
CHART_TIP = "Most successful first: success weighs how often it is played and how often it wins."
TOP_COMBINATIONS = 5


def share(x: float) -> str:
    """A success: a share of the faction's wins, often a few percent, with one decimal."""
    return f"{x:.1%}"


def parse_record(text: str) -> tuple[int, int, int] | None:
    """"4-1" or "4-1-0": (wins, losses, draws); None when it is no record."""
    m = RECORD.match(text)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else None


def _table(units: bool = False, rows: int = 8) -> Table:
    t = Table(COLUMNS + ([("c", "Copies")] if units else []), WIDTHS + ([52] if units else []), rows=rows)
    for i in range(1, len(COLUMNS)):
        t.headerItem().setToolTip(i, SUCCESS_TIP)
    return t


def rate_item(r: metric.Standing) -> RateItem:
    """A standing as a bar of the charts: its pick rate, its win rate as played."""
    return RateItem(r.name, r.name, r.popularity, r.win_rate,
                    f"{r.lists} list{'s' if r.lists != 1 else ''}  ·  success {share(r.success)}", r.few,
                    [r.name, f"Picked: {pct(r.popularity)} of the lists ({r.lists})",
                     f"Won: {pct(r.win_rate)} of {r.games} games (smoothed {pct(r.smoothed)})",
                     f"Success: {share(r.success)} of the faction's wins"]
                    + ([f"Fewer than {metric.FEW_LISTS} lists: not to be trusted"] if r.few else []))


class MetaPanel(QWidget):
    def __init__(self, win: "FactionReviewWindow"):
        super().__init__()
        self.win = win
        self.store = win.ctx.meta
        self.view = ""
        self.cat: Catalogue | None = None
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        col.addWidget(label("Meta analysis", "h2"))
        self.summary = label("", wrap=True)
        col.addWidget(self.summary)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(button("Open Listhammer", self.open_listhammer, tip="The faction's tournament results, in your browser"))
        head.addWidget(button("Add list…", self.add_list, "accent"))
        self.remove_btn = button("Remove list", self.remove_list, tip="The list selected in Lists")
        head.addWidget(self.remove_btn)
        head.addStretch(1)
        col.addLayout(head)
        self.note = label(HOW, "muted", wrap=True)
        col.addWidget(self.note)

        self.tabs = QTabWidget()
        self.detachments = RateChart()
        self.detachments.setToolTip(CHART_TIP)
        self.combinations = _table(rows=TOP_COMBINATIONS)
        self.combinations.headerItem().setText(0, "Detachments")
        dets = QWidget()
        box = QVBoxLayout(dets)
        box.setContentsMargins(4, 4, 4, 4)
        box.setSpacing(4)
        box.addWidget(self.detachments, 1)
        box.addWidget(label(f"The {TOP_COMBINATIONS} most played combinations of {metric.ARMY_DP} DP", "muted"))
        box.addWidget(self.combinations)
        self.combinations.fit_rows(1, TOP_COMBINATIONS)
        self.dispositions = RateChart()
        self.dispositions.setToolTip(CHART_TIP)
        self.units = _table(units=True)
        self.lists = Table([("pl", "Player"), ("ev", "Event"), ("d", "Detachments"), ("r", "Record")],
                           [-90, -90, -120, 52], rows=8)
        self.lists.itemSelectionChanged.connect(self._list_selected)
        self.archetypes = RichTextView()
        for w, title in ((dets, "Detachments"), (self.dispositions, "Dispositions"), (self.units, "Units"),
                         (self.lists, "Lists"), (self.archetypes, "Archetypes")):
            self.tabs.addTab(w, title)
        col.addWidget(self.tabs, 1)

    def entries(self) -> list[EventList]:
        return self.store.lists(self.view)

    def set_view(self, view: str):
        self.view = view
        try:
            dispositions = self.win.ctx.missions.dispositions
        except (OSError, ValueError):
            dispositions = []
        self.cat = catalogue(self.win.engine, view, dispositions)
        self.refresh()

    # ---------------- what the lists say ----------------
    def refresh(self):
        lists = self.entries()
        s = metric.sample(lists)
        if not lists:
            self.summary.setText(f"{self.cat.name}: no tournament list yet")
        else:
            self.summary.setText(f"{self.cat.name}: {s.lists} list{'s' if s.lists != 1 else ''}  ·  {s.games} games  ·  "
                                 f"win rate {pct(s.win_rate)} "
                                 f"± {pct(s.margin)}" + ("" if s.relevant else
                                                        f"  ·  {metric.RELEVANT_LISTS}+ lists recommended"))
        empty, reference = "Add tournament lists to see them.", s.win_rate if lists else None
        self.detachments.set_rates([rate_item(r) for r in metric.detachments(lists)], reference, empty)
        self.dispositions.set_rates([rate_item(r) for r in metric.dispositions(lists)], reference, empty)
        self._fill(self.combinations, metric.combinations(lists, self.cat.dp, top=TOP_COMBINATIONS))
        self._fill(self.units, metric.units(lists), units=True)
        self.lists.clear_rows()
        for i, e in enumerate(lists):
            self.lists.add_row((e.player or "–", e.event or "–", e.detachment, e.record), key=i)
        self.remove_btn.setEnabled(False)
        self._show_archetypes(lists)

    @staticmethod
    def _fill(t: Table, rows: list[metric.Standing], units: bool = False):
        t.clear_rows()
        for r in rows:
            values = [r.name, r.lists, pct(r.popularity), pct(r.win_rate), share(r.success)]
            if units:
                values.append(f"{r.copies:.1f}")
            t.add_row(values, key=r.name, color=C["dim"] if r.few else None)

    def _show_archetypes(self, lists: list[EventList]):
        w = self.archetypes
        w.clear()
        w.h2("The two most successful archetypes")
        found = archetypes.archetypes(lists)
        if not found:
            w.meta("Add tournament lists to see them.")
        for n, a in enumerate(found, 1):
            st = a.standing
            w.h2(f"{n}. {a.detachment}" + (f"  ·  {a.disposition}" if a.disposition else ""))
            w.meta(f"{len(a.lists)} list{'s' if len(a.lists) != 1 else ''}  ·  {st.games} games  ·  win rate "
                   f"{pct(st.win_rate)} (smoothed {pct(st.smoothed)})  ·  success {share(st.success)}"
                   + (f"  ·  {a.points} pts on average" if a.points else ""))
            w.h3("Core", "in half of its lists or more")
            w.html("<ul>" + "".join(f"<li>{c}x {escape(name)} &nbsp;<i>{pct(a.inclusion[name])} of its lists</i></li>"
                                    for name, c in a.core.items()) + "</ul>")
            if a.flex:
                w.h3("Flex picks", "in a quarter to a half of its lists")
                w.html("<ul>" + "".join(f"<li>{c}x {escape(name)} &nbsp;<i>{pct(a.inclusion[name])}</i></li>"
                                        for name, c in a.flex.items()) + "</ul>")
            best = a.best
            w.meta(f"Its best list: {best.player or 'unnamed'}" + (f" at {best.event}" if best.event else "")
                   + f", {best.record}")
        w.gap()
        w.meta("Success is the share of the faction's wins earned by an archetype's lists, its win rate smoothed "
               "(see the tables' headings).")
        w.done()

    # ---------------- adding and removing lists ----------------
    def open_listhammer(self):
        QDesktopServices.openUrl(QUrl(LISTHAMMER.format(quote(self.cat.name.replace("’", "'")))))

    def add_list(self):
        dialog = AddListDialog(self, self.cat)
        if dialog.exec() == QDialog.Accepted and dialog.entry:
            self.store.add(self.view, dialog.entry)
            self.refresh()

    def _list_selected(self):
        self.remove_btn.setEnabled(self.lists.selected_key() is not None)

    def remove_list(self, ask: bool = True):
        i = self.lists.selected_key()
        if i is None:
            return
        e = self.entries()[i]
        if ask and QMessageBox.question(self, "Remove list", f"Remove {e.player or 'this'} list ({e.detachment}, "
                                        f"{e.record}) from the meta analysis?") != QMessageBox.Yes:
            return
        self.store.remove(self.view, i)
        self.refresh()


class AddListDialog(QDialog):
    """Paste a tournament list and give its record: what the app reads from it is shown as it is pasted."""

    def __init__(self, parent: QWidget, cat: Catalogue):
        super().__init__(parent)
        self.setWindowTitle(f"Add a {cat.name} tournament list")
        self.resize(900, 640)
        self.cat = cat
        self.entry: EventList | None = None
        grid = QGridLayout(self)
        grid.setSpacing(6)
        grid.addWidget(label("The list, as copied (the GW app's or NewRecruit's text)", "muted"), 0, 0)
        self.text = QPlainTextEdit()
        self.text.textChanged.connect(self._read)
        grid.addWidget(self.text, 1, 0, 8, 1)

        form = QVBoxLayout()
        form.setSpacing(4)
        self.record = QLineEdit()
        self.record.setPlaceholderText("W-L-D, e.g. 4-1-0")
        self.record.textChanged.connect(self._check)
        self.player, self.event, self.date = QLineEdit(), QLineEdit(), QLineEdit()
        self.date.setPlaceholderText("YYYY-MM-DD")
        self.disposition = Combo()
        self.disposition.addItems(["", *cat.dispositions])
        for text, field in (("Record (wins-losses-draws)", self.record), ("Player", self.player), ("Event", self.event),
                            ("Date", self.date), ("Force Disposition", self.disposition)):
            form.addWidget(label(text, "muted"))
            form.addWidget(field)
        form.addWidget(label("Detachments", "muted"))
        grid_box = TickGrid()
        self.detachments: dict[str, Tick] = {}
        for name in cat.detachments:
            tick = self.detachments[name] = grid_box.add(Tick(name))
            tick.toggled.connect(self._check)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(grid_box)
        scroll.setMaximumHeight(140)
        form.addWidget(scroll)
        form.addSpacing(6)
        self.found = label("", wrap=True)
        form.addWidget(self.found, 1)
        grid.addLayout(form, 1, 1, 8, 1)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)

        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button("Cancel", self.reject))
        self.save_btn = button("Add", self.save, "accent")
        bar.addWidget(self.save_btn)
        grid.addLayout(bar, 9, 0, 1, 2)
        self.units: dict[str, int] = {}
        self.points = 0
        self._check()

    def _read(self):
        r = read_list(self.text.toPlainText(), self.cat)
        self.units, self.points = r.units, r.points
        for name, tick in self.detachments.items():
            tick.setChecked(name in r.detachments)
        if r.disposition in self.cat.dispositions:
            self.disposition.setCurrentText(r.disposition)
        lines = [f"{c}x {n}" for n, c in r.units.items()]
        found = (f"Detachments: {' + '.join(r.detachments)}\n" if r.detachments else "") \
            + f"{sum(r.units.values())} units read" + (f", {r.points} pts" if r.points else "") + ":\n" + "\n".join(lines)
        if r.unknown:
            found += "\n\nNot found in this faction (left out):\n" + "\n".join(r.unknown)
        self.found.setText(found if r.units or r.unknown else "")
        self._check()

    def problem(self) -> str | None:
        if not self.units:
            return "Paste the list: no unit of this faction read yet."
        if not self.chosen():
            return "Tick the list's detachment(s)."
        record = parse_record(self.record.text())
        if not record or not sum(record):
            return "Give the player's record: wins-losses(-draws)."
        return None

    def chosen(self) -> list[str]:
        return [name for name, tick in self.detachments.items() if tick.isChecked()]

    def _check(self):
        problem = self.problem()
        self.save_btn.setEnabled(problem is None)
        self.save_btn.setToolTip(problem or "")

    def save(self):
        if self.problem():
            return
        w, lo, d = parse_record(self.record.text())
        self.entry = EventList(self.chosen(), dict(self.units), w, lo, d, self.disposition.currentText(),
                               self.points, self.event.text().strip(), self.player.text().strip(),
                               self.date.text().strip(), self.text.toPlainText())
        self.accept()

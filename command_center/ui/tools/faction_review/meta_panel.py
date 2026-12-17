"""The Faction Review's Meta analysis, the right third of its window: what tournament results say of the
faction (view), from the meta database (command_center.meta.db: the app's own PostgreSQL). Detachments and
Force Dispositions are bar charts (pick rate, win rate over it, most successful first), with the five most
played detachment combinations of 3 DP under the detachments'; units are a table ranked by success; then
the lists, the two most successful archetypes, the faction month by month (Trends) and every faction among
the period's results (Factions). A detachment or a unit is clickable wherever it is named: the window shows
it on the left (a combination: a menu of its detachments).

Update (one button, off the window's thread: command_center.meta.update) creates the database the first
time, then adds what the sources have new. A week picked on a calendar keeps the results from that week
on (a balance update changes the meta)."""
from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING
from urllib.parse import quote

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QCursor, QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QMenu, QTabWidget, QToolTip, QVBoxLayout, QWidget

from command_center.meta import archetypes, metric, update
from command_center.meta.lists import Catalogue, EventList, catalogue
from command_center.meta.server import VERSION
from command_center.ui.charts import RateChart, RateItem
from command_center.ui.richtext import RichTextView
from command_center.ui.theme import C
from command_center.ui.widgets import Table, WeekPicker, button, label, pct
from command_center.ui.worker import Task

if TYPE_CHECKING:
    from command_center.ui.tools.faction_review.window import FactionReviewWindow

SOURCE_LABELS = {m.NAME: m.LABEL for m in update.SOURCES}
HOW = ("Update adds what the sources have new to the meta database; pick a week on the calendar to see the results "
       f"from then on. {metric.RELEVANT_LISTS} results or more make a sample worth reading.")
UPDATE_TIP = "\n\n".join([f"{m.LABEL}: {m.ATTRIBUTION}. {m.WHAT}\n{m.HOME}" for m in update.SOURCES] + [
    f"The first update creates the meta database: it downloads the app's own PostgreSQL {VERSION} (about 25 MB), "
    "which runs while the app does."])
NO_DATABASE = ("No meta database yet: Update creates it (it downloads the app's own PostgreSQL, about 25 MB, "
               "once), then reads every tournament result of the sources.")
SUCCESS_TIP = ("Success: the share of the faction's wins earned by the lists with it = played x relative win rate.\n"
               "Played: the share of the faction's lists with it (how many players chose it, whatever they scored).\n"
               f"Smoothed: its win rate pulled towards the faction's, as if {metric.SMOOTHING} more games had been played "
               "at the faction's rate:\nthe fewer its games, the closer. A draw counts as half a win. "
               f"Dimmed: in fewer than {metric.FEW_LISTS} lists.")
COLUMNS = [("n", "Name"), ("l", "Lists"), ("p", "Played"), ("w", "Win %"), ("x", "Success")]
WIDTHS = [-130, 42, 54, 52, 60]
CHART_TIP = "Most successful first: success weighs how often it is played and how often it wins."
TOP_COMBINATIONS = 5
DETACHMENT, DATASHEET = "detachment", "datasheet"           # what a link of the archetypes shows
LIST_DETACHMENTS = 3                                        # the Lists' column of detachments
TREND_DETACHMENTS = 4                                       # the Trends'


def share(x: float) -> str:
    """A success: a share of the faction's wins, often a few percent, with one decimal."""
    return f"{x:.1%}"


def _table(units: bool = False, rows: int = 8) -> Table:
    t = Table(COLUMNS + ([("c", "Copies")] if units else []), WIDTHS + ([52] if units else []), rows=rows)
    for i in range(1, len(COLUMNS)):
        t.headerItem().setToolTip(i, SUCCESS_TIP)
    return t


def link(kind: str, name: str) -> str:
    """A name as a link of the archetypes, to show it on the left."""
    return f'<a class="ref" href="{kind}:{quote(name)}">{escape(name)}</a>'


def clickable(t: Table, tip: str) -> Table:
    t.viewport().setCursor(Qt.PointingHandCursor)
    t.setToolTip(tip)
    return t


def _page(*widgets, stretch: int = -1) -> QWidget:
    """Widgets one above the other, the one at `stretch` taking the room."""
    page = QWidget()
    box = QVBoxLayout(page)
    box.setContentsMargins(4, 4, 4, 4)
    box.setSpacing(4)
    for i, w in enumerate(widgets):
        box.addWidget(w, 1 if i == stretch % len(widgets) else 0)
    return page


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
        self.db = win.ctx.meta
        self.view = ""
        self.cat: Catalogue | None = None
        self.task: Task | None = None
        self.shown: list[EventList] = []
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        col.addWidget(label("Meta analysis", "h2"))
        self.summary = label("", wrap=True)
        col.addWidget(self.summary)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.update_btn = button("Update", self.update_data, tip=UPDATE_TIP)
        head.addWidget(self.update_btn)
        self.week = WeekPicker("The results from this week on (a balance update changes the meta): pick it on the "
                               "calendar, or All dates")
        self.week.changed.connect(lambda _monday: self.refresh())
        head.addWidget(self.week)
        head.addStretch(1)
        col.addLayout(head)
        self.status = label("", "muted", wrap=True)
        col.addWidget(self.status)
        col.addWidget(label(HOW, "muted", wrap=True))

        self.tabs = QTabWidget()
        self.detachments = RateChart(self.show_detachments)
        self.detachments.setToolTip(CHART_TIP)
        self.combinations = _table(rows=TOP_COMBINATIONS)
        self.combinations.headerItem().setText(0, "Detachments")
        clickable(self.combinations, "Click: one of its detachments, on the left")
        self.combinations.itemClicked.connect(lambda item, _col: self.show_detachments(item.data(0, Qt.UserRole)))
        combos = label(f"The {TOP_COMBINATIONS} most played combinations of {metric.ARMY_DP} DP", "muted")
        dets = _page(self.detachments, combos, self.combinations, stretch=0)
        self.combinations.fit_rows(1, TOP_COMBINATIONS)
        self.dispositions = RateChart()
        self.dispositions.setToolTip(CHART_TIP)
        self.units = clickable(_table(units=True), "Click: its datasheet, on the left")
        self.units.itemClicked.connect(lambda item, _col: self.show_datasheet(item.data(0, Qt.UserRole)))
        self.units_note = label("", "muted", wrap=True)
        self.lists = Table([("pl", "Player / list"), ("ev", "Event"), ("dt", "Date"), ("d", "Detachments"),
                            ("r", "Record"), ("s", "From")], [-90, -90, 74, -120, 52, 64], rows=8)
        self.lists.itemDoubleClicked.connect(self._open_event)
        self.lists.itemClicked.connect(self._list_clicked)
        self.lists.setToolTip("Click its detachments: them, on the left. Double-click elsewhere: the list's event, "
                              "in your browser")
        self.archetypes = RichTextView()
        self.archetypes.text.anchorClicked.connect(self._link_clicked)
        doc = self.archetypes.text.document()
        doc.setDefaultStyleSheet(doc.defaultStyleSheet() + f"a.ref {{ color: {C['def']}; text-decoration: none; }}")
        self.trend_detachments: dict[str, list[str]] = {}
        self.trends = Table([("m", "Month"), ("n", "Results"), ("l", "Lists"), ("w", "Win %"),
                             ("d", "Most played detachments: picked")], [70, 56, 44, 92, -200], rows=8)
        self.trends.setToolTip("The faction month by month: its results, win rate (± its 95% margin), and how often "
                               "its most played detachments are picked (click them: one, on the left)")
        self.trends.itemClicked.connect(self._trend_clicked)
        self.factions = Table([("f", "Faction"), ("n", "Results"), ("s", "Share"), ("w", "Win %"), ("l", "Lists")],
                              [-150, 56, 50, 92, 48], rows=8)
        self.factions.setToolTip("Every faction among the period's results: how many, their share of all, their "
                                 "win rate (± its 95% margin). Double-click: show that faction")
        self.factions.itemDoubleClicked.connect(self._open_faction)
        for w, title in ((dets, "Detachments"), (self.dispositions, "Dispositions"),
                         (_page(self.units_note, self.units), "Units"), (self.lists, "Lists"),
                         (self.archetypes, "Archetypes"), (self.trends, "Trends"), (self.factions, "Factions")):
            self.tabs.addTab(w, title)
        col.addWidget(self.tabs, 1)

    def since(self) -> str | None:
        """The Monday of the week picked (None: all dates)."""
        return self.week.monday.isoformat() if self.week.monday else None

    def set_view(self, view: str):
        self.view = view
        try:
            dispositions = self.win.ctx.missions.dispositions
        except (OSError, ValueError):
            dispositions = []
        self.cat = catalogue(self.win.engine, view, dispositions)
        self.refresh()

    # ---------------- shown on the left ----------------
    def show_detachments(self, names: str | list[str]):
        """Show a detachment on the left; of several (a combination, "A + B"), the one picked in a menu."""
        names = [n for n in (names.split(" + ") if isinstance(names, str) else names) if n]
        if len(names) > 1:
            menu = QMenu(self)
            for n in names:
                menu.addAction(n, lambda n=n: self.show_detachments(n))
            menu.exec(QCursor.pos())
        elif names and not self.win.show_detachment(names[0]):
            QToolTip.showText(QCursor.pos(), f"{names[0]}: not a detachment of {self.cat.name}")

    def show_datasheet(self, name: str):
        if name and not self.win.show_datasheet(name):
            QToolTip.showText(QCursor.pos(), f"{name}: not a datasheet of {self.cat.name}")

    def _link_clicked(self, url: QUrl):
        kind, name = url.scheme(), url.path(QUrl.FullyDecoded)
        if kind == DETACHMENT:
            self.show_detachments(name)
        elif kind == DATASHEET:
            self.show_datasheet(name)

    def _list_clicked(self, item, column: int):
        i = item.data(0, Qt.UserRole)
        if column == LIST_DETACHMENTS and i is not None:
            self.show_detachments(self.shown[i].detachments)

    def _trend_clicked(self, item, column: int):
        if column == TREND_DETACHMENTS:
            self.show_detachments(self.trend_detachments.get(item.data(0, Qt.UserRole), []))

    # ---------------- what the results say ----------------
    def refresh(self):
        if not self.cat:
            return
        if not self.db.exists:
            self._show_nothing(NO_DATABASE)
            return
        try:
            self._show()
        except Exception as e:  # noqa: BLE001 - the server down or broken: said, not raised in the window
            self._show_nothing(f"The meta database doesn't answer: {e}")

    def _show_nothing(self, why: str):
        self.summary.setText(f"{self.cat.name}: no tournament list yet")
        empty = "Update to see them."
        self.detachments.set_rates([], None, empty)
        self.dispositions.set_rates([], None, empty)
        for t in (self.combinations, self.units, self.lists, self.trends, self.factions):
            t.clear_rows()
        self.units_note.setText("")
        self.shown = []
        self.archetypes.clear()
        self.archetypes.meta(empty)
        self.archetypes.done()
        if not self.task:
            self.status.setText(why)

    def _show(self):
        db, view, since = self.db, self.view, self.since()
        s = db.sample(view, since)
        lists = db.lists(view, since)
        if not s.lists:
            self.summary.setText(f"{self.cat.name}: no tournament list yet")
        else:
            count = f"{s.lists} list{'s' if s.lists != 1 else ''}" if len(lists) == s.lists else \
                f"{s.lists} results ({len(lists)} with their list)"
            self.summary.setText(f"{self.cat.name}: {count}  ·  {s.games} games  ·  win rate {pct(s.win_rate)} "
                                 f"± {pct(s.margin)}" + ("" if s.relevant else
                                                        f"  ·  {metric.RELEVANT_LISTS}+ lists recommended"))
        empty, reference = "No result in this period.", s.win_rate if s.lists else None
        self.detachments.set_rates([rate_item(r) for r in db.standings(view, "detachments", since)], reference, empty)
        self.dispositions.set_rates([rate_item(r) for r in db.standings(view, "dispositions", since)], reference,
                                    empty)
        self._fill(self.combinations, db.standings(view, "combinations", since, dp=self.cat.dp, top=TOP_COMBINATIONS))
        self._fill(self.units, db.standings(view, "units", since), units=True)
        self.units_note.setText("" if not s.lists or len(lists) >= s.lists else
                                f"From the {len(lists)} lists known of {s.lists} results, each standing for the "
                                "results of its record. Sites publish the best results' lists more: where only "
                                "theirs are known, these say what the winners play rather than what wins.")
        self.lists.clear_rows()
        self.shown = lists
        for i, e in enumerate(lists):
            who = e.player or (f"“{e.title}”" if e.title else "–")
            self.lists.add_row((who, e.event or "–", e.date or "–", e.detachment, e.record,
                                SOURCE_LABELS.get(e.source, "You")), key=i)
        self._show_archetypes(lists)
        self._show_trends()
        self._show_factions(since)
        if not self.task:
            self.status.setText("Meta database: " + db.status(SOURCE_LABELS))

    @staticmethod
    def _fill(t: Table, rows: list[metric.Standing], units: bool = False):
        t.clear_rows()
        for r in rows:
            values = [r.name, r.lists, pct(r.popularity), pct(r.win_rate), share(r.success)]
            if units:
                values.append(f"{r.copies:.1f}")
            t.add_row(values, key=r.name, color=C["dim"] if r.few else None)

    def _show_trends(self):
        self.trends.clear_rows()
        self.trend_detachments = {}
        for m in reversed(self.db.months(self.view)):                         # the latest first
            s = m.sample
            self.trend_detachments[m.month] = list(m.detachments)
            picked = "  ·  ".join(f"{name} {pct(p)}" for name, p in m.detachments.items())
            self.trends.add_row((m.month, s.lists, m.lists, f"{pct(s.win_rate)} ± {pct(s.margin)}", picked),
                                key=m.month, color=C["dim"] if s.lists < metric.FEW_LISTS else None)

    def _names(self) -> dict[str, tuple[str, str]]:
        """Every view -> (its name as the Factions tab shows it, its family)."""
        out = {}
        for f in self.win.families:
            for v in f["views"]:
                own = len(f["views"]) > 1 and v["name"] != "Codex (no supplement)"
                out[v["view"]] = (v["name"] if own else f["name"], f["name"])
        return out

    def _show_factions(self, since: str | None):
        names = self._names()
        self.factions.clear_rows()
        for f in self.db.factions(since):
            s = f.sample
            self.factions.add_row((names.get(f.view, (f.view,))[0], f.results, pct(f.share),
                                   f"{pct(s.win_rate)} ± {pct(s.margin)}", f.lists), key=f.view,
                                  color=C["dim"] if f.results < metric.RELEVANT_LISTS else None)

    def _open_faction(self, *_):
        view = self.factions.selected_key()
        names = self._names()
        if view in names:
            self.win.set_faction(names[view][1], view)

    def _show_archetypes(self, lists: list[EventList]):
        w = self.archetypes
        w.clear()
        w.h2("The two most successful archetypes")
        found = archetypes.archetypes(lists)
        if not found:
            w.meta("No list in this period.")
        for n, a in enumerate(found, 1):
            st = a.standing
            w.raw(f"<h2>{n}. " + " + ".join(link(DETACHMENT, d) for d in a.detachment.split(" + "))
                  + (f"  ·  {escape(a.disposition)}" if a.disposition else "") + "</h2>")
            w.meta(f"{len(a.lists)} list{'s' if len(a.lists) != 1 else ''}  ·  {st.games} games  ·  win rate "
                   f"{pct(st.win_rate)} (smoothed {pct(st.smoothed)})  ·  success {share(st.success)}"
                   + (f"  ·  {a.points} pts on average" if a.points else ""))
            w.h3("Core", "in half of its lists or more")
            w.raw("<ul>" + "".join(f"<li>{c}x {link(DATASHEET, name)} &nbsp;<i>{pct(a.inclusion[name])} of its "
                                   "lists</i></li>" for name, c in a.core.items()) + "</ul>")
            if a.flex:
                w.h3("Flex picks", "in a quarter to a half of its lists")
                w.raw("<ul>" + "".join(f"<li>{c}x {link(DATASHEET, name)} &nbsp;<i>{pct(a.inclusion[name])}</i></li>"
                                       for name, c in a.flex.items()) + "</ul>")
            best = a.best
            w.meta(f"Its best list: {best.player or best.title or 'unnamed'}"
                   + (f" at {best.event}" if best.event else "")
                   + f", {best.record}")
        w.gap()
        w.meta("Success is the share of the faction's wins earned by an archetype's lists, its win rate smoothed "
               "(see the tables' headings). Click a detachment or a unit: it is shown on the left.")
        w.done()

    # ---------------- updating ----------------
    def update_data(self):
        """Create the meta database if it isn't, then add what the sources have new: off the window's thread."""
        self.update_btn.setEnabled(False)
        self.status.setText("Updating…")
        engine_db = self.win.ctx.engine.db
        try:
            dispositions = self.win.ctx.missions.dispositions
        except (OSError, ValueError):
            dispositions = []

        def catalogues():
            from uwur.api import Engine
            engine = Engine(db=engine_db)               # its own: the window's isn't shared with a thread
            return {v["view"]: catalogue(engine, v["view"], dispositions) for f in engine.factions()
                    for v in f["views"]}
        task = Task(lambda: None)
        task.work = lambda: update.update(self.db, catalogues, task.step.emit)
        task.step.connect(self._update_step)
        task.done.connect(self._updated)
        self.task = task.begin()

    def _update_step(self, message: str):
        self.status.setText(message)

    def _updated(self, report, error):
        self.update_btn.setEnabled(True)
        self.task = None
        if error:
            self.status.setText(f"Couldn't update: {error}")
            return
        self.refresh()
        self.status.setText("  ·  ".join(report) + "\n" + self.status.text())

    def _open_event(self, item, column: int):
        i = item.data(0, Qt.UserRole)
        if column != LIST_DETACHMENTS and i is not None and self.shown[i].url:
            QDesktopServices.openUrl(QUrl(self.shown[i].url))

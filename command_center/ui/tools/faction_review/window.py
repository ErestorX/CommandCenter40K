"""The Faction Review: one faction (and sub-faction) at a time, from UWUr. Two tabs on the left two
thirds of the window:

- Rules & detachments: the army rules, then each detachment (rules, enhancements, stratagems) with its
  Detachment Points, the most first, then by name; picked on the left, shown on the right;
- Datasheets: every datasheet of the faction by category (Epic Hero, Character, Battleline, Infantry...,
  Fortifications),
  the cheapest first, filtered by name or keyword, shown on the right in full (profiles, weapons,
  abilities, composition, points, keywords);

and the Meta analysis always in the right third: the faction's tournament results and what they say
(command_center.ui.tools.faction_review.meta_panel, on command_center.meta). A detachment or a unit clicked
there is shown here, on the left (show_detachment, show_datasheet).

It needs no army list: the launcher opens it whatever is selected."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QSplitter, QTabWidget, QVBoxLayout, QWidget

from command_center.config import ATTRIBUTION_SHORT
from command_center.ui.registry import Selection, register_tool
from command_center.ui.richtext import RichTextView
from command_center.ui.theme import C
from command_center.ui.tools.faction_review.meta_panel import MetaPanel
from command_center.ui.toolwindow import ToolWindow
from command_center.ui.views.rules import write_army_rules, write_datasheet, write_detachment
from command_center.ui.widgets import Combo, Table, button, label

if TYPE_CHECKING:
    from command_center.ui.app import App

ARMY_RULES = "army"                         # the rules list's first row
# The datasheets' categories, in the order shown, each with the keyword that puts a datasheet in it. A
# datasheet goes in the first of MATCH_ORDER it has (a Dedicated Transport is a Vehicle too, a Character
# often Infantry); one with none of them goes in OTHER, last.
CATEGORIES = [("Epic Hero", "EPIC HERO"), ("Characters", "CHARACTER"), ("Battleline", "BATTLELINE"),
              ("Infantry", "INFANTRY"), ("Beast", "BEAST"), ("Swarm", "SWARM"), ("Mounted", "MOUNTED"),
              ("Monster", "MONSTER"), ("Vehicle", "VEHICLE"), ("Dedicated Transport", "DEDICATED TRANSPORT"),
              ("Fortifications", "FORTIFICATION")]
MATCH_ORDER = ["EPIC HERO", "CHARACTER", "BATTLELINE", "DEDICATED TRANSPORT", "FORTIFICATION", "INFANTRY", "BEAST",
               "SWARM", "MOUNTED", "MONSTER", "VEHICLE"]
OTHER = "Other"


def first_points(ds) -> int:
    """A datasheet's cheapest unit size, in points (0 when it has none)."""
    return min((p.points for p in ds.points if not p.item), default=0)


def category(ds) -> str:
    """The category a datasheet is listed under (CATEGORIES), by its keywords."""
    keywords = {k.upper() for k in ds.keywords}
    names = {kw: name for name, kw in CATEGORIES}
    return next((names[kw] for kw in MATCH_ORDER if kw in keywords), OTHER)


def by_category(datasheets) -> list[tuple[str, list]]:
    """The datasheets in their categories (in CATEGORIES' order, OTHER last, the empty ones left out),
    each category's cheapest first (on its cheapest unit size; none: last), then by name."""
    groups: dict[str, list] = {}
    for ds in datasheets:
        groups.setdefault(category(ds), []).append(ds)
    order = [name for name, _ in CATEGORIES] + [OTHER]
    return [(name, sorted(groups[name], key=lambda d: (first_points(d) or 10 ** 6, d.name)))
            for name in order if name in groups]


class FactionReviewWindow(ToolWindow):
    title_text = "Faction Review"

    def __init__(self, app: "App", selection: Selection | None):
        super().__init__(app, selection)
        self.engine = self.ctx.engine
        self.families = self.engine.factions()
        self.view: str = ""
        col = QVBoxLayout(self)
        col.setContentsMargins(8, 8, 8, 8)
        col.setSpacing(6)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        from command_center.ui.bridge_host import servitor_button
        bar.addWidget(button("Command Center", self.back))
        bar.addWidget(servitor_button(self))
        bar.addSpacing(12)
        bar.addWidget(label("Faction"))
        self.family_box = Combo()
        self.family_box.addItems([f["name"] for f in self.families])
        self.family_box.setMinimumContentsLength(22)
        self.family_box.currentIndexChanged.connect(self._family_changed)
        bar.addWidget(self.family_box)
        self.view_label = label("Sub-faction")
        bar.addWidget(self.view_label)
        self.view_box = Combo()
        self.view_box.setMinimumContentsLength(22)
        self.view_box.currentIndexChanged.connect(self._view_changed)
        bar.addWidget(self.view_box)
        bar.addStretch(1)
        bar.addWidget(label(ATTRIBUTION_SHORT, "muted"))
        col.addLayout(bar)

        self.tabs = QTabWidget()
        self.meta = MetaPanel(self)
        page = QSplitter()
        page.addWidget(self.tabs)
        page.addWidget(self.meta)
        page.setStretchFactor(0, 2)
        page.setStretchFactor(1, 1)
        page.setSizes([1000, 500])                             # the meta analysis: the right third
        col.addWidget(page, 1)
        self.rules_list = Table([("r", "Army rules and detachments"), ("dp", "DP")], [-200, 40], rows=12)
        self.rules_list.itemSelectionChanged.connect(self._show_rules)
        self.rules_text = RichTextView()
        self.tabs.addTab(self._split(self.rules_list, self.rules_text), "Rules && detachments")

        sheets = QWidget()
        left = QVBoxLayout(sheets)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(4)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by name or keyword")
        self.filter.textChanged.connect(self._fill_datasheets)
        left.addWidget(self.filter)
        self.sheet_list = Table([("n", "Datasheet")], [-200], rows=12)
        self.sheet_list.itemSelectionChanged.connect(self._show_datasheet)
        left.addWidget(self.sheet_list, 1)
        self.sheet_text = RichTextView()
        self.tabs.addTab(self._split(sheets, self.sheet_text), "Datasheets")
        self._family_changed(0)

    @staticmethod
    def _split(left: QWidget, right: QWidget) -> QSplitter:
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        split.setSizes([250, 750])
        return split

    @property
    def faction(self):
        return self.engine.faction(self.view)

    def set_faction(self, name: str, view: str | None = None):
        """Show a faction by name (and one of its views)."""
        self.family_box.setCurrentIndex(next(i for i, f in enumerate(self.families) if f["name"] == name))
        if view:
            views = [v["view"] for v in self.families[self.family_box.currentIndex()]["views"]]
            self.view_box.setCurrentIndex(views.index(view))

    @staticmethod
    def _key(t: Table, name: str):
        """The key of the row named `name` (its case aside), or None."""
        keys = {k.casefold(): k for k in t.keys() if isinstance(k, str)}
        return keys.get(name.casefold())

    def show_detachment(self, name: str) -> bool:
        """Show a detachment of the faction on the left (Rules & detachments); False: it hasn't one so named."""
        key = self._key(self.rules_list, name)
        if key is None:
            return False
        self.tabs.setCurrentIndex(0)
        self.rules_list.select(key)
        self._show_rules()
        return True

    def show_datasheet(self, name: str) -> bool:
        """Show a datasheet of the faction on the left (Datasheets), the filter cleared if it hides it; False:
        the faction has none so named."""
        if not any(ds.name.casefold() == name.casefold() for ds in self.faction.datasheets):
            return False
        if self._key(self.sheet_list, name) is None:
            self.filter.setText("")                             # fills the list again
        self.tabs.setCurrentIndex(1)
        self.sheet_list.select(self._key(self.sheet_list, name))
        self._show_datasheet()
        return True

    def _family_changed(self, i: int):
        views = self.families[i]["views"] if 0 <= i < len(self.families) else []
        self.view_box.blockSignals(True)
        self.view_box.clear()
        self.view_box.addItems([v["name"] for v in views])
        self.view_box.blockSignals(False)
        several = len(views) > 1
        self.view_box.setVisible(several)
        self.view_label.setVisible(several)
        self._view_changed(0)

    def _view_changed(self, i: int):
        views = self.families[self.family_box.currentIndex()]["views"]
        if not 0 <= i < len(views):
            return
        self.view = views[i]["view"]
        self._fill_rules()
        self._fill_datasheets()
        self.meta.set_view(self.view)

    # ---------------- rules & detachments ----------------
    def _fill_rules(self):
        t = self.rules_list
        t.clear_rows()
        t.add_row(("Army rules", ""), key=ARMY_RULES)
        for d in sorted(self.faction.detachments, key=lambda d: (-d.dp, d.name)):     # the most DP first
            t.add_row((d.name, d.dp), key=d.name)
        t.select(ARMY_RULES)
        self._show_rules()

    def _show_rules(self):
        key = self.rules_list.selected_key() or ARMY_RULES
        w = self.rules_text
        w.clear()
        faction = self.faction
        if key == ARMY_RULES:
            write_army_rules(w, faction)
        else:
            write_detachment(w, next(d for d in faction.detachments if d.name == key))
        w.done()

    # ---------------- datasheets ----------------
    def _fill_datasheets(self):
        q = self.filter.text().strip().lower()
        t = self.sheet_list
        was = t.selected_key()
        t.clear_rows()
        heading = QFont(t.font())
        heading.setBold(True)
        for name, sheets in by_category(self.faction.datasheets):
            sheets = [ds for ds in sheets if not q or q in ds.name.lower() or any(q in k.lower() for k in ds.keywords)]
            if not sheets:
                continue
            row = t.add_row((name.upper(),), color=C["att"])        # a category's heading: no key, not selectable
            row.setFlags(Qt.ItemIsEnabled)
            row.setFont(0, heading)
            for ds in sheets:
                t.add_row((f"   {ds.name}",), key=ds.name)
        keys = [k for k in t.keys() if k is not None]
        if keys:
            t.select(was if was in keys else keys[0])
        self._show_datasheet()

    def _show_datasheet(self):
        name = self.sheet_list.selected_key()
        w = self.sheet_text
        w.clear()
        if name:
            write_datasheet(w, self.engine.datasheet(self.view, name), self.faction)
        w.done()


@register_tool("faction_review", "Faction Review", "One faction's army rules, detachments and datasheets, and its "
               "meta analysis: the detachments, dispositions and units that succeed in its tournament lists, and its "
               "two most successful archetypes.", order=6, needs_armies=False)
def open_faction_review(app: "App", selection: Selection | None) -> FactionReviewWindow:
    return FactionReviewWindow(app, selection)

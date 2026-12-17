"""First window: choose the attacker and defender army lists, then a tool. Tools that need no army
list have their buttons apart, on the left of the others.

A list can be added from here: "Add..." takes a list's NewRecruit share link (the dialog says how to get
it), fetches the list, saves it in the lists folder under a new name, and selects it. "Update" fetches the
selected list again from its link, after it was changed in NewRecruit.

The demonstration lists the app comes with are listed last, a little apart, with a [DEMO] tag. "Delete..."
removes one of the user's own lists (never a demonstration list, nor a file picked from elsewhere): its
file goes to the system's bin, and what was saved for it (its tests, the army plans and the games it is
part of) is removed with it."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QFile, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from command_center.config import ATTRIBUTION_SHORT as ATTRIBUTION, LISTS_DIR, PROJECT_ROOT
from command_center.lists.library import can_delete, delete_list, is_demo, name_problem
from command_center.lists.store import SUFFIX, SavedList, add_from_link, link_problem, load_list, refetch
from command_center.ui.registry import Selection, Tool, tools
from command_center.ui.theme import C
from command_center.ui.widgets import Panel, button, label, rule
from command_center.ui.worker import Task

if TYPE_CHECKING:
    from command_center.ui.app import App

DEMO_TAG = "[DEMO]"
DEMO_TIP = "A demonstration list: it comes with the app, and can't be deleted."


def to_bin(path: Path) -> None:
    """Put a file in the system's bin; where there is none to put it in, delete it."""
    if not QFile.moveToTrash(str(path)) and path.exists():
        path.unlink()


class ListPicker(Panel):
    def __init__(self, launcher: "Launcher", app: "App", role: str):
        super().__init__()
        self.launcher, self.app, self.role = launcher, app, role
        self.paths: list[Path] = []
        self.army: SavedList | None = None

        col = QVBoxLayout(self)
        col.setContentsMargins(12, 12, 12, 12)
        col.setSpacing(0)
        col.addWidget(label(role.upper(), "att" if role == "attacker" else "def"))
        col.addWidget(label("Army list", "h2"))
        col.addSpacing(6)
        self.listbox = QListWidget()
        self.listbox.itemSelectionChanged.connect(self._on_select)
        col.addWidget(self.listbox, 1)
        col.addSpacing(6)
        btns = QHBoxLayout()
        btns.setSpacing(6)
        for text, command in (("Browse...", self.browse), ("Refresh", self.refresh), ("Add...", self.add)):
            btns.addWidget(button(text, command))
        btns.addStretch(1)
        self.update_btn = button("Update", self.update_list,
                                 tip="Fetch the selected list again from its NewRecruit link (after it was changed there)")
        self.update_btn.setEnabled(False)
        btns.addWidget(self.update_btn)
        self.updating: Task | None = None
        self.delete_btn = button("Delete...", self.delete, tip="Delete the selected list, and what was saved for it")
        self.delete_btn.setEnabled(False)
        btns.addWidget(self.delete_btn)
        col.addLayout(btns)
        col.addSpacing(8)
        self.preview = label("No list selected", "muted", wrap=True)
        col.addWidget(self.preview)
        self.refresh()

    def _fill(self):
        """The lists of `paths`, nothing selected; no one is told. The user's own first, then, a little
        apart and tagged, the demonstration lists."""
        own = [p for p in self.paths if not is_demo(p, LISTS_DIR)]
        demo = [p for p in self.paths if is_demo(p, LISTS_DIR)]
        self.paths = own + demo
        self.listbox.blockSignals(True)
        self.listbox.clear()
        for p in own:
            self._item(p.stem, p)
        if own and demo:
            gap = QListWidgetItem("")                           # a little room between the two: nothing to select
            gap.setFlags(Qt.NoItemFlags)
            gap.setSizeHint(QSize(0, 10))
            self.listbox.addItem(gap)
        for p in demo:
            item = self._item(f"{p.stem}   {DEMO_TAG}", p)
            item.setForeground(QColor(C["muted"]))
            item.setToolTip(DEMO_TIP)
        self.listbox.blockSignals(False)

    def _item(self, text: str, path: Path) -> QListWidgetItem:
        item = QListWidgetItem(text)
        item.setData(Qt.UserRole, path)
        self.listbox.addItem(item)
        return item

    def _item_of(self, path: Path) -> QListWidgetItem | None:
        return next((it for it in (self.listbox.item(i) for i in range(self.listbox.count()))
                     if it.data(Qt.UserRole) == path), None)

    def refresh(self):
        keep = self.selected_path
        found = sorted(LISTS_DIR.glob(f"*{SUFFIX}")) if LISTS_DIR.exists() else []
        self.paths = found + [p for p in self.paths if p not in found]
        self._fill()
        if keep in self.paths:
            self.select(keep)

    @property
    def selected_path(self) -> Path | None:
        chosen = self.listbox.selectedItems()
        return chosen[0].data(Qt.UserRole) if chosen else None

    def select(self, path: Path | None):
        if path is not None and path not in self.paths:
            self.paths.append(path)
            self._fill()
        self.listbox.blockSignals(True)
        self.listbox.clearSelection()
        self.listbox.setCurrentItem(None)
        if path is not None:
            self.listbox.setCurrentItem(self._item_of(path))
        self.listbox.blockSignals(False)
        self._on_select()

    def browse(self):
        f, _ = QFileDialog.getOpenFileName(self, f"Choose the {self.role} list",
                                           str(LISTS_DIR if LISTS_DIR.exists() else PROJECT_ROOT),
                                           f"Army list (*{SUFFIX});;All files (*)")
        if f:
            self.select(Path(f))

    def add(self):
        """Paste a list's link, name it: it is fetched, saved with the others and selected here."""
        AddListDialog(self, self.app, self.role, self._added).open()

    def delete(self, ask: bool = True):
        """Delete the selected list, if it is one of the user's own: its file goes to the system's bin, and
        what was saved for it is removed. Asked first, saying what goes with it."""
        path = self.selected_path
        if path is None or not can_delete(path, LISTS_DIR):
            return
        ctx = self.app.ctx
        saved = [f"{n} {what}" for what, n in ctx.list_data(path.name).items() if n]
        if ask and QMessageBox.question(
                self, "Command Center 40K",
                f'Delete the list "{path.stem}"?\n\nIts file goes to the bin.'
                + (f"\nWhat was saved for it is removed for good: {', '.join(saved)}." if saved else "")) != QMessageBox.Yes:
            return
        try:
            delete_list(path, LISTS_DIR, remove=to_bin)
        except (OSError, ValueError) as e:
            self.preview.setText(f"The list could not be deleted: {e}")
            return
        ctx.forget_list(path.name)
        for picker in (self.launcher.att, self.launcher.dfn):   # gone from both sides, selected or not
            picker.forget(path)

    def can_update(self) -> bool:
        """The selected list is one of the user's own, made from a NewRecruit link, and isn't being updated."""
        p, a = self.selected_path, self.army
        return bool(a and a.source and p and can_delete(p, LISTS_DIR) and self.updating is None)

    def update_list(self, ask: bool = True):
        """Fetch the selected list again from its NewRecruit link (on a worker thread), over its file. Asked
        first: what was saved for its units follows their names, and a unit renamed or gone loses it."""
        if not self.can_update():
            return
        army = self.army
        if ask and QMessageBox.question(
                self, "Command Center 40K",
                f'Update the list "{army.name}" from NewRecruit?\n\nIts file is replaced by the list as it is there '
                "now. Tests, army plans and games follow its units by name: a unit renamed or removed loses "
                "them.") != QMessageBox.Yes:
            return
        ctx = self.app.ctx

        def work():   # another thread: the list is fetched from NewRecruit
            with ctx.sim_lock:
                return refetch(ctx.sim_engine, army).path
        self.preview.setText("Fetching the list from NewRecruit…")
        self.update_btn.setEnabled(False)
        self.updating = Task(work)
        self.updating.done.connect(self._updated)
        self.updating.begin()

    def _updated(self, path, error):
        self.updating = None
        if error is not None:
            reason = ("NewRecruit could not be reached: check the connection." if isinstance(error, OSError)
                      else str(error))
            self._on_select()
            self.preview.setText(f"The list could not be updated. {reason}\n\n" + self.preview.text())
            return
        for picker in (self.launcher.att, self.launcher.dfn):   # both sides read it again, if they show it
            if picker.selected_path == path:
                picker._on_select()

    def forget(self, path: Path):
        """A list is gone: it is no longer listed here, nor selected."""
        keep = self.selected_path
        self.paths = [p for p in self.paths if p != path]
        self._fill()
        self.select(keep if keep != path else None)

    def _added(self, path: Path):
        for picker in (self.launcher.att, self.launcher.dfn):   # both sides list it; this one selects it
            picker.refresh()
        self.select(path)

    def _on_select(self):
        p = self.selected_path
        self.army = None
        self.delete_btn.setEnabled(p is not None and can_delete(p, LISTS_DIR))
        self.update_btn.setEnabled(False)
        if p:
            try:
                self.army = load_list(p)
            except Exception as e:  # noqa: BLE001 - show any problem to the user
                self.preview.setText(f"Could not read {p.name}:\n{e}")
                self.launcher.update_buttons()
                return
        self.update_btn.setEnabled(self.can_update())
        self._show_preview()
        self.launcher.update_buttons()

    def _show_preview(self):
        a = self.army
        if not a:
            self.preview.setText("No list selected")
            return
        engine = self.app.ctx.engine
        try:
            faction = engine.faction(a.spec.view).name
            report = engine.validate(a.spec)
        except ValueError as e:
            self.preview.setText(f"{a.title}\n⚠ {e}")
            return
        lines = [f"{faction}  ·  {report.points} pts  ·  {len(a.units)} units"]
        if a.spec.detachments:
            lines.append("Detachments: " + ", ".join(a.spec.detachments))
        if a.force_disposition:
            lines.append(f"Force Disposition: {a.force_disposition}")
        for w in dict.fromkeys(a.spec.warnings + report.warnings):
            lines.append(f"⚠ {w}")
        self.preview.setText("\n".join(lines))


HOW_TO_SHARE = (
    "In the NewRecruit app, when the list is finished:",
    "1.  Open the list's menu, then Share",
    "2.  Copy the link (https://www.newrecruit.eu/app/list/...)",
    "3.  Paste it below, and give the list a name",
)


class AddListDialog(QDialog):
    """Paste an army list's NewRecruit link and give it a new name: the list is fetched (on a worker thread)
    and saved next to the other lists. on_saved(path) is called once it is. To show with open(): the
    launcher waits for it."""

    def __init__(self, parent: QWidget, app: "App", role: str, on_saved):
        super().__init__(parent)
        self.app, self.on_saved = app, on_saved
        self.task: Task | None = None
        self.setWindowTitle("Command Center 40K — add an army list")
        self.setMinimumWidth(560)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        body = Panel()
        outer.addWidget(body)
        col = QVBoxLayout(body)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(0)
        col.addWidget(label(f"Add an army list ({role})", "h2"))
        col.addSpacing(8)

        how = Panel("cell")                                     # how to get the link
        lines = QVBoxLayout(how)
        lines.setContentsMargins(12, 8, 12, 8)
        lines.setSpacing(2)
        for i, line in enumerate(HOW_TO_SHARE):
            lines.addWidget(label(line, None if i else "muted"))
        col.addWidget(how)
        col.addSpacing(10)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(label("NewRecruit link"))
        self.link = QLineEdit()
        self.link.setPlaceholderText("https://www.newrecruit.eu/app/list/...")
        self.link.returnPressed.connect(self.save)
        row.addWidget(self.link, 1)
        row.addWidget(self._plain(button("Paste", self.paste)))
        col.addLayout(row)
        col.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(label("Name of the list (a new one)"))
        self.name = QLineEdit()
        self.name.setFixedWidth(300)
        self.name.returnPressed.connect(self.save)
        row.addWidget(self.name)
        row.addWidget(label(f"saved in {LISTS_DIR}", "muted"), 1)
        col.addLayout(row)
        col.addSpacing(6)
        self.problem = label("", "warn", wrap=True)
        col.addWidget(self.problem)
        col.addSpacing(8)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        btns.addWidget(self._plain(button("Cancel", self.reject)))
        self.save_btn = self._plain(button("Save", self.save, "accent"))
        btns.addWidget(self.save_btn)
        col.addLayout(btns)
        self.link.setFocus()

    @staticmethod
    def _plain(b: QPushButton) -> QPushButton:
        """Return in a field saves; nowhere else does it press a button."""
        b.setAutoDefault(False)
        return b

    def paste(self):
        """Put the clipboard's text in the link's field."""
        clip = QGuiApplication.clipboard().text().strip()
        if not clip:                                            # nothing on the clipboard, or not text
            self.problem.setText("There is no text on the clipboard.")
            return
        self.link.setText(clip)
        self.problem.setText("")

    def save(self):
        if self.task is not None:                               # already fetching
            return
        link, name = self.link.text().strip(), self.name.text()
        problem = link_problem(link) or name_problem(name, LISTS_DIR)
        if problem:
            self.problem.setText(problem)
            return
        ctx = self.app.ctx

        def work():   # another thread: the list is fetched from NewRecruit
            with ctx.sim_lock:
                return add_from_link(ctx.sim_engine, link, name, LISTS_DIR).path
        self.problem.setText("Fetching the list from NewRecruit…")
        self.save_btn.setEnabled(False)
        self.task = Task(work)
        self.task.done.connect(self._fetched)
        self.task.begin()

    def _fetched(self, path, error):
        self.task = None
        self.save_btn.setEnabled(True)
        if error is not None:
            reason = ("NewRecruit could not be reached: check the connection." if isinstance(error, OSError)
                      else str(error))
            self.problem.setText(f"The list could not be added. {reason}")
            return
        self.accept()
        self.on_saved(path)


class Launcher(QWidget):
    """Pick the attacker and defender lists, then open any registered tool."""

    def __init__(self, app: "App"):
        super().__init__()
        self.app = app
        self.tool_buttons: list[QPushButton] = []          # those that need both lists chosen
        grid = QGridLayout(self)
        grid.setContentsMargins(18, 18, 18, 18)
        grid.setSpacing(0)
        grid.addWidget(label("Command Center 40K — choose the armies", "h1"), 0, 0, 1, 3)
        sub = label(f"Rules: UWUr   ·   lists folder: {LISTS_DIR}", "muted")
        sub.setContentsMargins(0, 2, 0, 12)
        grid.addWidget(sub, 1, 0, 1, 3)
        self.att = ListPicker(self, app, "attacker")
        self.dfn = ListPicker(self, app, "defender")
        grid.addWidget(self.att, 2, 0)
        swap = button("⇄", self.swap)
        swap.setFixedWidth(52)
        mid = QVBoxLayout()
        mid.setContentsMargins(10, 10, 10, 10)
        mid.addWidget(swap)
        grid.addLayout(mid, 2, 1)
        grid.addWidget(self.dfn, 2, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)
        grid.setRowStretch(2, 1)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 14, 0, 0)
        bottom.setSpacing(8)
        from command_center.ui.bridge_host import ASK_SHORTCUT, ASK_TIP, ask_servitor
        bottom.addWidget(button("Ask the Servitor", lambda: ask_servitor(self.app), tip=ASK_TIP))
        QShortcut(QKeySequence(ASK_SHORTCUT), self, lambda: ask_servitor(self.app))
        bottom.addStretch(1)
        apart = [t for t in tools() if not t.needs_armies]
        needing = [t for t in tools() if t.needs_armies]
        for tool in apart:                      # on their own, left of a rule
            bottom.addWidget(self._tool_button(tool))
        if apart and needing:
            bottom.addSpacing(12)
            bottom.addWidget(rule())
            bottom.addSpacing(4)
        for tool in needing:
            b = self._tool_button(tool)
            bottom.addWidget(b)
            self.tool_buttons.append(b)
        grid.addLayout(bottom, 3, 0, 1, 3)
        # on its own line: next to the buttons it would be cut short on a narrow window
        credit = label(ATTRIBUTION, "muted")
        credit.setContentsMargins(0, 8, 0, 0)
        grid.addWidget(credit, 4, 0, 1, 3)
        paths = self.att.paths
        if len(paths) >= 2:
            self.att.select(paths[0])
            self.dfn.select(paths[1])
        self.update_buttons()

    def _tool_button(self, tool: Tool) -> QPushButton:
        return button(f"{tool.title}  →", lambda: self.open_tool(tool), "accent", tool.description)

    @property
    def selection(self) -> Selection | None:
        if self.att.army and self.dfn.army:
            return Selection(self.att.army, self.dfn.army)
        return None

    def update_buttons(self):
        ok = bool(getattr(self, "att", None) and getattr(self, "dfn", None) and self.att.army and self.dfn.army)
        for b in self.tool_buttons:
            b.setEnabled(ok)

    def swap(self):
        a, d = self.att.selected_path, self.dfn.selected_path
        self.att.select(d)
        self.dfn.select(a)

    def open_tool(self, tool: Tool):
        sel = self.selection
        if sel or not tool.needs_armies:
            self.app.open_tool(tool.key, sel)

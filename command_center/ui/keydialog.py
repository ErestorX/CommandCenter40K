"""The key window, at start-up while UWUr's database doesn't open (command_center.uwur_key): the user pastes
the key they were given, the app checks it opens the database (on a worker thread: decrypting takes a moment)
and keeps it. Without a key the app can't start: Quit."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout

from command_center import uwur_key
from command_center.ui.widgets import Panel, button, label
from command_center.ui.worker import Task

WIDTH = 600


class KeyDialog(QDialog):
    """To show with exec(): Accepted once a key that opens the database is saved, Rejected on Quit."""

    def __init__(self, problem: str = ""):
        super().__init__()
        self.task: Task | None = None
        self.setWindowTitle("Command Center 40K — UWUr key")
        self.setMinimumWidth(WIDTH)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        body = Panel()
        outer.addWidget(body)
        col = QVBoxLayout(body)
        col.setContentsMargins(18, 18, 18, 18)
        col.setSpacing(0)
        col.addWidget(label("Command Center 40K", "h1"))
        col.addSpacing(6)
        col.addWidget(label("The army rules come from UWUr, whose database is encrypted. Paste the key you "
                            "were given: the app checks it, and remembers it for the next times.", wrap=True))
        col.addSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(label("Key"))
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.returnPressed.connect(self.check)
        row.addWidget(self.key, 1)
        row.addWidget(self._plain(button("Paste", self.paste)))
        col.addLayout(row)
        col.addSpacing(6)
        self.problem = label("", "warn", wrap=True)
        self.problem.setVisible(False)
        col.addWidget(self.problem)
        self.details = label(problem, "muted", wrap=True)          # what UWUr said, for whoever looks into it
        self.details.setVisible(bool(problem))
        col.addWidget(self.details)
        col.addSpacing(10)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        btns.addWidget(self._plain(button("Quit", self.reject)))
        self.ok = self._plain(button("Check and save", self.check, "accent"))
        btns.addWidget(self.ok)
        col.addLayout(btns)
        self.key.setFocus()

    @staticmethod
    def _plain(b: QPushButton) -> QPushButton:
        """Return in the key's field checks it; nowhere else does it press a button."""
        b.setAutoDefault(False)
        return b

    def paste(self):
        """The clipboard's text in the key's field."""
        clip = QGuiApplication.clipboard().text().strip()
        if not clip:
            self.say("There is no text on the clipboard.")
            return
        self.key.setText(clip)
        self.say("")

    def say(self, text: str):
        self.problem.setText(text)
        self.problem.setVisible(bool(text))

    def check(self):
        """Try the key on a worker thread; saved and closed if it opens the database."""
        if self.task is not None:
            return
        key = self.key.text()
        if not key.strip():
            self.say("Paste the key first.")
            return
        self.say("Checking the key…")
        self.ok.setEnabled(False)
        self.task = Task(lambda: uwur_key.try_key(key))
        self.task.done.connect(self._checked)
        self.task.begin()

    def _checked(self, problem, error):
        self.task = None
        self.ok.setEnabled(True)
        if error is not None or problem:
            self.say(problem or f"The key could not be checked: {error}")
            return
        self.accept()

    def reject(self):
        if self.task is None:                   # not while the key is being checked
            super().reject()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            return                              # Quit says it: Escape alone doesn't close the app
        super().keyPressEvent(event)


def ensure_key() -> bool:
    """At start-up: UWUr's database opens, with a key UWUr finds or the one the app kept; else the key window.
    False when the user quits it."""
    uwur_key.use_saved_key()
    problem = uwur_key.database_problem()
    if problem is None:
        return True
    return KeyDialog(problem).exec() == QDialog.Accepted

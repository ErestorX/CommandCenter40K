"""Read-only rich text for the UI: headings, Wahapedia's HTML and card grids (used for stratagems), in a
pane (RichTextView, to place in a window) or a window of its own (RichTextWindow). Reusable by any tool
that needs to show rules text.

A view holds one document. Wahapedia's HTML goes into it nearly as it is: Qt lays out its lists and
tables. What is taken out first (prepare) is what was meant for Wahapedia's own pages: images, links,
and the colours and sizes written on its tags, which were chosen for a light page."""
from __future__ import annotations

import re
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QTextBrowser, QTextEdit, QVBoxLayout, QWidget

from command_center.ui.screen import screen_height
from command_center.ui.theme import C
from command_center.ui.widgets import button, label
from command_center.util import clean_glyphs

CARD = {"head": "#4a1715", "sub": "#1f4a73", "border": C["line"], "body": C["field"], "legend": C["grid"]}
FOUND = ("#7a6410", "white")                # a match of the search: its background, its ink
SOFT = "#c4c1bb"                            # italics: a little under the text's ink
BAR_INK = "#e8c9c6"                         # secondary text on a heading bar

STYLE = f"""
body {{ color: {C['ink']}; font-size: 10pt; }}
h1 {{ font-size: 16pt; font-weight: bold; margin-top: 6px; margin-bottom: 6px; }}
h2 {{ font-size: 13pt; font-weight: bold; color: {C['att']}; margin-top: 16px; margin-bottom: 4px; }}
h3, h4 {{ font-size: 11pt; font-weight: bold; margin-top: 10px; margin-bottom: 2px; }}
p {{ margin-top: 2px; margin-bottom: 4px; }}
ul, ol {{ margin-top: 2px; margin-bottom: 2px; }}
i {{ color: {SOFT}; }}
td {{ padding: 2px 4px; }}
.meta {{ font-size: 9pt; font-weight: normal; color: {C['muted']}; }}
.kwb, .kwbu, .kwbo, .kwbOne {{ font-size: 9pt; font-weight: bold; }}
.impact18, .hi_custom, .abName {{ font-size: 11pt; font-weight: bold; }}
.ShowFluff, .legend2, .abLegend {{ font-style: italic; color: {SOFT}; }}
.card-name {{ font-size: 11pt; font-weight: bold; color: white; }}
.card-cp {{ font-size: 12pt; font-weight: bold; color: white; }}
.card-type {{ font-size: 8pt; font-weight: bold; color: white; }}
.card-legend {{ font-size: 9pt; font-style: italic; color: {SOFT}; }}
.card-foot {{ font-size: 8pt; color: {C['muted']}; }}
.box-name {{ font-size: 11pt; font-weight: bold; color: white; }}
.box-tag {{ font-size: 9pt; font-weight: bold; color: {BAR_INK}; }}
.banner {{ font-size: 18pt; font-weight: bold; color: white; }}
.banner-meta {{ font-size: 9pt; color: {BAR_INK}; }}
.bar {{ font-size: 9pt; font-weight: bold; color: white; }}
.char-label {{ font-size: 8pt; font-weight: bold; color: {C['muted']}; }}
.char {{ font-size: 13pt; font-weight: bold; }}
.wab {{ font-size: 8pt; font-weight: bold; color: {C['att']}; }}
.kw {{ font-size: 9pt; }}
.rule-head {{ font-size: 9pt; font-weight: bold; color: {C['att']}; margin-top: 6px; }}
"""

_IMAGE = re.compile(r"<img\b[^>]*>", re.I)
_LINK = re.compile(r"</?a\b[^>]*>", re.I)
_STYLED = re.compile(r"""\s(?:style|width|height|max-width|bgcolor|bordercolor|cellpadding|cellspacing)\s*=\s*"""
                     r"""(?:"[^"]*"+|'[^']*'+|[^\s>]+)""", re.I)
_BREAK = r"(?:<br\s*/?>\s*)"
_BLOCK = r"(?:ul|ol|table)\b"                # what has margins of its own


def _table(tag: re.Match) -> str:
    """A table's opening tag: its lines in the theme's colour. One that Wahapedia only wraps another in
    (border="0") stays without lines."""
    lined = not re.search(r"""\bborder\s*=\s*["']?0""", tag.group(0), re.I)
    return (f'<table border="{int(lined)}" cellspacing="0" cellpadding="4" '
            f'style="border-collapse: collapse; border-color: {C["line"]};">')


def prepare(html_text: str) -> str:
    """Wahapedia's HTML, ready for the window's document: no images, no links, no colours or sizes of
    its own (the document's are used), tables with thin lines, no empty lines around lists and tables
    (they have their own margins) and never more than one between two paragraphs."""
    text = _LINK.sub("", _IMAGE.sub("", clean_glyphs(html_text or "")))
    text = re.sub(r"<table\b[^>]*>", _table, text, flags=re.I)
    text = re.sub(r"<(?!table\b)[a-zA-Z][^>]*>", lambda tag: _STYLED.sub("", tag.group(0)), text)
    text = re.sub(rf"{_BREAK}+(?=<{_BLOCK}|<div\b[^>]*>\s*<table\b)", "", text, flags=re.I)
    text = re.sub(rf"(</{_BLOCK}[^>]*>(?:\s*</div>)?)\s*{_BREAK}+", r"\1", text, flags=re.I)
    return re.sub(rf"{_BREAK}{{3,}}", "<br><br>", text, flags=re.I)


class RichTextView(QWidget):
    """Scrollable, read-only rich text with headings, rendered HTML and card grids, under a Find bar.

    Build content with h1/h2/h3/meta/line/html/cards, then call done(): it is shown. clear() starts
    again."""

    def __init__(self, parent: QWidget | None = None, flags=Qt.Widget):
        super().__init__(parent, flags)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(10, 8, 10, 6)
        bar.setSpacing(6)
        bar.addWidget(label("Find"))
        self.q = QLineEdit()
        self.q.setFixedWidth(240)
        self.q.returnPressed.connect(self.find)
        bar.addWidget(self.q)
        bar.addWidget(button("Next", self.find))
        bar.addStretch(1)
        self.find_bar = bar
        col.addLayout(bar)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.setStyleSheet(f"QTextBrowser {{ background: {C['panel']}; border: none; }}")
        self.text.document().setDefaultStyleSheet(STYLE)
        self.text.document().setDocumentMargin(16)
        col.addWidget(self.text, 1)
        self.parts: list[str] = []

    # ---- writing helpers ----
    def h1(self, s):
        self.parts.append(f"<h1>{escape(s)}</h1>")

    def h2(self, s):
        self.parts.append(f"<h2>{escape(s)}</h2>")

    def h3(self, s, meta: str = ""):
        tail = f' &nbsp; <span class="meta">{escape(meta)}</span>' if meta else ""
        self.parts.append(f"<h3>{escape(s)}{tail}</h3>")

    def meta(self, s):
        self.parts.append(f'<p class="meta">{escape(s)}</p>')

    def line(self, name: str, text: str, keywords: bool = False):
        """A line of plain text after its name in bold: "Core: Deep Strike, Scouts"."""
        value = f'<span class="kwb">{escape(text)}</span>' if keywords else escape(text)
        self.parts.append(f"<p><b>{escape(name)}</b> {value}</p>")

    def html(self, html_text: str):
        self.parts.append(f"<div>{prepare(html_text)}</div>")

    def raw(self, html_text: str):
        """HTML of the app's own (its colours and borders kept: not prepare()d)."""
        self.parts.append(html_text)

    def banner(self, title: str, meta: str = ""):
        """A title on a bar of the cards' colour, across the page."""
        self.parts.append(banner_html(title, meta))

    def bar(self, title: str):
        """A section's heading on a bar, across the page."""
        self.parts.append(bar_html(title))

    def boxes(self, boxes: list[dict], per_row: int = 2):
        """Bordered boxes, `per_row` per line (a row's share its height): each a dict with "name", and
        "tag" (on the right of the name), "sub" (a line under it), "body" (HTML), all optional."""
        self.parts.append(grid([box_html(b) for b in boxes], per_row))

    def gap(self):
        self.parts.append("<p>&nbsp;</p>")

    def cards(self, stratagems: list[dict], per_row: int = 3):
        """Stratagems as cards, `per_row` per line; cards in a row share its height."""
        if stratagems:
            self.parts.append(grid([self._card(st) for st in stratagems], per_row))

    @staticmethod
    def _card(st: dict) -> str:
        def row(content: str, color: str = "", span: int = 2) -> str:
            back = f' bgcolor="{color}"' if color else ""
            return f'<tr><td colspan="{span}"{back}>{content}</td></tr>'
        name = escape(clean_glyphs(st.get("name", "")).upper())
        rows = [f'<tr><td bgcolor="{CARD["head"]}"><span class="card-name">{name}</span></td>'
                f'<td bgcolor="{CARD["head"]}" align="right"><span class="card-cp">{escape(str(st.get("cp_cost", "?")))}CP'
                "</span></td></tr>"]
        if st.get("type"):
            rows.append(row(f'<span class="card-type">{escape(clean_glyphs(st["type"]).upper())}</span>', CARD["sub"]))
        if st.get("legend"):
            rows.append(row(f'<span class="card-legend">{escape(clean_glyphs(st["legend"]).strip())}</span>', CARD["legend"]))
        rows.append(row(prepare(st.get("description", ""))))
        foot = "  ·  ".join(x for x in (st.get("turn"), st.get("phase")) if x)
        if foot:
            rows.append(row(f'<span class="card-foot">{escape(clean_glyphs(foot))}</span>'))
        return f'<table width="100%" cellspacing="0" cellpadding="6">{"".join(rows)}</table>'

    def done(self):
        """The content is complete: lay it out."""
        self.text.setHtml("".join(self.parts))

    def clear(self):
        """Empty, to be written again."""
        self.parts = []
        self.text.clear()
        self.text.setExtraSelections([])

    def find(self):
        """Mark every match of the search, cards included, and go to the next one (the first again after the last)."""
        q = self.q.text().strip()
        doc, marks = self.text.document(), []
        cursor = doc.find(q) if q else QTextCursor()
        while not cursor.isNull():
            mark = QTextEdit.ExtraSelection()
            mark.cursor = cursor
            look = QTextCharFormat()
            look.setBackground(QColor(FOUND[0]))
            look.setForeground(QColor(FOUND[1]))
            mark.format = look
            marks.append(mark)
            cursor = doc.find(q, cursor)
        self.text.setExtraSelections(marks)
        if marks and not self.text.find(q):
            self.text.moveCursor(QTextCursor.Start)
            self.text.find(q)


def grid(cells: list[str], per_row: int) -> str:
    """Bordered cells, `per_row` per line, a line's cells as tall as the tallest."""
    if not cells:
        return ""
    share = 100 // per_row
    rows = []
    for start in range(0, len(cells), per_row):
        row = [f'<td width="{share}%" valign="top" bgcolor="{CARD["body"]}" style="border: 1px solid {CARD["border"]}; '
               f'padding: 0;">{c}</td>' for c in cells[start:start + per_row]]
        row += [f'<td width="{share}%"></td>'] * (per_row - len(row))
        rows.append(f"<tr>{''.join(row)}</tr>")
    return f'<table width="100%" cellspacing="10" cellpadding="0">{"".join(rows)}</table>'


def box_html(b: dict) -> str:
    tag = f'<td bgcolor="{CARD["head"]}" align="right"><span class="box-tag">{escape(b["tag"])}</span></td>' \
        if b.get("tag") else ""
    rows = [f'<tr><td bgcolor="{CARD["head"]}"><span class="box-name">{escape(clean_glyphs(b.get("name", "")))}</span>'
            f"</td>{tag}</tr>"]
    span = 2 if tag else 1
    if b.get("sub"):
        rows.append(f'<tr><td colspan="{span}" bgcolor="{CARD["legend"]}"><span class="card-foot">{escape(b["sub"])}'
                    "</span></td></tr>")
    if b.get("body"):
        rows.append(f'<tr><td colspan="{span}">{b["body"]}</td></tr>')
    return f'<table width="100%" cellspacing="0" cellpadding="6">{"".join(rows)}</table>'


def banner_html(title: str, meta: str = "") -> str:
    tail = f'<td bgcolor="{CARD["head"]}" align="right" valign="middle"><span class="banner-meta">{escape(meta)}</span></td>' \
        if meta else ""
    return (f'<table width="100%" cellspacing="0" cellpadding="8" style="margin-top: 8px;"><tr><td bgcolor="{CARD["head"]}">'
            f'<span class="banner">{escape(clean_glyphs(title))}</span></td>{tail}</tr></table>')


def bar_html(title: str) -> str:
    return (f'<table width="100%" cellspacing="0" cellpadding="4" style="margin-top: 6px;"><tr><td bgcolor="{CARD["head"]}">'
            f'<span class="bar">{escape(title.upper())}</span></td></tr></table>')


class RichTextWindow(RichTextView):
    """A RichTextView in a window of its own, kept above the one it was opened from, as tall as the screen:
    done() shows it."""

    def __init__(self, parent: QWidget | None, title: str, width: int = 760):
        super().__init__(parent, Qt.Window)             # a window of its own, kept above the one it was opened from
        self.setWindowTitle(title)
        self.setAttribute(Qt.WA_DeleteOnClose)
        screen_height(self, width, parent)
        self.find_bar.addWidget(button("Close", self.close))

    def done(self):
        """The content is complete: lay it out and show the window."""
        super().done()
        self.show()


RulesWindow = RichTextWindow   # backwards-compatible name

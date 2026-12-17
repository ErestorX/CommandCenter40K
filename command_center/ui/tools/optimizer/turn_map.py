"""The army plan's swing map: a side's two swings as one picture. Our units in a column on the left, theirs on
the right (the same places every time); an arrow from each attacker to its target, blue to shoot, orange to
charge, solid in the 1st swing, dashed in the 2nd, its width what the attack does alone; the stratagems bought
written on it. Every unit hit has a strength bar: what is expected to be left of it, then what each swing
removes (the 2nd next to what is left, in a darker shade); it also shows the stratagems its side answered with.
A unit is clicked to see why (on_select(key))."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF

from command_center.ui.charts import GRID, INK, INK_2, SLOTS, Chart
from command_center.ui.theme import C

PHASE_INK = {"shooting": SLOTS[0], "fight": SLOTS[1]}
LEGEND = [("Shoots", SLOTS[0], False), ("Charges", SLOTS[1], False), ("1st swing", INK_2, False),
          ("2nd swing", INK_2, True)]          # (name, colour, dashed)


@dataclass
class Node:
    key: str
    name: str
    sub: str = ""                               # a line under the name (value, chance to be there)
    left: float | None = None                   # the expected strength left (1 = whole; None: not hit, no bar)
    losses: list[tuple[float, str]] = field(default_factory=list)   # what each swing removes, in order, its colour
    gone: float = 0.0                           # the chance it is destroyed by the end
    badges: list[str] = field(default_factory=list)     # stratagems its side answered with
    faint: bool = False                         # not there (likely gone), or doing nothing
    mark: str | None = None                     # a colour on its edge: a unit needing attention
    tip: list[str] = field(default_factory=list)


@dataclass
class Link:
    attacker: str                               # node keys
    target: str
    phase: str                                  # "shooting" / "fight"
    alone: float                                # what it does alone (0..1): its width
    label: str = ""                             # the stratagems bought
    tip: list[str] = field(default_factory=list)
    second: bool = False                        # in the 2nd swing: dashed


class TurnMap(Chart):
    TOP, ROW, GAP, PAD = 36, 44, 6, 12          # the header; a unit's box, the space between two; the margins
    COL_MIN, COL_MAX = 170, 330                 # a column's width

    def __init__(self, on_select: Callable[[str], None] | None = None):
        super().__init__()
        self.on_select = on_select
        self.left: list[Node] = []
        self.right: list[Node] = []
        self.links: list[Link] = []
        self.forward = True                     # left attacks right (our turn); else right attacks left
        self.titles = ("Your units", "Their units")
        self.hover: str | None = None
        self.selected: str | None = None
        self.empty_text = ""

    def set_turn(self, left: list[Node], right: list[Node], links: list[Link], forward: bool, empty_text: str = ""):
        self.left, self.right, self.links, self.forward = left, right, links, forward
        self.empty_text = empty_text
        self.redraw()

    def select(self, key: str | None):
        self.selected = key
        self.surface.update()

    # ---------------------------------------------------------------- geometry
    def _col(self) -> float:
        w, _ = self.room
        return max(self.COL_MIN, min(self.COL_MAX, (w - 2 * self.PAD) * 0.3))

    def extent(self):
        w, h = self.room
        rows = max(len(self.left), len(self.right), 1)
        return max(w, 2 * self._col() + 2 * self.PAD + 120), max(h, self.TOP + rows * (self.ROW + self.GAP) + self.PAD)

    def _boxes(self) -> dict[str, QRectF]:
        w = self.surface.width()
        col = self._col()
        out = {}
        for nodes, x in ((self.left, self.PAD), (self.right, w - self.PAD - col)):
            for i, n in enumerate(nodes):
                out[n.key] = QRectF(x, self.TOP + i * (self.ROW + self.GAP), col, self.ROW)
        return out

    def node_at(self, pos: QPointF) -> Node | None:
        boxes = self._boxes()
        return next((n for n in self.left + self.right if boxes[n.key].contains(pos)), None)

    def _links_of(self, key: str) -> list[Link]:
        return [k for k in self.links if key in (k.attacker, k.target)]

    # ---------------------------------------------------------------- painting
    def paint(self, p: QPainter):
        w = self.surface.width()
        col = self._col()
        head = self.face(10, True)
        self.text(p, QRectF(self.PAD, 6, col, 20), Qt.AlignLeft | Qt.AlignVCenter, self.titles[0], INK_2, head)
        self.text(p, QRectF(w - self.PAD - col, 6, col, 20), Qt.AlignLeft | Qt.AlignVCenter, self.titles[1], INK_2,
                  head)
        self._legend(p, w / 2)
        if not self.left and not self.right:
            self.text(p, QRectF(0, self.TOP, w, 40), Qt.AlignCenter, self.empty_text, INK_2, self.face(10))
            return
        boxes = self._boxes()
        focus = self.hover or self.selected
        lit = {id(k) for k in self._links_of(focus)} if focus else None
        # arrows under the boxes: the ones of the unit under the mouse (or selected) on top, the others faded
        order = sorted(self.links, key=lambda k: lit is not None and id(k) in lit)
        slots: dict[str, list[Link]] = {}
        for k in self.links:
            slots.setdefault(k.attacker, []).append(k)
            slots.setdefault(k.target, []).append(k)
        for k in order:
            if k.attacker in boxes and k.target in boxes:
                self._arrow(p, k, boxes, slots, faded=lit is not None and id(k) not in lit)
        for n in self.left + self.right:
            self._node(p, n, boxes[n.key])

    def _legend(self, p: QPainter, cx: float):
        font = self.face(9)
        fm = QFontMetricsF(font)
        items = LEGEND
        width = sum(30 + fm.horizontalAdvance(n) + 14 for n, _, _ in items)
        x = cx - width / 2
        for name, color, dashed in items:
            pen = QPen(QColor(color), 2.5)
            if dashed:
                pen.setDashPattern([4, 2.5])
            p.setPen(pen)
            p.drawLine(QPointF(x, 16), QPointF(x + 24, 16))
            tw = fm.horizontalAdvance(name)
            self.text(p, QRectF(x + 30, 6, tw + 2, 20), Qt.AlignLeft | Qt.AlignVCenter, name, INK_2, font)
            x += 30 + tw + 14

    def _anchor(self, key: str, k: Link, boxes, slots) -> QPointF:
        """Where an arrow leaves or reaches a box: on the side facing the other column, spread along it."""
        r = boxes[key]
        mine = slots[key]
        i, n = mine.index(k), len(mine)
        y = r.top() + r.height() * (i + 1) / (n + 1)
        on_left = key in {x.key for x in self.left}
        return QPointF(r.right() if on_left else r.left(), y)

    def _arrow(self, p: QPainter, k: Link, boxes, slots, faded: bool):
        a = self._anchor(k.attacker, k, boxes, slots)
        b = self._anchor(k.target, k, boxes, slots)
        color = QColor(PHASE_INK.get(k.phase, INK_2))
        if faded:
            color.setAlphaF(0.18)
        pen = QPen(color, 1.2 + 3.3 * max(0.0, min(1.0, k.alone)))
        if k.second:
            pen.setDashPattern([4, 2.5])
        pen.setCapStyle(Qt.FlatCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        dx = (b.x() - a.x()) * 0.45
        path = QPainterPath(a)
        path.cubicTo(QPointF(a.x() + dx, a.y()), QPointF(b.x() - dx, b.y()), b)
        p.drawPath(path)
        # the head, along the curve's end
        sign = 1 if b.x() > a.x() else -1
        head = QPolygonF([b, QPointF(b.x() - sign * 9, b.y() - 4.5), QPointF(b.x() - sign * 9, b.y() + 4.5)])
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon(head)
        if k.label and not faded:
            font = self.face(8, True)
            fm = QFontMetricsF(font)
            mid = path.pointAtPercent(0.5)
            tw = fm.horizontalAdvance(k.label) + 10
            pill = QRectF(mid.x() - tw / 2, mid.y() - 9, tw, 18)
            p.setPen(QPen(QColor(C["warn"]), 1))
            p.setBrush(QColor(C["field"]))
            p.drawRoundedRect(pill, 9, 9)
            self.text(p, pill, Qt.AlignCenter, k.label, C["warn"], font)

    def _node(self, p: QPainter, n: Node, r: QRectF):
        p.save()
        if n.faint:
            p.setOpacity(0.45)
        chosen = n.key in (self.selected, self.hover)
        p.setPen(QPen(QColor(C["accent"] if n.key == self.selected else (C["muted"] if chosen else C["line"])),
                      1.5 if chosen else 1))
        p.setBrush(QColor(C["raised"]))
        p.drawRoundedRect(r, 5, 5)
        if n.mark:
            p.fillRect(QRectF(r.left() + 1, r.top() + 4, 3, r.height() - 8), QColor(n.mark))
        name_font, sub_font = self.face(9, True), self.face(8)
        inner = r.adjusted(10, 3, -8, -3)
        fm = QFontMetricsF(name_font)
        self.text(p, QRectF(inner.left(), inner.top(), inner.width(), 16), Qt.AlignLeft | Qt.AlignVCenter,
                  fm.elidedText(n.name, Qt.ElideRight, inner.width()), INK, name_font)
        sub = n.sub
        if n.badges:
            sub = "  ".join(n.badges) + ("  ·  " + sub if sub else "")
        sfm = QFontMetricsF(sub_font)
        self.text(p, QRectF(inner.left(), inner.top() + 15, inner.width(), 13), Qt.AlignLeft | Qt.AlignVCenter,
                  sfm.elidedText(sub, Qt.ElideRight, inner.width()), C["warn"] if n.badges else INK_2, sub_font)
        if n.left is not None:
            after, dead = max(0.0, min(1.0, n.left)), max(0.0, min(1.0, n.gone))
            text = f"{after:.0%} left" + (f" · gone {dead:.0%}" if dead >= 0.005 else "")
            room = inner.width() - sfm.horizontalAdvance(text) - 8          # the bar takes what the text leaves
            bar = QRectF(inner.left(), inner.bottom() - 7, max(24.0, min(room, inner.width() * 0.6)), 6)
            p.fillRect(bar, QColor(GRID))
            left = QColor(INK)
            left.setAlphaF(0.55)
            p.fillRect(QRectF(bar.left(), bar.top(), bar.width() * after, bar.height()), left)
            x = after
            for amount, color in reversed(n.losses):                        # the last swing's next to what is left
                amount = max(0.0, min(1.0 - x, amount))
                p.fillRect(QRectF(bar.left() + bar.width() * x, bar.top(), bar.width() * amount, bar.height()),
                           QColor(color))
                x += amount
            self.text(p, QRectF(bar.right() + 6, inner.bottom() - 12, inner.right() - bar.right() - 6, 14),
                      Qt.AlignLeft | Qt.AlignVCenter, text, INK_2, sub_font)
        p.restore()

    # ---------------------------------------------------------------- the mouse
    def moved(self, pos, screen_pos):
        n = self.node_at(pos)
        key = n.key if n else None
        if key != self.hover:
            self.hover = key
            self.surface.update()
        self.tip(screen_pos, n.tip if n else [])

    def pressed(self, pos, button):
        n = self.node_at(pos)
        if n and button == Qt.LeftButton:
            self.select(n.key)
            if self.on_select:
                self.on_select(n.key)

    def left(self):
        super().left()
        if self.hover:
            self.hover = None
            self.surface.update()


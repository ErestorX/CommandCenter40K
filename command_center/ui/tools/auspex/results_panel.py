"""Middle third of the Armies Auspex window: the phase and the simulation results."""
from __future__ import annotations

from typing import TYPE_CHECKING

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from command_center.config import ATTRIBUTION_SHORT as ATTRIBUTION
from command_center.ui.theme import C, font_family
from command_center.ui.widgets import Panel, Table, button, label, pct

if TYPE_CHECKING:
    from uwur.api import DuelResult

    from command_center.ui.tools.auspex.window import AuspexWindow

PHASES = (("Shooting", "shooting"), ("Fight", "fight"))


def dist_stats(probs: list[float]) -> dict:
    """Mean, standard deviation, 5th and 95th percentiles of a distribution over 0, 1, 2...; and the chance
    of at least k, for each k."""
    total = sum(probs) or 1.0
    probs = [x / total for x in probs]
    mean = sum(k * x for k, x in enumerate(probs))
    sd = math.sqrt(max(0.0, sum((k - mean) ** 2 * x for k, x in enumerate(probs))))
    cum, p5, p95 = 0.0, None, None
    for k, x in enumerate(probs):
        cum += x
        if p5 is None and cum >= 0.05:
            p5 = k
        if p95 is None and cum >= 0.95:
            p95 = k
    at_least = [sum(probs[k:]) for k in range(len(probs))]
    return {"mean": mean, "sd": sd, "p5": p5 or 0, "p95": p95 if p95 is not None else len(probs) - 1,
            "at_least": at_least, "probs": probs}


class Histogram(QWidget):
    """The chances of each outcome of a duel: a bar per number of models slain (or of wounds dealt,
    against one or two models), the chance of at least as many under it, the mean marked."""

    def __init__(self):
        super().__init__()
        self.dist: dict | None = None
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_result(self, r: "DuelResult | None") -> str:
        """Show a duel's simulated outcomes (None: nothing), and return the chart's title for them."""
        self.dist = None
        if r and r.sim:
            models = r.defender["models"] > 2
            self.dist = dist_stats(r.sim["kills_dist"] if models else r.sim["wounds_dist"])
        self.update()
        if not self.dist:
            return ""
        if r.defender["models"] > 2:
            return "Models slain: chance of exactly k (bar) and at least k (below)"
        return f"Damage dealt (of {r.defender['wounds']} wounds): chance of exactly k and at least k"

    def paintEvent(self, event):
        d, W, H = self.dist, self.width(), self.height()
        if not d or W < 50 or H < 50:
            return
        p = QPainter(self)
        probs, at_least, mean = d["probs"], d["at_least"], d["mean"]
        n = len(probs)
        pad_l, pad_r, pad_t, pad_b = 8, 8, 14, 34
        cw = (W - pad_l - pad_r) / n
        top = max(probs) or 1
        base = H - pad_b
        label_every = max(1, math.ceil(n / ((W - 16) / 28)))
        p.setFont(QFont(font_family(), 9))
        for k, prob in enumerate(probs):
            x0 = pad_l + k * cw + cw * 0.12
            x1 = pad_l + (k + 1) * cw - cw * 0.12
            h = (base - pad_t) * prob / top
            p.fillRect(QRectF(x0, base - h, x1 - x0, h), QColor(C["bar"] if prob >= 0.005 else C["bar2"]))
            if k % label_every == 0:
                cx = (x0 + x1) / 2
                p.setPen(QColor(C["ink"]))
                p.drawText(QRectF(cx - 30, base + 2, 60, 14), Qt.AlignCenter, str(k))
                if k:
                    p.setPen(QColor(C["muted"]))
                    p.drawText(QRectF(cx - 30, base + 16, 60, 14), Qt.AlignCenter, pct(at_least[k]))
        mx = pad_l + (mean + 0.5) * cw
        p.setPen(QPen(QColor(C["ink"]), 1, Qt.DashLine))
        p.drawLine(QPointF(mx, pad_t - 6), QPointF(mx, base))
        p.setPen(QColor(C["ink"]))
        p.drawText(QRectF(mx + 4, pad_t - 10, 120, 14), Qt.AlignLeft | Qt.AlignVCenter, f"mean {mean:.1f}")
        p.setPen(QColor(C["line"]))
        p.drawLine(QPointF(pad_l, base), QPointF(W - pad_r, base))


class ResultsPanel(Panel):
    def __init__(self, win: "AuspexWindow"):
        super().__init__()
        self.win = win
        col = QVBoxLayout(self)
        col.setContentsMargins(10, 10, 10, 10)
        col.setSpacing(0)

        top = QHBoxLayout()
        from command_center.ui.bridge_host import servitor_button
        top.addWidget(button("← Command Center", win.back))
        top.addWidget(servitor_button(win))
        top.addStretch(1)
        top.addWidget(button("⇄ Swap sides", win.swap))
        col.addLayout(top)
        col.addSpacing(10)

        ph = QHBoxLayout()
        ph.setSpacing(0)
        ph.addWidget(label("Phase", "h2"))
        ph.addSpacing(10)
        group = QButtonGroup(self)                          # a switch: two buttons, the chosen one pressed in
        self.phase_buttons = {}
        for text, phase in PHASES:
            b = self.phase_buttons[phase] = button(text, lambda phase=phase: win.set_phase(phase), "switch")
            b.setCheckable(True)
            b.setChecked(phase == win.phase)
            group.addButton(b)
            ph.addWidget(b)
        ph.addStretch(1)
        col.addLayout(ph)
        col.addSpacing(8)

        self.title_lbl = label("", "h2", wrap=True, align=Qt.AlignCenter)
        col.addWidget(self.title_lbl)
        col.addSpacing(8)

        cards = QHBoxLayout()
        cards.setSpacing(4)
        self.cards = {}
        for key, text in (("dmg", "Expected damage"), ("slain", "Models slain"), ("wipe", "Unit destroyed")):
            card = Panel()
            card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)      # a third each
            inner = QVBoxLayout(card)
            inner.setContentsMargins(6, 4, 6, 4)
            inner.setSpacing(0)
            inner.addWidget(label(text, "muted", align=Qt.AlignCenter))
            big = label("–", "big", align=Qt.AlignCenter)
            small = label("\n", "muted", align=Qt.AlignCenter)
            inner.addWidget(big)
            inner.addWidget(small)
            cards.addWidget(card, 1)
            self.cards[key] = (big, small)
        col.addLayout(cards)
        col.addSpacing(10)

        self.chart_title = label("", "muted")
        col.addWidget(self.chart_title)
        self.chart = Histogram()
        col.addWidget(self.chart, 1)
        col.addSpacing(6)
        self.breakdown = Table([("w", "Weapon"), ("n", "#"), ("a", "Att"), ("h", "Hits"), ("wd", "Wnds"), ("u", "Unsv"),
                                ("d", "Dmg")], [-160, 32, 46, 46, 46, 46, 46], rows=5, fixed=True, selectable=False)
        col.addWidget(self.breakdown)
        col.addSpacing(4)
        self.status = label("", "muted", wrap=True)
        col.addWidget(self.status)
        col.addWidget(label(ATTRIBUTION, "muted"))
        self.result: "DuelResult | None" = None

    def busy(self, title: str):
        self.title_lbl.setText(title)
        self.status.setText("Computing…")

    def empty(self, title: str, message: str):
        self.result = None
        self.title_lbl.setText(title)
        for big, small in self.cards.values():
            big.setText("–")
            small.setText("\n")
        self.breakdown.clear_rows()
        self.chart_title.setText(self.chart.set_result(None))
        self.status.setText(message)

    def show_result(self, title: str, r: "DuelResult", seconds: float):
        self.result = r
        sim, dfn = r.sim, r.defender
        wounds, kills = dist_stats(sim["wounds_dist"]), dist_stats(sim["kills_dist"])
        self.title_lbl.setText(title)
        self.cards["dmg"][0].setText(f"{wounds['mean']:.1f}")
        self.cards["dmg"][1].setText(f"± {wounds['sd']:.1f}  ·  90%: {wounds['p5']}–{wounds['p95']}\n"
                                     f"of {dfn['wounds']} wounds")
        self.cards["slain"][0].setText(f"{kills['mean']:.1f}")
        self.cards["slain"][1].setText(f"± {kills['sd']:.1f}  ·  90%: {kills['p5']}–{kills['p95']}\n"
                                       f"of {dfn['models']} models")
        self.cards["wipe"][0].setText(pct(sim["p_wipe"]))
        points = f"{sim.get('points_killed', 0):.0f} of {dfn['points']} pts removed" if dfn["points"] else ""
        hazard = f"hazardous: {sim['hazard_mortals']:.1f} MW to self" if sim.get("hazard_mortals") else ""
        self.cards["wipe"][1].setText(f"{points}\n{hazard}")
        self.breakdown.clear_rows()
        applied: list[str] = []
        for pool in r.pools:
            e = pool["expected"]
            item = self.breakdown.add_row((pool["weapon"], pool["count"], f"{e['attacks']:.1f}", f"{e['hits']:.1f}",
                                           f"{e['wounds']:.1f}", f"{e['unsaved']:.1f}", f"{e['total']:.1f}"))
            if pool["applied"]:
                item.setToolTip(0, "Rules applied: " + ", ".join(pool["applied"]))
            applied += [a for a in pool["applied"] if a not in applied]
        rules = ", ".join(applied) or "none"
        self.status.setText(f"{sim['trials']:,} simulated attacks in {seconds:.2f}s  ·  rules applied: {rules}")
        self.chart_title.setText(self.chart.set_result(r))

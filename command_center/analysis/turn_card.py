"""The army plan in a player's words (command_center.analysis.planner's report):

- the plan in a sentence: who shoots what, who charges what, what to watch out for;
- the turn card: each swing as numbered orders, the shooting first, then the charges, a target's attackers
  together; the stratagems and their CP; what the opponent may answer with; the units with nothing to do.

Made from Plan.report alone, so that the Optimizer's results, its text copy and the Servitor's bridge say the
same thing."""
from __future__ import annotations

from dataclasses import dataclass, field

from command_center.analysis.plan import FIGHT, SHOOTING, THEIRS, YOURS

GOOD = 0.5                  # destroyed this often: a unit at risk (planner.GOOD)
NAMED = 3                   # targets named per phase in the sentence, the others counted
WATCH = 2                   # units of yours at risk named in the sentence
VERB = {SHOOTING: "Shoot", FIGHT: "Charge"}


@dataclass
class Order:
    """One line of the card: a unit's attack."""
    n: int
    unit: str
    phase: str                  # SHOOTING, FIGHT
    target: str
    strats: list[str]
    cp: int
    alone: float                # what it does alone (the plan's score: share removed and chance destroyed)
    test: str                   # the test it comes from ("Fight · Charged")


@dataclass
class Strike:
    """A target and what the swing's orders on it do together."""
    target: str
    phase: str
    orders: list[Order]
    share: float                # the swing removes this much of it
    p: float                    # and destroys it this often
    answers: list[str] = field(default_factory=list)    # the opponent's stratagems against it


@dataclass
class SwingCard:
    k: int                      # 0: the 1st swing, 1: the 2nd
    strikes: list[Strike]
    idle: list[str]             # units with nothing to do in it
    cp: int
    enemy_cp: int

    @property
    def orders(self) -> list[Order]:
        return [o for s in self.strikes for o in s.orders]


@dataclass
class Danger:
    """A unit of yours their swings destroy GOOD of the time, and by whom (their 1st swing's main attacker)."""
    unit: str
    p: float
    by: str | None


@dataclass
class TurnCard:
    swings: list[SwingCard]
    removed: float              # share of their army your swings remove
    lost: float                 # share of yours their swings remove
    dangers: list[Danger]
    gaps: list[str]             # their units none of yours deals with


def _share(rep: dict) -> float:
    whole = sum(u["value"] for u in rep["targets"])
    return rep["removed"] / whole if whole else 0.0


def swing_card(part: dict, k: int, attackers: list[str], values: dict[str, float]) -> SwingCard:
    """One swing (Planner._part) as orders: the shooting first, then the fight; in a phase the most valuable
    target first, its attackers the strongest first."""
    by_target: dict[tuple[str, str], list[dict]] = {}
    for a in part["attacks"]:
        by_target.setdefault((a["phase"], a["target"]), []).append(a)
    keys = sorted(by_target, key=lambda pt: (pt[0] != SHOOTING, -values.get(pt[1], 0.0), pt[1]))
    strikes, n = [], 0
    for phase, target in keys:
        orders = []
        for a in sorted(by_target[phase, target], key=lambda a: -a["alone"]):
            n += 1
            orders.append(Order(n, a["attacker"], phase, target, list(a["strats"]), a["cp"], a["alone"], a["test"]))
        res = part["results"].get(target, {"share": 0.0, "p": 0.0})
        answers = [", ".join(x["strats"]) + (f" (against {x['against']} only)" if x.get("against") else "")
                   for x in part["answers"] if x["target"] == target and x["phase"] == phase and x["strats"]]
        strikes.append(Strike(target, phase, orders, res["share"], res["p"], answers))
    acting = {a["attacker"] for a in part["attacks"]}
    return SwingCard(k, strikes, [u for u in attackers if u not in acting], part["cp"], part["enemy_cp"])


def turn_card(report: dict) -> TurnCard:
    """The plan's card, from Plan.report."""
    y, t = report[YOURS], report[THEIRS]
    values = {u["unit"]: u["value"] for u in y["targets"]}
    attackers = [a["unit"] for a in sorted(y["attackers"], key=lambda a: -a["value"])]
    swings = [swing_card(part, k, attackers, values) for k, part in enumerate(y["swings"])]
    first = t["swings"][0]["attacks"] if t["swings"] else []
    dangers = []
    for u in sorted((u for u in t["targets"] if u["p"] >= GOOD), key=lambda u: (-u["p"], -u["value"])):
        on = [a for a in first if a["target"] == u["unit"]]
        dangers.append(Danger(u["unit"], u["p"], max(on, key=lambda a: a["alone"])["attacker"] if on else None))
    gaps = [u["unit"] for u in sorted(y["targets"], key=lambda u: -u["value"]) if u["status"] == "Unanswered"]
    return TurnCard(swings, _share(y), _share(t), dangers, gaps)


def _names(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _some(items: list[str]) -> list[str]:
    """At most NAMED of them, the others counted."""
    return items if len(items) <= NAMED else items[:NAMED] + [f"{len(items) - NAMED} more"]


def sentence(card: TurnCard, name=lambda unit, side: unit, whole: bool = True) -> str:
    """The plan in a few sentences: the 1st swing's orders by phase, then (whole) what both sides remove and
    what to watch out for. `name(unit, side)` writes a unit's name ("mine", "his"): a link, in the window."""
    out = []
    first = card.swings[0] if card.swings else None
    phrases = []
    for phase in (SHOOTING, FIGHT):
        strikes = [s for s in (first.strikes if first else []) if s.phase == phase]
        named = [f"{name(s.target, 'his')} with {_names(_some([name(o.unit, 'mine') for o in s.orders]))}"
                 for s in strikes[:NAMED]]
        if named:
            more = f" ({len(strikes) - NAMED} more on the card)" if len(strikes) > NAMED else ""
            phrases.append(f"{VERB[phase].lower()} {'; '.join(named)}{more}")
    if phrases:
        out.append("Your plan: " + ", then ".join(phrases) + ".")
    else:
        out.append("Your plan: no attack worth making.")
    if not whole:
        return " ".join(out)
    out.append(f"You remove {card.removed:.0%} of their army, they remove {card.lost:.0%} of yours.")
    watch = [f"their {name(d.by, 'his')} destroys your {name(d.unit, 'mine')} {d.p:.0%} of the time" if d.by else
             f"your {name(d.unit, 'mine')} is destroyed {d.p:.0%} of the time" for d in card.dangers[:WATCH]]
    if card.gaps:
        watch.append(f"nothing of yours deals with their {_names([name(g, 'his') for g in card.gaps[:2]])}")
    if watch:
        out.append("Watch out: " + "; ".join(watch) + ".")
    return " ".join(out)


def order_text(o: Order) -> str:
    strats = f" — {', '.join(o.strats)} ({o.cp} CP)" if o.strats else ""
    return f"{o.n}. {VERB[o.phase]} {o.target} with {o.unit}{strats}"


def as_text(card: TurnCard, title: str = "") -> str:
    """The card as plain text: to copy, print or read out (the Servitor's bridge sends it)."""
    lines = [title, ""] if title else []
    lines += [sentence(card), ""]
    for sw in card.swings:
        lines.append(("1st swing" if sw.k == 0 else "2nd swing, at what the 1st left")
                     + f" — {sw.cp} CP" + (f", they answer with {sw.enemy_cp} CP" if sw.enemy_cp else ""))
        for s in sw.strikes:
            for o in s.orders:
                lines.append("  " + order_text(o))
            lines.append(f"     → removes {s.share:.0%} of {s.target}, destroys it {s.p:.0%}"
                         + (f"; they may answer with {'; '.join(s.answers)}" if s.answers else ""))
        if not sw.strikes:
            lines.append("  Nothing worth attacking.")
        if sw.idle:
            lines.append(f"  Nothing to do: {', '.join(sw.idle)}")
        lines.append("")
    if card.dangers:
        lines.append("Watch out")
        lines += [f"  {d.unit}: destroyed {d.p:.0%}" + (f", mostly by {d.by}" if d.by else "") for d in card.dangers]
    return "\n".join(lines).rstrip() + "\n"

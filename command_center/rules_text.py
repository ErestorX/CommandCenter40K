"""UWUr's names and texts as the windows show them: flags and option labels in words, weapon abilities,
rules text as HTML."""
from __future__ import annotations

import re
from html import escape

PREFIXES = ("attacker.", "target.", "defender.", "shooting.")


def humanize(name: str) -> str:
    """A flag or an option label in words: "attacker.remained_stationary" -> "Remained stationary",
    "attacker.doctrine.devastator" -> "Doctrine: devastator", "moved_over_3in" -> 'Moved over 3"'."""
    for p in PREFIXES:
        if name.startswith(p):
            name = name[len(p):]
            break
    name = re.sub(r"(\d+)in\b", r'\1"', name)
    words = name.replace(".", ": ").replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def flag_side(name: str) -> str:
    """Whose panel offers a flag: "defender" for the target's states, else "attacker"."""
    return "defender" if name.startswith(("target.", "defender.")) else "attacker"


LENT = re.compile(r"^(.*) \(([^()]*)\)$")       # a rule a supporting unit lends: "Purge and Cleanse (Immolator)"


def lent_by(rule: str) -> str | None:
    """The unit lending a rule ("Immolator", "Immolator 2" for a second one of that name), None if not lent."""
    m = LENT.match(rule)
    return m.group(2) if m else None


def offers_flag(role: str, flag: str, tested_by=(), helpers=()) -> bool:
    """Does a side offer a flag: the target's states the defender, the others the attacker (flag_side); but a
    flag that only rules lent by supporting units test goes with the side they support (helpers: the names of
    the units supporting this side): a mark the attacker's Immolator leaves on its target is the attacker's."""
    lenders = [lent_by(r) for r in tested_by]
    if lenders and all(lenders):
        return any(u in helpers or re.sub(r" \d+$", "", u) in helpers for u in lenders)
    return flag_side(flag) == role


def ability_label(a) -> str:
    """A weapon ability as the datasheets write it: "Anti-MONSTER 4+", "Sustained Hits 1"."""
    from uwur.abilities import OtherWeaponAbility
    from uwur.dsl import ability_text
    if isinstance(a, OtherWeaponAbility):
        return a.text
    try:
        return ability_text(a)
    except (KeyError, AttributeError):
        return type(a).__name__


HEADING = re.compile(r"^[^a-z]*[A-Z][^a-z]*$")               # "ASSAULT DOCTRINE", "SHOCK DISEMBARK MOVE 18.07"
LABEL = re.compile(r"^([A-Z][A-Z0-9 /'’-]{1,30}):\s+(.+)$")    # "EFFECT: Set up as...", "WHILE MOVING: ..."


def _line_html(line: str) -> str:
    """A line of a rule: an all-capitals one is a heading (class "rule-head"), a "LABEL: text" one has its
    label in bold."""
    if HEADING.match(line) and len(line) <= 60:
        return f'<p class="rule-head">{escape(line)}</p>'
    m = LABEL.match(line)
    if m:
        return f"<p><b>{escape(m.group(1))}:</b> {escape(m.group(2))}</p>"
    return f"<p>{escape(line)}</p>"


def text_html(text: str) -> str:
    """A rule's plain text (paragraphs, "- " bullet lines) as HTML: headings and labels set apart."""
    out, items = [], []

    def close():
        if items:
            out.append("<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>")
            items.clear()

    for para in re.split(r"\n\s*\n", (text or "").strip()):
        for line in para.splitlines():
            line = line.strip()
            if line.startswith(("- ", "• ", "* ")):
                items.append(escape(line[2:].strip()))
            elif line:
                close()
                out.append(_line_html(line))
        close()
    return "".join(out)


FIDELITY_NOTE = {"partial": "Simulated in part", "none": "Not simulated"}
# what a rule does outside attacks, as UWUr encodes it (its Action modifiers' kinds: uwur.effects.ACTIONS), in words
ACTIONS = {"move": "movement", "charge": "charges", "reserves": "reserves and arriving", "transport": "transports",
           "shoot": "shooting out of turn", "fight": "fighting out of turn", "mortal_wounds": "mortal wounds",
           "heal": "healing and returning models", "battle_shock": "Battle-shock", "objective": "objective control",
           "cp": "Command points", "visibility": "visibility", "cannot": "restrictions", "deploy": "deployment",
           "roll": "a roll", "rule": "a rule outside attacks", "other": "something the engine has no kind for"}


def actions_of(rule) -> list[str]:
    """What a rule does outside attacks, in words, in the order it is encoded (UWUr's Action modifiers:
    `rule.effects[i].modifiers`, each `.action` a kind)."""
    kinds = dict.fromkeys(m.action for e in getattr(rule, "effects", None) or ()
                          for m in getattr(e, "modifiers", None) or () if getattr(m, "action", None))
    return [ACTIONS.get(k, k.replace("_", " ")) for k in kinds]


def simulation_note(rule) -> str:
    """How far the simulation applies a rule, and what else it does: "Not simulated (it acts on: healing and
    returning models)"; "" for a rule simulated in full that does nothing else."""
    note, acts = FIDELITY_NOTE.get(getattr(rule, "fidelity", "full"), ""), actions_of(rule)
    if acts:
        what = "it acts on: " + ", ".join(acts)
        return f"{note} ({what})" if note else f"Simulated in full; outside attacks {what}"
    return note


TIP_CHARS = 900                 # a rule's text in a tooltip, at most (the rules windows have it all)


def rule_tooltip(rule, source: str = "") -> str:
    """A UWUr rule (or stratagem) as a tooltip's part: its name and where it comes from, a stratagem's cost
    and timing, its text, and how far the simulation applies it (HTML: see tooltip)."""
    head = f"<b>{escape(rule.name)}</b>"
    meta = [source] if source and source != rule.name else []
    if hasattr(rule, "cp"):                             # a stratagem
        meta = [f"{rule.cp} CP", rule.category or "", *meta]
    if getattr(rule, "usage", None):
        meta.append(rule.usage)
    parts = [head + (f" <i>({escape(' · '.join(m for m in meta if m))})</i>" if any(meta) else "")]
    for key, value in (("When", getattr(rule, "when", "")), ("Target", getattr(rule, "target", ""))):
        if value:
            parts.append(f"<b>{key}:</b> {escape(value)}")
    text = (rule.text or "").strip()
    if len(text) > TIP_CHARS:
        text = text[:TIP_CHARS].rsplit(" ", 1)[0] + " …"
    if text:
        parts.append(text_html(text))
    note = simulation_note(rule)
    if note:
        parts.append(f"<i>{escape(note)}.</i>")
    return "<br>".join(parts)


def tooltip(*parts: str) -> str:
    """Parts of a tooltip, one under the other, as rich text (so Qt wraps it)."""
    return "<qt>" + "<hr>".join(p for p in parts if p) + "</qt>"

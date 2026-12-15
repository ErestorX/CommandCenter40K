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


def text_html(text: str) -> str:
    """A rule's plain text (paragraphs, "- " bullet lines) as HTML."""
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
                out.append(f"<p>{escape(line)}</p>")
        close()
    return "".join(out)


# Extra effects (uwur.api.Side.extra_effects, in UWUr's DSL) a side is offered ready-made: buffs from outside
# the list, or a "what if". Anything else can be written in the DSL (UWUr's docs/encoding.md).
EXTRA_PRESETS = {
    "attacker": [("+1 to hit", "off: hit+1"), ("+1 to wound", "off: wound+1"),
                 ("Re-roll hit rolls of 1", "off: reroll hit ones"), ("Re-roll failed hits", "off: reroll hit failed"),
                 ("Re-roll wound rolls of 1", "off: reroll wound ones"),
                 ("Re-roll failed wounds", "off: reroll wound failed"),
                 ("Critical hits on 5+", "off: crit hit 5"), ("[LETHAL HITS]", "off: grant [Lethal Hits]"),
                 ("[SUSTAINED HITS 1]", "off: grant [Sustained Hits 1]"),
                 ("[DEVASTATING WOUNDS]", "off: grant [Devastating Wounds]"),
                 ("[IGNORES COVER]", "off: grant [Ignores Cover]"), ("+1 Attack", "off: A add 1"),
                 ("+1 Strength", "off: S add 1"), ("+1 AP", "off: AP improve 1"), ("+1 Damage", "off: D add 1")],
    "defender": [("-1 to be hit", "def: hit-1"), ("-1 to be wounded", "def: wound-1"), ("+1 to saves", "def: save+1"),
                 ("Worsen AP by 1", "def: AP worsen 1"), ("-1 Damage", "def: D worsen 1"),
                 ("4+ invulnerable save", "self: InSv best 4"), ("Feel No Pain 6+", "self: core Feel No Pain 6+"),
                 ("Feel No Pain 5+", "self: core Feel No Pain 5+"), ("+1 Toughness", "self: T add 1")],
}
_EXTRA_NAMES = {effect: name for presets in EXTRA_PRESETS.values() for name, effect in presets}


def extra_label(effect: str) -> str:
    """An extra effect in words: a preset's name, else its DSL."""
    return _EXTRA_NAMES.get(effect, effect)


REROLLS = {"hit", "wound", "save", "damage", "charge", "advance", "leadership", "attacks", "hazard", "psychic"}


def extra_problem(effect: str) -> str:
    """Why UWUr can't use an extra effect ("" if it can). The DSL's parser takes any word for a roll or a
    characteristic: a misspelt one would do nothing, so they are checked here."""
    from uwur import dsl
    from uwur.effects import ROLLS, STATS, Characteristic, Reroll, RollModifier
    try:
        effects = dsl.parse(effect)
    except Exception as e:  # noqa: BLE001 - the DSL's own message, shown to the user
        return str(e) or type(e).__name__
    mods = [m for e in effects for m in e.modifiers]
    if not mods:
        return "nothing to apply: write a modifier after the colon (off: hit+1)"
    for m in mods:
        if isinstance(m, RollModifier) and m.roll not in ROLLS:
            return f"unknown roll {m.roll!r} (one of {', '.join(sorted(ROLLS))})"
        if isinstance(m, Reroll) and m.roll not in REROLLS:
            return f"unknown roll {m.roll!r} (one of {', '.join(sorted(REROLLS))})"
        if isinstance(m, Characteristic) and m.stat not in STATS:
            return f"unknown characteristic {m.stat!r} (one of {', '.join(sorted(STATS))})"
    return ""


FIDELITY_NOTE = {"partial": "Simulated in part", "none": "Not simulated"}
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
    note = FIDELITY_NOTE.get(getattr(rule, "fidelity", "full"))
    if note:
        parts.append(f"<i>{note}.</i>")
    return "<br>".join(parts)


def tooltip(*parts: str) -> str:
    """Parts of a tooltip, one under the other, as rich text (so Qt wraps it)."""
    return "<qt>" + "<hr>".join(p for p in parts if p) + "</qt>"

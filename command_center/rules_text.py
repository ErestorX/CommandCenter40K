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

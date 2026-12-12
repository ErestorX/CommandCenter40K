"""Small text helpers shared by the data, deployment and UI layers."""
from __future__ import annotations

import html
import re


def norm(s: str) -> str:
    """Loose name key for matching: lowercase, letters/digits only, curly quotes folded."""
    s = html.unescape(s or "").lower().replace("’", "'")
    return re.sub(r"[^a-z0-9]", "", s)


def words(s: str) -> list[str]:
    """Name -> its words, as norm() spells them; "w/" read as "with" ("Veteran w/ Bolt Rifle")."""
    s = html.unescape(s or "").lower().replace("’", "").replace("'", "")
    return re.findall(r"[a-z0-9]+", re.sub(r"\bw/", "with ", s))


def clean_glyphs(s: str) -> str:
    """Characters some fonts can't draw -> plain equivalents."""
    return (s or "").replace("‑", "-").replace("­", "").replace(" ", " ").replace(" ", " ")

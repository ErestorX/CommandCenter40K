"""Shared test fixtures, bundled in tests/fixtures: a tiny Wahapedia-format dataset and NewRecruit lists
(text exports, and lists as the app saves them from a NewRecruit link)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from command_center.data.wahapedia import Wahapedia

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_DATA = FIXTURES / "wahapedia"
FIXTURE_LIST = FIXTURES / "lists" / "SpaceMarines.txt"
FIXTURE_ARMY = FIXTURES / "lists" / "SpaceMarines.json"     # lists from NewRecruit links, for UWUr
FIXTURE_ENEMY = FIXTURES / "lists" / "Orks.json"


@lru_cache(maxsize=1)
def fixture_wd() -> Wahapedia:
    return Wahapedia(FIXTURE_DATA)

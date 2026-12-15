"""Shared test fixtures, bundled in tests/fixtures: lists as the app saves them from a NewRecruit link, a saved
mission deck page (wahapedia/) and layout data (rapidingress/)."""
from __future__ import annotations

from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_ARMY = FIXTURES / "lists" / "SpaceMarines.json"     # TestMarines: Priority Assets
FIXTURE_ENEMY = FIXTURES / "lists" / "Orks.json"            # DemOrks: Take and Hold

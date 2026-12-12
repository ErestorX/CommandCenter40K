"""Army lists as the app keeps them: one JSON file per list, made from a NewRecruit share link.

    army = add_from_link(ctx.engine, "https://www.newrecruit.eu/app/list/AwCnh", "My list", lists_dir)
    army = load_list(path)                    # offline: what the link gave when it was added
    army.spec                                 # the uwur.api.ArmyList, for the engine
    army.side(0)                              # its first unit as a side of a matchup

A file holds the link and the ArmyList UWUr made of it, so a list loads the same way every time and
without a connection; fetching it again is a choice (refetch).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from uwur.api import ArmyList, Side, UnitSpec

from command_center.lists.library import clean_name, name_problem

SUFFIX = ".json"
FORMAT = 1             # of the file; a file of a later format is refused rather than misread


@dataclass
class SavedList:
    """A list of the lists folder: its file, the link it came from and UWUr's ArmyList."""
    path: Path
    spec: ArmyList
    source: str = ""                   # the NewRecruit share link ("" for a list built by hand)
    labels: list[str] = field(default_factory=list)     # one per unit, unique ("Boyz #2")

    def __post_init__(self):
        if not self.labels:
            self.labels = unit_labels(self.spec.units)

    @property
    def name(self) -> str:
        return self.path.stem

    @property
    def title(self) -> str:
        """The list's name in NewRecruit, else its file's."""
        return self.spec.name or self.name

    @property
    def force_disposition(self) -> str:
        return self.spec.force_disposition

    @property
    def units(self) -> list[UnitSpec]:
        return self.spec.units

    def side(self, unit: int, **kw) -> Side:
        return self.spec.side(unit, **kw)


def faction_name(engine, army: SavedList) -> str:
    """The name of a list's faction ("Space Marines"), from UWUr; its folder if UWUr hasn't it."""
    try:
        return engine.faction(army.spec.view).name
    except ValueError:
        return army.spec.view


def unit_labels(units: list[UnitSpec]) -> list[str]:
    """Display names, told apart when several units share one: "Boyz #1", "Boyz #2"."""
    names = [u.name for u in units]
    seen: dict[str, int] = {}
    out = []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        out.append(f"{n} #{seen[n]}" if names.count(n) > 1 else n)
    return out


def load_list(path: str | Path) -> SavedList:
    """A list file. ValueError when it isn't one the app can read."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"{path.name} can't be read: {e}") from None
    if not isinstance(data, dict) or "army" not in data:
        raise ValueError(f"{path.name} is not an army list of this app")
    if int(data.get("format", 1)) > FORMAT:
        raise ValueError(f"{path.name} was saved by a newer version of the app")
    return SavedList(path, ArmyList.from_dict(data["army"]), data.get("source", ""))


def save_list(army: ArmyList, path: Path, source: str = "") -> SavedList:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"format": FORMAT, "source": source, "army": army.to_dict()}
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return SavedList(path, army, source)


def link_problem(link: str) -> str | None:
    """What is wrong with a pasted link before fetching it (None: nothing)."""
    from uwur.importers.newrecruit import share_key
    if not link.strip():
        return "Paste the list's NewRecruit link first."
    try:
        share_key(link)
    except ValueError:
        return "This isn't a NewRecruit list link (https://www.newrecruit.eu/app/list/...)."
    return None


def add_from_link(engine, link: str, name: str, lists_dir: Path) -> SavedList:
    """Fetch a shared NewRecruit list and save it as <lists_dir>/<name>.json. ValueError when the name
    or the link is wrong, or the list can't be read (deleted, private, a faction UWUr doesn't have);
    OSError when NewRecruit can't be reached."""
    problem = name_problem(name, lists_dir, SUFFIX) or link_problem(link)
    if problem:
        raise ValueError(problem)
    army = engine.load_newrecruit(link)
    if not army.units:
        raise ValueError("No unit found in this list.")
    return save_list(army, Path(lists_dir) / f"{clean_name(name, SUFFIX)}{SUFFIX}", link.strip())


def refetch(engine, saved: SavedList) -> SavedList:
    """The list fetched again from its link (after it was changed in NewRecruit), saved over its file."""
    if not saved.source:
        raise ValueError(f"{saved.name} has no NewRecruit link to fetch it from")
    return save_list(engine.load_newrecruit(saved.source), saved.path, saved.source)

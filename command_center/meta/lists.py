"""Tournament lists and their records, kept per faction view (UWUr's: "space_marines_c0", "orks"...)."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from command_center import config


@dataclass
class EventList:
    """A list played at an event, and how it did there."""
    detachments: list[str]                  # one or several (11th edition: as many as its Detachment Points allow)
    units: dict[str, int]                   # datasheet name -> copies in the list
    wins: int = 0
    losses: int = 0
    draws: int = 0
    disposition: str = ""                   # its Force Disposition ("" when the list doesn't say)
    points: int = 0
    event: str = ""
    player: str = ""
    date: str = ""                          # as the user wrote it (ISO preferred)
    text: str = ""                          # the list as pasted ("": a result whose list wasn't published)
    source: str = ""                        # where it was imported from (command_center.meta.sources); "": pasted
    url: str = ""                           # its event's page
    title: str = ""                         # the list's own name, when it has one
    id: int = 0                             # its result in the meta database (command_center.meta.db)

    @property
    def detachment(self) -> str:
        """Its detachments as one name: "Court of the Phoenician + Spectacle of Slaughter"."""
        return " + ".join(self.detachments)

    @property
    def has_list(self) -> bool:
        """Whether its units are known (a list), not only its result."""
        return bool(self.units)

    @property
    def games(self) -> int:
        return self.wins + self.losses + self.draws

    @property
    def score(self) -> float:
        """Its wins, a draw counting half."""
        return self.wins + self.draws / 2

    @property
    def record(self) -> str:
        return f"{self.wins}-{self.losses}-{self.draws}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "EventList":
        known = {f.name for f in fields(cls)}
        out = cls(**{k: v for k, v in d.items() if k in known})
        out.units = {str(k): int(v) for k, v in (out.units or {}).items()}
        out.detachments = [str(d) for d in out.detachments or []]
        return out


def _file_name(view: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", view) + ".json"


class MetaStore:
    """The tournament lists pasted for each faction view before the meta database (command_center.meta.db), one
    JSON file per view: what the database takes in when it is created."""

    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder) if folder else config.USER_DATA_DIR / "meta"
        self._lists: dict[str, list[EventList]] = {}

    def lists(self, view: str) -> list[EventList]:
        if view not in self._lists:
            try:
                raw = json.loads((self.folder / _file_name(view)).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = []
            self._lists[view] = [EventList.from_dict(d) for d in raw if isinstance(d, dict)] \
                if isinstance(raw, list) else []
        return self._lists[view]

    def add(self, view: str, entry: EventList) -> None:
        self.lists(view).append(entry)
        self.save(view)

    def remove(self, view: str, index: int) -> None:
        del self.lists(view)[index]
        self.save(view)

    def save(self, view: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        data = [e.to_dict() for e in self.lists(view)]
        (self.folder / _file_name(view)).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n",
                                                    encoding="utf-8")


@dataclass
class Catalogue:
    """The names a faction view's lists are read against."""
    name: str                               # the faction's name, as tournament sites write it
    datasheets: list[str] = field(default_factory=list)
    detachments: list[str] = field(default_factory=list)
    dispositions: list[str] = field(default_factory=list)
    dp: dict[str, int] = field(default_factory=dict)            # a detachment's Detachment Points


def catalogue(engine, view: str, dispositions=()) -> Catalogue:
    """A UWUr faction view's names; dispositions: the Force Dispositions (the missions' or the
    detachments' own when none is given)."""
    faction = engine.faction(view)
    dets = [d.name for d in faction.detachments]
    disp = list(dispositions) or sorted({x for d in faction.detachments for x in d.force_dispositions})
    return Catalogue(faction.name, [ds.name for ds in faction.datasheets], dets, disp,
                     {d.name: d.dp for d in faction.detachments})

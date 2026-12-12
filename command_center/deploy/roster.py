"""An army as it stands on the table: one row per unit of the list, with the Leaders and Support
characters the list attaches to it, each with the footprint of all its bases. From UWUr's units."""
from __future__ import annotations

from dataclasses import dataclass, field

from command_center.analysis.army_plans import units_of
from command_center.deploy.bases import Base, Footprint, parse_base, unit_footprint


@dataclass
class RosterRow:
    key: str                      # stable id within the army ("u3": the row of the list's 4th unit)
    units: list[str]              # the names its unit is made of ("Captain", "Company Heroes"), as army plans name them
    name: str
    models: int
    points: int
    footprint: Footprint
    move: float = 0.0             # inches: the slowest model's Move (a unit moves at its slowest)
    ranges: list[float] = field(default_factory=list)   # distinct ranged weapon ranges, inches, shortest first
    bases: list[tuple[Base, int]] = field(default_factory=list)     # (base, count) of every model: its footprint in another formation
    characters: list[bool] = field(default_factory=list)            # for each line of bases: a character's (the last models to go)


def unit_bases(built) -> list[tuple[Base, int, bool]]:
    """(base, count, character) for each model type of a built UWUr unit (uwur.api.BuiltSide), from its
    datasheets' base sizes."""
    sizes = {(ds.name, mt.name): mt.base for ds in built.datasheets for mt in ds.models}
    lines: dict[tuple[str, str], list] = {}
    for m in built.unit.models:
        kind = m.name.split("#")[0]
        key = (m.component, kind)
        if key in lines:
            lines[key][1] += 1
        else:
            lines[key] = [parse_base(sizes.get(key, ""), m.stat("W") or 1), 1, m.is_character]
    return [tuple(v) for v in lines.values()]


def roster(army, engine) -> list[RosterRow]:
    """army: a list of command_center.lists.store; engine: UWUr's. A unit UWUr can't build is left out."""
    rows = []
    for i, name in enumerate(army.labels):
        try:
            built = engine.build(army.side(i), army.spec.selections)
        except ValueError:
            continue
        lines = unit_bases(built)
        bases = [(b, n) for b, n, _ in lines]
        moves = [m.stat("M") or 0 for m in built.unit.models]
        moving = [m for m in moves if m > 0]
        ranges = sorted({float(p.range) for m in built.unit.models for w in m.weapons for p in w.profiles
                         if not p.is_melee and p.range})
        rows.append(RosterRow(f"u{i}", units_of(name), name, len(built.unit.models), built.points,
                              unit_footprint(bases), float(min(moving)) if moving else 0.0, ranges, bases,
                              [c for _, _, c in lines]))
    return rows

"""Split units: a list with some of its units split in two in the Declare Battle Formations step, by a rule of
their own (Combat Squads, Let Loose the Wolves) or by a TRANSPORT of the list (a Venom splits one Kabalite
Warriors unit). UWUr finds the options and makes the split list; this keeps the choice and the list file.

    options = split_options(engine, army)              # [SplitOption(unit, rule, transport, parts)]
    choices = {0: "Venom", 3: "Combat Squads"}         # unit index (in the list as saved) -> rule
    shown = split_list(engine, army, choices)          # a SavedList: "Kabalite Warriors (1/2)", "(2/2)"...

Nothing is split unless chosen; a choice UWUr no longer offers (the list was fetched again) is dropped."""
from __future__ import annotations

from collections import Counter

from command_center.lists.store import SavedList

Choices = dict[int, str]                    # unit index in the list as saved -> the rule that splits it


def split_options(engine, army: SavedList) -> list:
    """What UWUr offers to split in the list (uwur.api.SplitOption), [] when it can't tell."""
    try:
        return engine.split_options(army.spec)
    except ValueError:
        return []


def transports(army: SavedList) -> Counter:
    """How many of each datasheet the list has (a transport splits as many units as the list has of it)."""
    return Counter(u.datasheet for u in army.units)


def valid(engine, army: SavedList, choices: Choices) -> Choices:
    """The choices UWUr still offers for this list."""
    offered = {(o.unit, o.rule) for o in split_options(engine, army)}
    return {i: rule for i, rule in choices.items() if (i, rule) in offered}


def split_problem(engine, army: SavedList, choices: Choices) -> str | None:
    """Why these choices can't be made together (more units split by a transport than the list has of it)."""
    try:
        engine.split(army.spec, choices)
    except ValueError as e:
        return str(e)
    return None


def split_list(engine, army: SavedList, choices: Choices) -> SavedList:
    """The list as the windows show it: its chosen units split in two (the same file, link and name). With
    no choice, or choices that can't be made, the list itself."""
    choices = valid(engine, army, choices)
    if not choices:
        return army
    try:
        spec = engine.split(army.spec, choices)
    except ValueError:
        return army
    return SavedList(army.path, spec, army.source)


def to_json(choices: Choices) -> dict[str, str]:
    return {str(i): rule for i, rule in sorted(choices.items())}


def from_json(data) -> Choices:
    try:
        return {int(i): str(rule) for i, rule in (data or {}).items()}
    except (AttributeError, TypeError, ValueError):
        return {}

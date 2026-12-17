"""Per-unit test plans for the Engagement Optimizer, saved to user_data/test_plans.json.

A plan says whether a unit takes part, which of its weapons fire, and its tests. A test is a selection
among what UWUr offers the unit in its matchups (uwur.api.SituationOptions, shown by
command_center.ui.options): the units of its list supporting it, board states, optional rules used, rule
choices, stratagems; and for an attacker the distance to its target and the phases the test runs in. What a test selects that a phase doesn't offer is left out of the test in that
phase.

Unticking a unit deletes its tests; ticking it again starts from a single test with nothing selected.
Tests saved before UWUr (packages of hand-picked modifiers) can't be read, and are dropped.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

from command_center import config
from command_center.rules_text import humanize, offers_flag

ATTACKER, DEFENDER = "attacker", "defender"
SHOOTING, FIGHT = "shooting", "fight"
PHASES = (SHOOTING, FIGHT)
PHASE_LABEL = {SHOOTING: "Shooting", FIGHT: "Fight"}
NOTHING = "Nothing selected"
CHARGED = "attacker.charged"             # board states the army plan weighs by their likelihood
IN_COVER = "target.in_cover"
YOURS, THEIRS = "yours", "theirs"           # the two swings: your units into his, his into yours


@dataclass
class TestPackage:
    flags: list[str] = field(default_factory=list)         # board states: "attacker.charged", "target.in_cover"
    rules: list[str] = field(default_factory=list)         # optional rules used
    stratagems: list[str] = field(default_factory=list)
    choices: dict[str, str | list[str]] = field(default_factory=dict)     # rule -> option(s) chosen
    distance: float | None = None                          # attacker: inches to the target (None: in range)
    phases: list[str] = field(default_factory=list)        # attacker: phases it runs in; defender: unused
    support: list[str] = field(default_factory=list)       # labels of the list's units lending it their rules

    def key(self) -> tuple:
        """What the test does, whatever the order it was ticked in (the phases aside)."""
        return (tuple(sorted(self.flags)), tuple(sorted(self.rules)), tuple(sorted(self.stratagems)),
                tuple(sorted((k, tuple(v) if isinstance(v, list) else v) for k, v in self.choices.items())),
                self.distance, tuple(sorted(self.support)))

    def same_as(self, other: "TestPackage") -> bool:
        return self.key() == other.key() and set(self.phases) == set(other.phases)

    @property
    def empty(self) -> bool:
        return not any(self.key())

    def label(self) -> str:
        """"with Incursor Squad, Remained stationary, Command Re-Roll, Combat Doctrines: devastator,
        at 12"" """
        parts = [f"with {u}" for u in self.support]
        parts += [humanize(f) for f in self.flags] + [humanize(r) if r == r.lower() else r for r in self.rules]
        parts += self.stratagems
        for rule, v in self.choices.items():
            parts.append(f"{rule}: {', '.join(humanize(x) for x in (v if isinstance(v, list) else [v]))}")
        if self.distance is not None:
            parts.append(f'at {self.distance:g}"')
        return ", ".join(parts) or NOTHING

    def without(self, stratagems: bool = False, flags: tuple[str, ...] = ()) -> "TestPackage":
        """The same test without its stratagems and / or some board states: its floor (what the unit does with
        no CP spent) and its twin with a state that didn't happen (not charged, not in cover)."""
        return replace(self, stratagems=[] if stratagems else list(self.stratagems),
                       flags=[f for f in self.flags if f not in flags])

    def within(self, offered: set[str]) -> "TestPackage":
        """The test without what `offered` (offered_keys of a phase) doesn't have."""
        return replace(self, support=[u for u in self.support if f"support:{u}" in offered],
                       flags=[f for f in self.flags if f"flag:{f}" in offered],
                       rules=[r for r in self.rules if f"rule:{r}" in offered],
                       stratagems=[s for s in self.stratagems if f"strat:{s}" in offered],
                       choices={k: v for k, v in self.choices.items() if f"choice:{k}" in offered})

    @classmethod
    def from_dict(cls, d: dict) -> "TestPackage":
        if "mods" in d:
            raise ValueError("a test of modifiers, from before UWUr")
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


def offered_keys(opts, role: str, support=(), helpers=()) -> set[str]:
    """What a side is offered in a matchup (uwur.api.SituationOptions), and the labels of the units that can
    support it, as test keys: "flag:…", "rule:…", "strat:…", "choice:…", "support:…". helpers: the names of
    the units supporting it in opts (the states only their rules test are its own: rules_text.offers_flag)."""
    if opts is None:
        return set()
    return ({f"flag:{f}" for f, tested in opts.flags.items() if offers_flag(role, f, tested, helpers)}
            | {f"support:{u}" for u in support}
            | {f"rule:{r}" for r in opts.optional.get(role, [])}
            | {f"strat:{s}" for s in opts.stratagems.get(role, [])}
            | {f"choice:{c}" for c in opts.choices.get(role, {})})


def baseline_package(role: str) -> TestPackage:
    return TestPackage(phases=list(PHASES) if role == ATTACKER else [])


HIDDEN_FLAGS = {"attacker.engaged"}         # set by the distance (Engagement), never a test's own tick


def preset_tests(opts, role: str) -> list[TestPackage]:
    """The Engagement Optimizer's presets for a unit, from what UWUr offers it (uwur SituationOptions, both
    phases merged): nothing selected, then each board state, optional rule and stratagem of its side alone.
    A test keeps, in each phase, only what that phase offers: an attacker's run in both. Rule choices are
    left out: each would need its options picked."""
    if opts is None:
        return [baseline_package(role)]
    phases = list(PHASES) if role == ATTACKER else []
    flags = [f for f, tested in opts.flags.items() if f not in HIDDEN_FLAGS and offers_flag(role, f, tested)]
    out = [baseline_package(role)]
    out += [TestPackage(flags=[f], phases=phases) for f in flags]
    out += [TestPackage(rules=[r], phases=phases) for r in opts.optional.get(role, [])]
    out += [TestPackage(stratagems=[s], phases=phases) for s in opts.stratagems.get(role, [])]
    return out


@dataclass
class UnitPlan:
    included: bool = False
    tests: list[TestPackage] = field(default_factory=list)
    weapons: dict[str, bool] = field(default_factory=dict)   # "phase|weapon|profile" -> fires (over the default)

    def set_included(self, on: bool, role: str) -> None:
        """Ticking starts with a test with nothing selected; unticking deletes every test."""
        self.included = on
        if not on:
            self.tests.clear()
        elif not self.tests:
            self.tests.append(baseline_package(role))

    def add_test(self, pkg: TestPackage) -> bool:
        """False if the same test is already there."""
        if any(t.same_as(pkg) for t in self.tests):
            return False
        self.tests.append(pkg)
        return True

    @classmethod
    def from_dict(cls, d: dict) -> "UnitPlan":
        tests = []
        for t in d.get("tests", []):
            try:
                pkg = TestPackage.from_dict(t)
            except (TypeError, ValueError):
                continue                     # a test this version can't read
            if not any(pkg.same_as(x) for x in tests):      # what it had besides may no longer be read
                tests.append(pkg)
        weapons = {k: v for k, v in (d.get("weapons") or {}).items() if k.count("|") == 2}
        return cls(bool(d.get("included")), tests, weapons)


class PlanStore:
    """Plans keyed by list file, role and unit label; saved as JSON."""

    SPLITS = "__splits__"           # the file's entry for the units split: {"<list file>|<role>": {index: rule}}

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else config.USER_DATA_DIR / "test_plans.json"
        self._plans: dict[str, UnitPlan] = {}
        self._splits: dict[str, dict[str, str]] = {}
        self._load()

    def splits(self, army, role: str) -> dict[int, str]:
        """The units of a list (as saved) the user split for this side: index -> rule."""
        from command_center.lists.split import from_json
        return from_json(self._splits.get(f"{army.path.name}|{role}"))

    def set_splits(self, army, role: str, choices: dict[int, str]) -> None:
        from command_center.lists.split import to_json
        key = f"{army.path.name}|{role}"
        if choices:
            self._splits[key] = to_json(choices)
        else:
            self._splits.pop(key, None)

    @staticmethod
    def key(army, role: str, label: str) -> str:
        """army: a list of command_center.lists.store; label: one of army.labels."""
        return f"{army.path.name}|{role}|{label}"

    def get(self, army, role: str, label: str) -> UnitPlan:
        k = self.key(army, role, label)
        if k not in self._plans:
            self._plans[k] = UnitPlan()
        return self._plans[k]

    def of_list(self, list_name: str) -> list[str]:
        """The keys of what is saved for a list file (by its name): a plan per side and unit."""
        return [k for k in self._plans if k.split("|")[0] == list_name]

    def forget(self, list_name: str) -> int:
        """Drop what is saved for a list file (its splits too), and save. How many plans went."""
        gone = self.of_list(list_name)
        for k in gone:
            del self._plans[k]
        splits = [k for k in self._splits if k.split("|")[0] == list_name]
        for k in splits:
            del self._splits[k]
        if gone or splits:
            self.save()
        return len(gone)

    def _load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        splits = raw.pop(self.SPLITS, None)
        if isinstance(splits, dict):
            self._splits = {k: v for k, v in splits.items() if isinstance(v, dict)}
        for k, d in raw.items():
            try:
                p = UnitPlan.from_dict(d)
            except (TypeError, AttributeError):
                continue            # unreadable entry: ignore it
            if p.included and not p.tests:       # its tests were of a kind this version can't read
                p.set_included(True, k.split("|")[1])
            self._plans[k] = p

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {k: asdict(p) for k, p in self._plans.items()}
        if self._splits:
            data[self.SPLITS] = self._splits
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(self.path)


# -----------------------------------------------------------------------------
# plan -> engine inputs
# -----------------------------------------------------------------------------
def weapon_key(phase: str, weapon: str, profile: str) -> str:
    return f"{phase}|{weapon}|{profile}"


def weapon_on(plan: UnitPlan, phase: str, choice, profile: str) -> bool:
    """Does this profile of a weapon (uwur WeaponChoice) fire in the phase? What UWUr fires by default (one
    profile of several), unless the plan says otherwise. A Hunter profile (04.01.03) is not a choice: UWUr
    uses it against the units it can target. One a plan saved as firing (before UWUr told them apart) fires
    the weapon with its default profile."""
    if profile in choice.hunter:
        return False
    if any(plan.weapons.get(weapon_key(phase, choice.name, h)) for h in choice.hunter):
        return profile == (choice.default or choice.choices()[0])
    return plan.weapons.get(weapon_key(phase, choice.name, profile), profile == choice.default)


def alternatives_hint(choice) -> str:
    """A melee weapon a model must choose between others to fight with (uwur WeaponChoice.alternatives): which.
    "" if none."""
    alts = getattr(choice, "alternatives", None) or []
    return (f"One of {', '.join([choice.name, *alts])} fights (one melee weapon per model). Ticked together, UWUr "
            "picks the better against each target; tick one to choose it.") if alts else ""


def hunter_hint(choice) -> str:
    """What a weapon (uwur WeaponChoice) does against the units its Hunter profiles can target ("" if none)."""
    return "\n".join(f"Hunter: {p} against {kw} units (UWUr picks it from the target)"
                     for p, kw in choice.hunter.items())


def type_picked(choices, picked) -> tuple[set[str], set[str]]:
    """24.07: each model (not MONSTER/VEHICLE) shoots its [CLOSE-QUARTERS] weapons or its other ranged
    weapons. Ticking a ranged weapon (uwur WeaponChoice) selects its type for every model, as
    uwur.api.select_type: (the names of the weapons to turn on, those to turn off). Nothing for a melee
    weapon, or a unit with one type only."""
    ranged = [w for w in choices if not w.melee]
    if picked.melee or len({w.close_quarters for w in ranged}) < 2:
        return set(), set()
    on = {w.name for w in ranged if w.close_quarters == picked.close_quarters}
    return on, {w.name for w in ranged} - on


def active_weapons(choices, plan: UnitPlan, phase: str) -> list[str]:
    """The weapons that fire, as uwur.api's duel takes them ("Weapon:Profile"), one profile per weapon (never
    a Hunter one: "Melta Rifle", and UWUr uses its Hunter profile against MONSTER/VEHICLE units)."""
    out = []
    for w in choices:
        prof = next((p for p in w.choices() if weapon_on(plan, phase, w, p)), None)
        if prof:
            out.append(w.arg(prof))
    return out


def test_count(role: str, plan: UnitPlan) -> int:
    if role == DEFENDER:
        return len(plan.tests)
    return sum(len(t.phases) for t in plan.tests)

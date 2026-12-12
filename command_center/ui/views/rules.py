"""Rules windows shared by tools, from UWUr: army/detachment rules with stratagem cards, and unit abilities.
Each is built, shown and returned; `parent` is the window it is opened from."""
from __future__ import annotations

from command_center.config import ATTRIBUTION_SHORT
from command_center.rules_text import text_html
from command_center.ui.richtext import RichTextWindow

FIDELITY = {"partial": "simulated in part", "none": "not simulated"}


def _rule(w: RichTextWindow, rule, meta: str = "") -> None:
    """A UWUr rule: its name, how far the simulation applies it, its text."""
    how = FIDELITY.get(getattr(rule, "fidelity", "full"), "")
    w.h3(rule.name, "  ·  ".join(x for x in (meta, how) if x))
    if rule.text:
        w.html(text_html(rule.text))


def _card(st) -> dict:
    """A UWUr stratagem as RichTextWindow.cards draws it."""
    when = "".join(f"<b>{k}:</b> {v}<br>" for k, v in (("WHEN", st.when), ("TARGET", st.target),
                                                        ("RESTRICTIONS", st.restrictions)) if v)
    turn = {"your": "Your turn", "opponent": "Opponent's turn"}.get(st.turn, "Either player's turn")
    return {"name": st.name, "cp_cost": st.cp, "type": st.category,
            "description": when + text_html(st.text) + (f"<i>{FIDELITY[st.fidelity]}</i>" if st.fidelity in FIDELITY else ""),
            "turn": turn, "phase": ", ".join(p.title() for p in st.phases)}


def show_list_rules(parent, engine, army) -> RichTextWindow:
    """army: a list of command_center.lists.store. Its army rules, its detachments (rules, enhancements,
    stratagems) and the core stratagems."""
    faction = engine.faction(army.spec.view)
    w = RichTextWindow(parent, f"{faction.name} — army & detachment rules", width=1120)
    w.h1(faction.name)
    w.meta("  ·  ".join(x for x in (army.name, f"{army.spec.points} pts" if army.spec.points else "",
                                    ", ".join(army.spec.detachments)) if x))
    used = {n for spec in army.units for part in [spec, *spec.attached]
            for n in _sheet(engine, army.spec.view, part.datasheet, "army_rules")}
    rules = [r for r in faction.army_rules if r.name in used] or faction.army_rules
    w.h2("Army rules")
    if not rules:
        w.meta("No army rule for this faction.")
    for r in rules:
        _rule(w, r)
    given = {part.enhancement for spec in army.units for part in [spec, *spec.attached] if part.enhancement}
    for d in (d for d in faction.detachments if d.name in army.spec.detachments):
        w.h2(f"Detachment: {d.name}")
        w.meta("  ·  ".join(x for x in (f"{d.dp} DP", ", ".join(d.force_dispositions)) if x))
        for r in d.rules:
            _rule(w, r)
        if d.enhancements:
            w.h3("Enhancements")
            for e in d.enhancements:
                _rule(w, e, f"{e.points} pts" + ("  ← in this list" if e.name in given else ""))
        if d.stratagems:
            w.h3("Stratagems")
            w.cards([_card(s) for s in d.stratagems])
    w.h2("Core stratagems")
    w.cards([_card(s) for s in engine.core_stratagems()])
    w.gap()
    w.meta(ATTRIBUTION_SHORT)
    w.done()
    return w


def _sheet(engine, view: str, name: str, attr: str):
    try:
        return getattr(engine.datasheet(view, name), attr)
    except ValueError:
        return []


def show_unit_rules(parent, engine, side, name: str = "") -> RichTextWindow:
    """side: a uwur.api.Side. Every datasheet of the unit (bodyguard first, then who is attached): its
    models, abilities and keywords; the enhancements given; the wargear abilities its models carry."""
    from uwur.dsl import core_text
    built = engine.build(side, side.selections)
    name = name or side.unit.name
    w = RichTextWindow(parent, f"{name} — abilities", width=700)
    w.h1(name)
    carried = {r.name for m in built.unit.models for r in m.rules}
    specs = [side.unit, *side.unit.attached]            # in the order of built.datasheets
    for i, ds in enumerate(built.datasheets):
        role = next((a.role for a in ds.attachments), "") if i else ""
        w.h2(ds.name + (f"  ({role.title()})" if role else ""))
        for mt in ds.models:
            p = mt.profile
            inv = f"  {p.InSv}++" if p.InSv else ""
            w.meta(f"{mt.name}:  M {p.M}\"   T {p.T}   Sv {p.Sv}+{inv}   W {p.W}   Ld {p.Ld}+   OC {p.OC}")
        if ds.core_abilities:
            w.line("Core:", ", ".join(core_text(c) for c in ds.core_abilities))
        if ds.army_rules:
            w.line("Faction:", ", ".join(ds.army_rules))
        for r in ds.abilities:
            _rule(w, r)
        for r in ds.wargear_abilities:
            if r.name in carried:
                _rule(w, r, "Wargear")
        for e in (e for e in built.enhancements if i < len(specs) and e.name == specs[i].enhancement):
            _rule(w, e, "Enhancement")
        w.line("Keywords:", ", ".join([*ds.keywords, *ds.faction_keywords]), keywords=True)
    if built.notes:
        w.h3("Notes")
        w.meta("; ".join(built.notes))
    w.gap()
    w.meta(ATTRIBUTION_SHORT)
    w.done()
    return w

"""Rules windows shared by tools, from UWUr: army/detachment rules with stratagem cards, and unit abilities.
Each is built, shown and returned; `parent` is the window it is opened from. The write_* functions put
a faction's army rules, a detachment or a datasheet in any RichTextView (the Faction Review's panes)."""
from __future__ import annotations

import re
from html import escape

from command_center.config import ATTRIBUTION_SHORT
from command_center.rules_text import ability_label, simulation_note, text_html
from command_center.ui.richtext import CARD, RichTextView, RichTextWindow, banner_html, bar_html, box_html, grid
from command_center.ui.theme import C

FIDELITY = {"partial": "simulated in part", "none": "not simulated"}


def _rule(w: RichTextView, rule, meta: str = "") -> None:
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
            "description": when + text_html(st.text) + (f"<i>{escape(note)}</i>" if (note := simulation_note(st)) else ""),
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
    w.bar("Army rules")
    if not rules:
        w.meta("No army rule for this faction.")
    w.boxes([_box(r) for r in rules])
    given = {part.enhancement for spec in army.units for part in [spec, *spec.attached] if part.enhancement}
    for d in (d for d in faction.detachments if d.name in army.spec.detachments):
        write_detachment(w, d, given)
    w.bar("Core stratagems")
    w.cards([_card(s) for s in engine.core_stratagems()])
    w.gap()
    w.meta(ATTRIBUTION_SHORT)
    w.done()
    return w


def _box(rule, tag: str = "", sub: str = "") -> dict:
    """A UWUr rule as RichTextView.boxes draws it: its name, `tag` on its right, then how far the
    simulation applies it, `sub` and its text."""
    how = FIDELITY.get(getattr(rule, "fidelity", "full"), "")
    return {"name": rule.name, "tag": tag, "sub": "  ·  ".join(x for x in (sub, how) if x),
            "body": text_html(rule.text) if rule.text else ""}


def write_detachment(w: RichTextView, d, given=()) -> None:
    """A UWUr detachment: its banner (Detachment Points, Force Dispositions, book), its rules and
    enhancements in boxes, two a row (`given`: the enhancements a list gives, marked), its stratagems."""
    w.banner(d.name, "  ·  ".join(x for x in (f"{d.dp} DP", ", ".join(d.force_dispositions), d.book) if x))
    if d.flavour:
        w.html(f"<i>{text_html(d.flavour)}</i>")
    if d.rules:
        w.bar("Detachment rule" + ("s" if len(d.rules) > 1 else ""))
        w.boxes([_box(r) for r in d.rules])
    if d.enhancements:
        w.bar("Enhancements")
        w.boxes([_box(e, f"{e.points} pts", "  ·  ".join(x for x in (e.eligibility, "in this list" if e.name in given
                                                                     else "") if x)) for e in d.enhancements])
    if d.stratagems:
        w.bar("Stratagems")
        w.cards([_card(s) for s in d.stratagems])


def write_army_rules(w: RichTextView, faction) -> None:
    """The faction's army rules, in boxes two a row."""
    w.banner(faction.name, f"{len(faction.detachments)} detachments  ·  {len(faction.datasheets)} datasheets")
    w.bar("Army rules")
    if not faction.army_rules:
        w.meta("No army rule for this faction.")
    w.boxes([_box(r) for r in faction.army_rules])


# ---------------- a datasheet, laid out as Wahapedia's ----------------
CHARACTERISTICS = ("M", "T", "SV", "W", "LD", "OC")
LINE = C["line"]


def _value(v, suffix: str = "") -> str:
    return "–" if v is None else f"{v}{suffix}"


def _characteristics(profile) -> list[tuple[str, str]]:
    p = profile
    out = list(zip(CHARACTERISTICS, (_value(p.M, '"'), str(p.T), _value(p.Sv, "+"), str(p.W), _value(p.Ld, "+"),
                                     _value(p.OC))))
    if p.InSv:
        out.append(("INV", f"{p.InSv}+"))
    return out


def _profiles_html(ds) -> str:
    """The characteristics boxes, one line per profile its models share, their names (base size) on the right."""
    lines: dict[tuple, list] = {}
    for mt in ds.models:
        lines.setdefault(tuple(_characteristics(mt.profile)), []).append(mt)
    out = []
    for chars, models in lines.items():
        cells = "".join(
            f'<td align="center" width="58"><span class="char-label">{name}</span>'
            f'<table width="52" cellspacing="0" cellpadding="4" style="border: 1px solid {LINE};"><tr>'
            f'<td align="center" bgcolor="{C["field"]}"><span class="char">{escape(value)}</span></td></tr></table></td>'
            for name, value in chars)
        bases = {mt.base for mt in models if mt.base}
        base = f' <span class="char-label">({escape(", ".join(sorted(bases)))})</span>' if bases else ""
        out.append(f'<table cellspacing="4" cellpadding="0"><tr>{cells}<td width="12"></td><td valign="middle">'
                   f'<b>{escape(", ".join(mt.name for mt in models))}</b>{base}</td></tr></table>')
    return "".join(out)


def _weapons_html(weapons, melee: bool) -> str:
    """Wahapedia's weapons table: a heading bar, then each profile's name with its abilities, and its numbers."""
    heads = ("RANGE", "A", "WS" if melee else "BS", "S", "AP", "D")
    head = (f'<td bgcolor="{CARD["head"]}"><span class="bar">{"MELEE" if melee else "RANGED"} WEAPONS</span></td>'
            + "".join(f'<td bgcolor="{CARD["head"]}" align="center" width="{64 if h == "RANGE" else 40}">'
                      f'<span class="bar">{h}</span></td>' for h in heads))
    rows = []
    for i, p in enumerate(p for wp in weapons for p in wp.profiles if p.is_melee == melee):
        labels = [ability_label(a) for a in p.abilities]
        wab = f' <span class="wab">[{escape(", ".join(labels).upper())}]</span>' if labels else ""
        values = ("Melee" if p.range is None else f'{p.range}"', p.A, f"{p.skill}+" if p.skill else "N/A",
                  "–" if p.S is None else p.S, p.AP, p.D)
        back = C["field"] if i % 2 else C["grid"]
        rows.append(f'<tr><td bgcolor="{back}"><b>{escape(p.name)}</b>{wab}</td>'
                    + "".join(f'<td bgcolor="{back}" align="center">{escape(str(v))}</td>' for v in values) + "</tr>")
    return f'<table width="100%" cellspacing="0" cellpadding="5"><tr>{head}</tr>{"".join(rows)}</table>'


def _ability_html(rule, tag: str = "") -> str:
    """"Name: text", the name in bold, as Wahapedia writes an ability (`tag`: a note after the name)."""
    how = FIDELITY.get(getattr(rule, "fidelity", "full"), "")
    note = "  ·  ".join(x for x in (tag, how) if x)
    name = f"<b>{escape(rule.name)}:</b>" + (f' <span class="char-label">{escape(note)}</span>' if note else "")
    body = text_html(rule.text) if rule.text else ""
    return body.replace("<p>", f"<p>{name} ", 1) if body.startswith("<p>") else f"<p>{name}</p>{body}"


def _column(sections: list[tuple[str, str]]) -> str:
    """Sections, each a heading bar and its HTML, one above the other."""
    return "".join((bar_html(title) if title else "")
                   + f'<table width="100%" cellspacing="0" cellpadding="6"><tr><td>{body}</td></tr></table>'
                   for title, body in sections if body)


CHOICE = re.compile(r"\s+[-–]\s+(?=\d)")                       # " - 1 Chainsword - 1 Power Fist"


def _option_html(option: str) -> str:
    """A wargear option; the choices it lists ("...one of the following: - 1 Chainsword - 1 Power Fist")
    under it."""
    first, *choices = CHOICE.split(option)
    sub = "<ul>" + "".join(f"<li>{escape(c.strip())}</li>" for c in choices) + "</ul>" if choices else ""
    return f"<li>{escape(first.strip())}{sub}</li>"


def datasheet_html(ds, faction=None) -> str:
    """A UWUr datasheet laid out as Wahapedia's: its banner, its characteristics, then two columns (weapons
    and wargear options | army rules, abilities, composition, costs), its keywords, and the units that can
    lead or support it (from the other datasheets of `faction`, when given)."""
    from uwur.dsl import core_text
    left = [("", "".join(_weapons_html(ds.weapons, melee) for melee in (False, True)
                         if any(p.is_melee == melee for wp in ds.weapons for p in wp.profiles)))]
    if ds.wargear_options:
        left.append(("Wargear options", "<ul>" + "".join(_option_html(o) for o in ds.wargear_options) + "</ul>"))
    abilities = []
    if ds.core_abilities:
        abilities.append(f"<p><b>CORE:</b> {escape(', '.join(core_text(c) for c in ds.core_abilities))}</p>")
    if ds.army_rules:
        abilities.append(f"<p><b>FACTION:</b> {escape(', '.join(ds.army_rules))}</p>")
    abilities += [_ability_html(r) for r in ds.abilities]
    right = [("Abilities", "".join(abilities)),
             ("Wargear abilities", "".join(_ability_html(r) for r in ds.wargear_abilities))]
    if ds.composition:
        comp = "".join(f"<li>{c.min if c.min == c.max else f'{c.min}-{c.max}'} {escape(c.model)}</li>" for c in ds.composition)
        kits = {tuple(c.wargear) for c in ds.composition}
        if len(kits) == 1 and ds.composition[0].wargear:              # Wahapedia's "Every model is equipped with"
            who = "This model" if sum(c.max for c in ds.composition) == 1 else "Every model"
            gear = [f"<p><b>{who}</b> is equipped with: {escape('; '.join(ds.composition[0].wargear))}.</p>"]
        else:
            gear = [f"<p><b>{escape(c.model)}</b> is equipped with: {escape('; '.join(c.wargear))}.</p>"
                    for c in ds.composition if c.wargear]
        right.append(("Unit composition", f"<ul>{comp}</ul>{''.join(gear)}"))
    if ds.points:
        rows = "".join(f'<tr><td>{escape(f"per {pc.item}" if pc.item else f"{pc.models} model" + ("s" if pc.models != 1 else ""))}'
                       f'{escape(f"  ({pc.tier})" if pc.tier else "")}</td><td align="right"><b>{pc.points}</b></td></tr>'
                       for pc in ds.points)
        right.append(("Unit costs", f'<table width="100%" cellspacing="0" cellpadding="2">{rows}</table>'))
    if ds.transport:
        right.append(("Transport", f"<p>{escape(ds.transport)}</p>"))
    border = f'style="border: 1px solid {LINE};"'
    columns = (f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top: 6px;"><tr>'
               f'<td width="56%" valign="top" {border}>{_column(left)}</td><td width="10"></td>'
               f'<td width="44%" valign="top" {border}>{_column(right)}</td></tr></table>')
    keywords = (f'<table width="100%" cellspacing="0" cellpadding="6" style="margin-top: 6px;"><tr>'
                f'<td width="56%" bgcolor="{CARD["legend"]}"><span class="kw"><b>KEYWORDS:</b> '
                f'{escape(", ".join(ds.keywords))}</span></td><td width="10"></td>'
                f'<td width="44%" bgcolor="{CARD["legend"]}"><span class="kw"><b>FACTION KEYWORDS:</b> '
                f'{escape(", ".join(ds.faction_keywords))}</span></td></tr></table>')
    tail = []
    for a in ds.attachments:
        tail.append(box_html({"name": "Leader" if a.role == "leader" else "Support",
                              "body": f"<p>This unit can {'lead' if a.role == 'leader' else 'support'}: "
                                      f"<b>{escape(', '.join(a.units))}</b></p>"}))
    for role, title in (("leader", "Led by"), ("support", "Supported by")):
        by = sorted(o.name for o in (faction.datasheets if faction else [])
                    if any(a.role == role and ds.name in a.units for a in o.attachments))
        if by:
            tail.append(box_html({"name": title, "body": f"<p>This unit can be {title.lower()}: <b>{escape(', '.join(by))}</b></p>"}))
    meta = "  ·  ".join(x for x in (ds.book, "Legends" if ds.legends else "") if x)
    return (banner_html(ds.name, meta) + _profiles_html(ds) + columns + keywords + grid(tail, 2))


def write_datasheet(w: RichTextView, ds, faction=None) -> None:
    """A UWUr datasheet laid out as Wahapedia's (datasheet_html)."""
    w.raw(datasheet_html(ds, faction))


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

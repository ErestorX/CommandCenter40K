# Migration to UWUr (branch `uwur_engine`)

UWUr (`..\UWUr`, package `uwur`) becomes the basis of every rules reference and every
mathhammer in the app: its database (datasheets, detachments, enhancements, stratagems, with
their rules encoded) and its engine (`uwur.api.Engine`: duel, matrix, allocate, options). The
app keeps what UWUr doesn't do: missions, layouts, deployment, scoring, and its windows.

## Decisions

- **Lists come from NewRecruit share links.** The Add dialog takes a link
  (`https://www.newrecruit.eu/app/list/XXXX`); `Engine.load_newrecruit` reads it and the list is
  saved as `lists/<name>.json`: the link and the `uwur.api.ArmyList` it gave, so it loads
  offline and the same way every time (re-fetching is a choice). The `.txt` text exports are no
  longer read: lists added before must be added again from their link.
- **UWUr's options replace the hand-ticked modifiers.** What a matchup offers is what
  `Engine.options` says matters for it: board-state flags (charged, in cover, stationary...),
  each side's optional rules and rule choices, and the stratagems that change the attack. Buffs
  from units outside the two (auras of a third unit, a psychic power) are not offered.
- UWUr is changed where the app needs something it lacks, in UWUr (force disposition of a list
  so far), with its tests.

## Phases

1. **Foundation.** `uwur` installed (`pip install -e ..\UWUr`), `ctx.engine`, the new list
   files (`command_center/lists/store.py`): add from a link, load, delete; the demonstration
   lists as UWUr lists.
2. **Launcher and Armies Auspex** on the new lists: `engine.duel` (expected values and
   simulation), `engine.options` for the toggles, `engine.weapons` for the weapons (firing order
   kept), `Conditions.allocation` for the defender's order.
3. **Engagement Optimizer**: a unit's "tests" become UWUr situations (flags, optional rules,
   choices, stratagems); the sweep runs `engine.duel`; the army plan from its results (or
   `engine.allocate`). Saved tests of the old kind can't be carried over.
4. **Field Holomap and deployment**: models, bases and Movement from UWUr's datasheets; the
   plan's targets from phase 3.
5. **Rules views** from UWUr: `engine.rules(side)` (abilities, army and detachment rules,
   enhancements, with their source), detachments, stratagems.
6. **Clean-up**: Wahapedia's unit tables, `command_center/core` (engine, modifiers, models,
   keywords), list linking and the text parser go; `fetch` keeps the missions. README.

## Open points

- **Release builds** install `requirements.txt` on GitHub's machines, which can't see `..\UWUr`:
  UWUr needs a remote (a GitHub repository, pinned by tag in `requirements.txt`) before the
  branch can be released.
- Saved work (tests, army plans, games) names units by the old lists' labels: what can be kept
  is decided tool by tool.

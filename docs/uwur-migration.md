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
  from other units of the list come from UWUr too (supporting units, since UWUr 9443657). Every
  effect comes from a rule or a stratagem of the lists: no hand-made buffs.
- UWUr is changed where the app needs something it lacks, in UWUr, with its tests: the list's
  force disposition; each attack pool's expected values and the wounds-lost distribution in a
  duel's result; ranged attacks beyond their (modified) Range are not made.

## Phases

1. **Foundation.** `uwur` installed (`pip install -e ..\UWUr`), `ctx.engine`, the new list
   files (`command_center/lists/store.py`): add from a link, load, delete; the demonstration
   lists as UWUr lists.
2. **Launcher and Armies Auspex** on the new lists (done): the Add dialog takes a share link and
   fetches it on a worker thread; the Auspex runs `engine.duel` (simulated outcomes, each weapon's
   expected values, the rules applied), offers what `engine.options` says matters (board states on
   the side they belong to, optional rules, rule choices, stratagems) and the distance, fires the
   weapons of `engine.weapons` in the order the user sets, and lets the defender order its model
   types (`Conditions.allocation`). The Optimizer and the Holomap are off in the launcher until
   their phase.
   - A unit fights as the list attaches it (Leader and Support from NewRecruit): no other Leader
     can be tried in its place, and [PRECISION] attacks go where UWUr sends them (no choice).
   - 20,000 trials per duel, as before (UWUr's NumPy simulation, since: a fraction of a second).
3. **Engagement Optimizer** (done): a unit's tests are saved selections among what UWUr offers
   it against the other list's units (board states, optional rules, rule choices, stratagems;
   for an attacker the distance and the phases), made with the Auspex's options widget
   (`command_center/ui/options.py`); in each phase a test keeps only what that phase offers. The
   sweep runs `engine.duel` in worker processes (an engine each) and gives the same records as
   before, so the results window, the rankings and the army plan are unchanged. Saved tests of
   the old kind are dropped (their unit starts again from one test with nothing selected), and
   so are their weapon choices; the demonstration's saved work is made again by
   `scripts/demo_user_data.py`.
4. **Field Holomap and deployment** (done): the roster (`command_center/deploy/roster.py`) has a
   row per unit of the list, with the characters the list attaches to it, built by UWUr: its
   models, bases (from UWUr's datasheets), slowest Move, ranged weapons' ranges and points. Its
   rows name their units as the army plans do, so the plan's arrows follow. Games saved for the
   `.txt` lists stay with those lists. Every tool is on UWUr: the launcher's "not migrated yet"
   switch is gone.
5. **Rules views** (done, with phase 6): the eye buttons' windows are UWUr's
   (`command_center/ui/views/rules.py`): the army rules a list's units use, its detachments
   (rules, enhancements, stratagems), the core stratagems, and a unit's datasheets (models, core
   and faction abilities, abilities, the wargear abilities its models carry, its enhancements,
   keywords), each rule saying whether the simulation applies it in full, in part or not.
6. **Clean-up** (done): the app's engine (`command_center/core`), Wahapedia's unit tables and
   rules book, the text-list parser and its linking, and the `show` / `fight` commands are gone.
   `fetch` downloads the missions and the layouts only (into `mission_data/`, formerly
   `wahapedia_data/`, which `fetch.tidy()` moves there without the old army data); the app
   starts without them, and without a connection. The packaged app carries UWUr and its
   database. READMEs, screenshots (`scripts/readme_screenshots.py`) and credits are UWUr's.

## Since

- **UWUr is installed from GitHub** (`uwur @ git+https://github.com/ErestorX/UWUr.git@<commit>` in
  requirements.txt, pinned to the commit the app is tested with), with the app's changes in it. Its database is published **encrypted**: the
  app's users bring the key (the key window at start-up, `command_center/uwur_key.py`), and the
  release workflow has it as the secret `UWUR_KEY` (tests, starting the built app). The packaged
  app carries the encrypted database as published (`--collect-data uwur`); a local build of it
  opens the key window without a key and the launcher with one.
- UWUr's simulation is NumPy now: the Auspex and the Optimizer have their 20,000 trials back.
- Back from `main`: the Precision target and the order of CHARACTER types in the Auspex's
  allocation (UWUr has them). A list is fetched again from its link (the launcher's **Update**).
- Asked of UWUr, not patched here (`docs/requests-command-center.md` in UWUr): effects from units
  that aren't in the duel (auras, buffs from other units of the list; ad-hoc effects), and
  allocation / Precision by individual model, with which models survive.
- UWUr 9443657 (Wahapedia 2.9.0) did what was asked of it: units of the list lend a duel their
  rules (`Side.support`, `Engine.support_options`), ad-hoc effects (`Side.extra_effects`), and
  allocation / Precision by model with each model's chance to survive. The Auspex and the
  Optimizer's tests offer the supporting units UWUr suggests as tick boxes, and (the Auspex) the
  defender's models one by one. UWUr's ad-hoc effects are not used: every effect comes from a
  rule or a stratagem of the lists.

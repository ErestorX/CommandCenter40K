# Command Center 40K - technical notes

How the app is built and how its tools work in detail. For what the app does and how to use
it, see the [README at the root](../README.md). Paths below are from the root of the project.

## Running, data, tests

```bash
pip install -r requirements.txt        # numpy, PySide6 (Qt) for the windows, and UWUr from GitHub
python main.py                          # the app (run_app.bat: the same with .venv, errors -> run_log.txt)
python -m command_center                # the same
```

Rules: UWUr (the `uwur` package, installed from https://github.com/ErestorX/UWUr by
requirements.txt) is the basis of every rules reference and every mathhammer: its database (datasheets, detachments,
enhancements, stratagems, with their rules encoded) and its engine (`uwur.api.Engine`: duel,
options, weapons, build). The app holds one engine for its windows (`ctx.engine`) and another for
the work it does on other threads (`ctx.sim_engine`, one computation at a time under
`ctx.sim_lock`: a simulation changes the units it runs on while it goes). How the app came to
it: `docs/uwur-migration.md`. UWUr's own documentation: its `docs/api.md`.

UWUr's database is published encrypted (`uwur/_db.enc`) and opens with a key, which the app's
users bring (`command_center/uwur_key.py`): UWUr finds one by itself in `$UWUR_KEY`, the file named
by `$UWUR_KEY_FILE` or `~/uwur.key`; failing that, the app hands it the key the user pasted once
in the key window (`ui/keydialog.py`, at start-up while the database doesn't open), kept in
`user_data/uwur.key`. Once opened, the database stays decrypted in UWUr's cache folder
(`$UWUR_CACHE`, else `~/.cache/uwur`) until UWUr's database changes. Tests that open it need the
key too; the release workflow has it as the repository's secret `UWUR_KEY`.

Data: `command_center.data.fetch.update()` downloads the mission deck page (Wahapedia) and
Rapid Ingress's layouts into `mission_data/<edition>/` (missions/, manifest.json), only what
changed. At start-up the app first runs `fetch.tidy()`: an earlier version's `wahapedia_data/`
gives its missions, layouts and manifest to `mission_data/`, and Wahapedia's army data (an
edition's raw/, json/, archive/, README.txt; bsdata/) and the manifest's entries about it go.
Then it runs the update (`command_center/ui/updater.py`) when the manifest's `checked_at` is
more than 24 hours old or there is no data, with one attempt and 20 seconds per
request; a failure leaves everything as it is and the app starts with what is on disk (the
mission tools have nothing to show without it; the others don't need it). From the command line
(three attempts, 60 seconds):

```bash
python -m command_center fetch                  # what the app does at start-up
python -m command_center fetch --force          # download and rebuild even if unchanged
python -m command_center fetch --from-dir DIR   # from files saved by hand
python -m command_center fetch --rebuild-json   # rebuild missions/json/ from what is saved
```

Tests (standard library `unittest`, no extra packages; run_tests.bat writes test_log.txt):

```bash
python -m unittest discover -s tests -t .
```

Packaged app: `.github/workflows/release.yml` builds it with PyInstaller (Python, Qt, numpy
and UWUr with its database, in `uwur/_db`, included) on Windows and on macOS (Apple Silicon), a
zip each, UWUr's database encrypted as published (the app asks its users for the key). Push a tag `vX.Y.Z` and
both zips are attached to a GitHub Release of that name; run the workflow by hand to get them
as artifacts of the run instead. Each build is started before it is zipped, and nothing is
released unless both come up. Where things are in the packaged app (`command_center/config.py`):

- Windows: a folder with the .exe. `config.PROJECT_ROOT` is that folder: lists (zipped with
  it), data and saved work are written there. `config.BUNDLE_ROOT` (fonts) is its `_internal`.
- macOS: a .app, which nothing is written in. `config.PROJECT_ROOT` is
  `~/Library/Application Support/Command Center 40K`; the lists ship inside the .app and are
  copied there at the first start (`lists.library.install_bundled_lists`). The .app is not
  signed with a Developer ID nor notarized: Gatekeeper has to be told to open it.

The packaged app updates itself (`command_center/release.py`, `command_center/ui/appupdate.py`):
it carries the tag it was built from (`version.txt` in the bundle) and, at every start-up,
asks GitHub for the latest release (5 seconds at most; nothing happens offline). When that one
is newer it offers to install it, unless that same release was declined in the last 24 hours
(`user_data/app_update.json`): its platform's zip is downloaded and unpacked in a temporary folder, the
app closes, and a script replaces the .exe and its `_internal` folder (Windows) or the .app
(macOS), nothing else, then starts the app again. Nothing is offered where the app can't be
replaced: a macOS app still running from its download folder (macOS runs it from a read-only
copy until it is moved). From the source there is no version and nothing is checked.

Saved state, all in `user_data/` (git-ignored): `test_plans.json` (the Engagement Optimizer's
tests, per list file, side and unit), `army_plans.json` (its army plans, per pair of lists),
`estimates.json` (the Disposition Cogitator's Estimates, per pairing and first player),
`meta/pg/` (the meta database: its PostgreSQL and its data), `meta/<faction view>.json` (tournament
lists pasted in the Faction Review of earlier versions, taken into the meta database by its first update),
`games/<attacker's list> vs <defender's list>.json` (the Field Holomap's game for a pair of
lists: see below).

Deleting a list from the launcher (`lists.library.delete_list`: one of the user's own, in the
lists folder; never a demonstration list, nor a file picked from elsewhere) removes what is saved
for it and for no other list (`AppContext.forget_list`): its units' tests, the army plans and the
games it is part of, as attacker or as defender. Estimates are per pairing of Force Dispositions,
not per list: they stay. The file itself goes to the system's bin.

Look: `command_center/ui/palette.py` holds the dark palette (`C`); `command_center/ui/theme.py` makes
Qt's palette and style sheet of it, and loads the fonts. A widget takes a style by its `role`
(`command_center/ui/widgets.py`).
Caliban Angelus (`assets/fonts/`, loaded for the process, no install) is the display font for
titles, headings, buttons, tabs and badges; numbers and body text stay in the system font
(`BODY_IN_DISPLAY_FONT` puts everything in it). The battlefield boards keep a light palette of
their own (`command_center/ui/views/board.py`). The screenshots of the root README are in
`assets/screenshots/`; `python scripts/readme_screenshots.py` takes them again from the real app
(on the demonstration lists and a temporary copy of their saved work; each window is pictured by Qt,
without its title bar).

The windows are tested without a screen (`tests/test_ui_*.py`, on Qt's "offscreen" platform). A wait for
a worker thread in such a test goes through Qt's event loop (`tests.test_ui_auspex.wait_until`), never
`QTest.qWait`, which keeps Python's lock. Two things to know when writing a window: an attribute named
as a method of its Qt class replaces that method silently (`metric`, `actions`, `hide`...), and a
maximised window that was hidden is shown again through `screen.show_again`.

Qt is used under the LGPL: `assets/licenses/` ships with the packaged app, where Qt's libraries stay
separate files.

## Layout

```
main.py                   start the app (--bridge-only: the Servitor's bridge alone, without windows)
run_app.bat               start the app with .venv, errors -> run_log.txt
command_center/
  config.py               paths (project, data, lists), edition, attribution
  release.py              the packaged app's own updates: latest release, download, install script
  context.py              AppContext: UWUr's engines, missions, saved work and settings shared by every window
  cli.py, __main__.py     python -m command_center  ui | fetch | bridge
  util.py                 text helpers (norm, words, clean_glyphs)
  rules_text.py           UWUr's names and texts as the windows show them (flags, abilities, rules as HTML)
  data/
    fetch.py              download the mission deck and the layouts, check them for changes
    missions.py           Wahapedia mission deck page -> missions/json/: Force Dispositions,
                          primary and secondary missions
    layouts.py            Rapid Ingress layout data -> missions/json/layouts.json: the 45
                          layouts (deployment zones, objectives, terrain) per disposition pairing
    missionbook.py        primary missions and layouts from missions/json (lazy), per disposition pairing
  lists/
    store.py              a list saved from a NewRecruit share link: the link and UWUr's ArmyList, as
                          lists/<name>.json; loaded offline, fetched again on demand
    library.py            the lists folder: a new list's name, a list deleted; which lists are the
                          demonstration ones (DEMO_LISTS)
    split.py              split units: a list as the windows show it, its chosen units split in two (UWUr)
  deploy/                 Field Holomap back end (no UI)
    bases.py              base sizes (inches; estimated when the data has none), unit footprints
    roster.py             an army as it stands on the table, built by UWUr: unit + attached characters, footprint
    placement.py          random spot in a deployment zone, keeping footprints on the board
    movement.py           move / advance / charge rings
    objectives.py         objectives as terrain: touching areas joined, distance to a unit
    arrange.py            where the boards viewed and the info panel go, boards as large as possible
    estimates.py          saved Estimates (primary scoring per pairing and first player), user_data/estimates.json
    scoring.py            score sheet maths: primary scoring options, VP per round, caps, Battle Ready, WTC result
    games.py              a game under way, saved per pair of lists: user_data/games/
    territory.py          the line between the two players' territories (the halves holding their zones)
    sight.py              line of sight by ray casting (dense terrain, ruin edges, board edges)
  bridge/                 the Servitor's bridge: HTTP on 127.0.0.1 for its MCP server (no UI)
    discovery.py          the per-user file saying where the bridge is and how to start it headless
    server.py             the server: token, Host / Origin guard, errors, routes
    provider.py           what each endpoint answers: lists, context, Auspex, Optimizer, Holomap, Cogitator, meta
    headless.py           the bridge without windows (--bridge-only), until idle
  meta/                   meta analysis of a faction's tournament lists (no UI)
    lists.py              EventList (detachments, disposition, units, record); MetaStore: the lists pasted before
                          the database (user_data/meta/<view>.json)
    reader.py             a list pasted as text, read against UWUr's names (Catalogue)
    metric.py             success = share of the faction's wins, smoothed; the sample's margin
    archetypes.py         the lists grouped by detachment and units; the two most successful, summed up
    server.py             the app's own PostgreSQL: downloaded, initialised, started and stopped (user_data/meta/pg/)
    db.py                 the meta database: its tables, storing events and pasted lists, the analysis in SQL
    update.py             the one Update: the database created if it isn't, then every source's new results
    sources.py            what the sources share: their format, the factions matched, a result as a view sees it
    grimstat.py           Grimstat's corpus (GitHub): BCP / Tabletop Herald results and the best lists, by month
    mhq.py                MiniHeadQuarters: its 40k events' results and army lists, a page a second
  analysis/               Engagement Optimizer back end (no UI)
    plan.py               per-unit test plans (selections among UWUr's options), saved to user_data/test_plans.json
    sweep.py              build every test (and the variants the plan needs), run them as UWUr duels in
                          parallel worker processes
    results.py            filtering, hiding and aggregation (best / average / worst, phase totals)
    planner.py            army plan: two swings (yours, his), targets and stratagems in each, the
                          defender's answer, units' values, what is left poorly dealt with
    army_plans.py         saved army plans, one per pair of lists, shared with other windows
    turn_card.py          the army plan in a player's words: a sentence, and each swing as numbered orders
  ui/
    app.py                the Qt application, the launcher's window, opens tools
    registry.py           @register_tool + auto-discovery
    toolwindow.py         base class for tool windows
    screen.py             window sizes: main windows fill the screen and stay so (fill_screen), the
                          floating ones opened from them are as tall as it (screen_height)
    updater.py            the data check at start-up (once a day), in a window of its own
    bridge_host.py        the bridge in the running app: started and stopped with it, the windows read on their thread
    appupdate.py          the packaged app's update at start-up: the offer, the download window
    launcher.py           choose attacker/defender lists, then a tool (list-free tools: apart, on the left);
                          add a list, delete one of the user's own (the demonstration lists are apart, and stay)
    palette.py, theme.py  the dark theme: its colours as plain values; Qt's palette, style sheet and fonts
    widgets.py            shared widgets: labels and buttons by role, tables, drop-downs, tick boxes
    worker.py             work on another thread, its result back through a signal
    charts.py             painted heatmap, bar chart and stem chart with tooltips
    richtext.py           HTML -> text, in a pane (RichTextView) or a window (RichTextWindow); banners, bars, boxes, cards
    options.py            what UWUr offers a side in a matchup, as tick boxes (Auspex, Optimizer tests)
    split_dialog.py       Split Units: the dialog choosing a list's units to split (Auspex, Optimizer)
    views/rules.py        UWUr's army-rules and unit-abilities windows; write_* for any pane (reusable)
    views/scoresheet.py   score sheet parts: two players face to face, the rows of a primary mission
    views/board.py        a battlefield layout drawn as a scene, scaled by its view
    tools/
      cogitator/          the Disposition Cogitator: the matrix of Force Dispositions (needs no list)
                          estimate.py: a pairing's Estimate panel (primaries to score | its three layouts)
      faction_review/     the Faction Review: rules, datasheets, meta analysis of one faction (needs no list)
                          meta_panel.py: the Meta analysis, its Update and its week picked on a calendar
      auspex/             the Armies Auspex: one unit against another (army panels | results)
      optimizer/          the Engagement Optimizer (test plans | run | results window)
      holomap/           the Field Holomap: missions + army summaries | the pairing's three layouts
                          map_view.py: a layout with the units on it, and what is drawn for the selected one
                          score_oracle.py: the floating Score Oracle window, with the score sheet
  README.md               this file
tests/                    unit tests + small fixtures
assets/icon/              the app's icon: skull_icon.png and what is made from it (icon.ico for Windows,
                          icon.icns for the macOS .app, icon.png for windows elsewhere); set by theme.setup_style
assets/fonts/             the display font (Caliban Angelus), loaded by the app itself: no install needed
assets/screenshots/       the screenshots of the root README
assets/licenses/          the licences of what the packaged app carries (Qt: LGPL), shipped with it
assets/demo/user_data/    the work saved for the demonstration lists (tests, army plan, Estimates): a copy
                          of user_data/ made by hand, put in place at the first start while there is no
                          user_data/ yet (lists.library.install_demo)
lists/                    your army lists; the ones in the repository are the demonstration lists the app ships with
user_data/                saved test plans, army plans and Estimates (git-ignored)
mission_data/             downloaded missions and layouts (git-ignored)
scripts/                  readme_screenshots.py (the root README's pictures), demo_user_data.py (the demo's saved work)
```

Dependencies only point downwards: `ui → analysis / deploy → lists / data → uwur`. Nothing below
`ui` imports Qt, so the back ends can be reused (tests, another front end) without it.

## Armies Auspex

One unit (with the Leader and Support characters its list attaches to it) against another, a
UWUr duel (`engine.duel`) run again at every change, off the window's thread, with the trials
of `ctx.settings.trials` (20,000: UWUr's NumPy simulation, a fraction of a second). UWUr
applies the units' own rules, their army's and their detachment's. Each side's panel offers
what `engine.options` says matters in this matchup (`ui/options.py`): the board states its rules
test (attacker's states on the attacker's side, the target's on the defender's), its optional
rules being used, its rules' choices and the stratagems that change the attack; hovering one
shows its rule's text (`options.RuleIndex`: the sides' rules in play and stratagems, by name, an
optional step by the rule testing it, and a lent rule from its unit). Above them, the units of
the side's list that `engine.support_options` says can change this fight: ticked, they go in
`Side.support` (no distance: within any aura range) and the options are asked again, with what
they lend (UWUr names a lent rule "<rule> (<unit>)"); a board state only lent rules test goes
with the side they support (`rules_text.offers_flag`: the attacker's Incursors scan the target).
Every effect comes from a rule or a stratagem of the lists: UWUr's ad-hoc effects
(`Side.extra_effects`) are deliberately not offered. What is ticked
is kept when the unit or the phase changes, and used for as long as it is offered. The distance
to the target (`∞` by default: in range, but in no half-range or "within X" band) leaves out
weapons out of range and brings half-range rules in. `Engagement` is 2" with
`attacker.engaged` set (in the shooting phase; that flag's tick box isn't shown,
`OptionsBox.hidden_flags`): UWUr's close-quarters shooting, where non-MONSTER/VEHICLE models
fire only [CLOSE-QUARTERS] weapons and MONSTER/VEHICLE models fire everything at -1 to hit
(except [CLOSE-QUARTERS]); [BLAST] can't fire. The fight phase is at `Engagement` and nothing
else; back in the shooting phase it is `∞` again. The Optimizer's distance has no `Engagement`.
Every weapon is ticked by default and UWUr picks, per model, its [CLOSE-QUARTERS] weapons or its
other ranged weapons (24.07, the type it has more of); ticking a ranged weapon selects its type
for every model (`plan.type_picked`, as `uwur.api.select_type`), in both tools.

Layout: a side's tables (units, models, weapons or allocation) are as tall as their rows
(`Table.fit_rows`; fewer rows before they scroll when the panel is under 900 px, `ArmyPanel.TALL`),
and the situation box takes the rest. Its tick boxes are in as many columns as its width allows,
per section (`widgets.TickGrid`, laid out again on resize): the Optimizer's tests use the same box.

The attacker's weapons are `engine.weapons`' for the phase (a [CLOSE-QUARTERS] weapon is off by
default while the unit isn't engaged and has others); one profile of a weapon fires at a time.
Hunter profiles (04.01.03) are not offered (`WeaponChoice.choices()`): the weapon goes to UWUr by
its name and UWUr uses its Hunter profile against the units it can target (a tooltip says which).
A Hunter profile an earlier version saved as firing in a test plan fires the weapon (`weapon_on`).
They fire in the order of the attacker's table (drag to reorder, "Reset order" for UWUr's
order): each one's damage is allocated before the next one's. The defender's models are rows
for wound allocation (`army_panel.model_rows`: identical models together, each CHARACTER alone);
once the user drags one, UWUr is given every model's name in that order (`Conditions.allocation`,
CHARACTERs after the others), else its own order is used. After each duel the rows follow the
order UWUr used (`defender["instances"]`: 05.03 keeps the models of one profile together) and
show each model's chance to survive (`sim["alive"]`). The [PRECISION] target is a CHARACTER
model (`Conditions.precision_target`; none: UWUr's choice). Results: expected damage, models slain and the
chance to destroy the unit (with the points removed), the distribution of models slain, and a
line per weapon (UWUr's expected attacks, hits, wounds, unsaved, damage), in firing order, its
tooltip the rules UWUr applied.

## Disposition Cogitator

Opens from the launcher without choosing any list (its button stands apart, left of the
Armies Auspex's: it is registered with `needs_armies=False`). In its left two fifths, a matrix of every
Force Disposition against every other; each cell names the primary mission its row's
disposition plays against its column's, and the one played in return. Dispositions have their
colour code (`theme.DISPOSITION_COLORS`): Take and Hold green, Purge the Foe red, Disruption
deep blue, Reconnaissance teal, Priority Assets yellow.

Click a matchup to show its **Estimate** in the right three fifths, in place of the one that
was there; the two cells of a pairing, either side of the diagonal, show the same one and are
both outlined. The Cogitator opens on the Estimate of Battlefield Dominance (`FIRST_SHOWN`).
The matrix's cells are as wide as its two fifths allow (170 px at most), and a heading too long
for its cell is hyphenated. Its
players are Player 1 and Player 2: Player 1 has the disposition of the upper cell's row,
and the attacker's side of the layouts. Top half: the two primary missions face to face, as
on the Score Oracle's sheet, to tick or count option by option and see the VP per battle
round (15 VP a round, 45 over the game), and under them the mission's actions as its card
writes them (starts, units, use limit, completes, effect). Bottom half: the pairing's three layouts, with the
deployment zones and the line between the two territories (a territory is the half of the
battlefield that includes a player's deployment zone; on diagonal deployments the line
follows the diagonal: `command_center/deploy/territory.py`).

A pairing has two Estimates, one per player going first: the header switches between them
(Player 1 first to begin with). A mirror pairing has one only, mirrored: what is scored for
the player going first shows on whichever player goes first. Each is saved as you go
(`user_data/estimates.json`, `command_center/deploy/estimates.py`) and is there again the
next time.

In the matrix, each cell has "1st ● / 2nd ●" in its bottom right corner: how hard the
matchup is for its row's disposition (Player 1, in the upper triangle) going first and
going second. A circle is coloured from its saved Estimate's margin (the row's primary VP
less the column's), in five groups relative to all the other Estimates (fifths by rank,
`difficulty_groups()`), from red (the hardest) to green (the easiest); it stays empty while
that Estimate hasn't been made.

## Faction Review

Opens without any list, its button next to the Disposition Cogitator's (`needs_armies=False`,
`order=6`). A faction (`engine.factions()`, a family and its views) is shown in two tabs, with the
meta analysis beside them in the right third (a splitter, 2:1). Rules & detachments and Datasheets
list on the left what `views/rules.py` writes on the right
(`write_army_rules`, `write_detachment`, `write_datasheet`) in a `RichTextView`, the find bar of
the rules windows included. The datasheets are listed under category headings (`window.by_category`:
the first of Epic Hero, Character, Battleline, Dedicated Transport, Fortification, Infantry, Beast,
Swarm, Mounted, Monster, Vehicle a datasheet's keywords name, shown in the order Epic Hero, Characters,
Battleline, Infantry, Beast, Swarm, Mounted, Monster, Vehicle, Dedicated Transport, Fortifications,
then Other), each category's cheapest first (its cheapest unit size), then by name; a heading row has
no key and can't be selected. A datasheet is laid out as Wahapedia's (`datasheet_html`): a banner,
the characteristics in boxes (one line per profile its models share, names and base sizes on the
right), then two bordered columns (weapon tables with their abilities in brackets, wargear options
with their choices | abilities, composition, unit costs), the keywords' bars, and Leader / Led by /
Supported by boxes (from the faction's other datasheets). Army rules, detachment rules and
enhancements are boxes two a row (`RichTextView.boxes`, the stratagem cards' grid), under a
detachment's banner and heading bars; in every rule's text (`rules_text.text_html`) an
all-capitals line is a heading and a "LABEL: text" line has its label in bold.

Meta analysis (`meta_panel.py`, on `command_center.meta`, which has no Qt and can serve other
tools; a detachment or unit clicked there goes to the window's `show_detachment` / `show_datasheet`,
the archetypes' as `detachment:` / `datasheet:` links) reads the **meta database** (`db.py`, `ctx.meta`): the app's own PostgreSQL (`server.py`),
which the first Update installs in `user_data/meta/pg/` (zonky's minimal build of PostgreSQL
`VERSION`, from Maven Central, its SHA-256 pinned per platform in `BINARIES`: Windows x64 and macOS
arm64; `initdb` with a random password in `user_data/meta/pg/password`, scram-sha-256) and runs on a
free port of 127.0.0.1 while the app does (`AppContext.close` on `aboutToQuit` stops it; another
instance finds it through `postmaster.pid`). pg_ctl's output goes to a file, never a pipe: on Windows
the server inherits the handles. Tables: `source` (a source's state between updates), `event`,
`result` (a player's result as the source gives it, with their list's text when published),
`entry` (a result as a faction view sees it: UWUr's names) and `entry_unit` (its list's units).

Update (`update.py`, off the window's thread with `ui.worker.Task`; its own UWUr `Engine` for the
catalogues) creates the database if it isn't, takes in once the lists pasted before it
(`user_data/meta/<view>.json`, `MetaStore`), then asks each source for what it has new, a source
failing without stopping the others, and ends with `ANALYZE`. `MetaDB.put_event` stores an event in
place of what was stored for it: its standings, and each one's entries for the views it is of
(`sources.views_of`, `sources.entry`: factions matched by name, "Genestealer Cult", "Tyranids -
Genestealers Cult"; Ultramarines... counted as Space Marines, their view getting the lists naming
the chapter); a list another source has at an event of the same day is left out. `grimstat.py`
downloads Grimstat's corpus from GitHub, a month at a time (its results files joined to its lists
files: the lists of the undefeated and one-loss players), the months it lacks, those changed and the
last two; nothing is read from Listhammer itself (its robots.txt disallows `/api/` and `/list/`).
`mhq.py` reads MiniHeadQuarters' ended 40k solo events since `SINCE` (the 11th edition's), under the
app's name, a page a second (`DELAY`): the index, then each event's results page (each player's
rounds, W / L / D) and army-lists page (joined by handle, case aside); an event is read once, again
only while recent and without results; Incursion / 1000-point events are skipped. A pasted list is
a result of an event of its own (source "pasted"). `reader.read_list` takes unit lines ("Name (80
Points)", "Name [80pts]", "2x Name - 160pts", "Char1: 1x Name (80 pts)", "Leader + Bodyguard (300
points)"; in NewRecruit's compact exports "10x Name" counts models, not copies), skips indented and
bulleted ones, and finds the detachments ("Detachment [3 Detachment Points]: A [2 ...], B [1 ...]"
or lines naming them: a list can have several, each ranked on its own) and the Force Disposition
(the missions' names) by name; what names no datasheet is left out. The period is a week picked on a
calendar (`widgets.WeekPicker`: ISO week numbers, the week highlighted): the results from its Monday on.

The analysis is SQL (`MetaDB.standings`, `sample`, `lists`, `factions`, `months`), over a view's
entries of a period: `STANDINGS` sums up each choice's lists, weight, games and score, and
`metric.totals` (the formula `metric.standing` uses) makes its standing; tests/test_meta_db.py checks
the SQL against the Python on the same results. Trends: a view month by month (`months`: its
sample, and the pick rate of its three most played detachments each month); Factions: every view
among the period's results (`factions`: a result may be of two views, a chapter's and the Space
Marines').

Sites publish the best results' lists more than the others', and Listhammer's results often lack
their detachments: each table counts only the results that say (`metric.saying`), those of each
record (4-1-0...) weighing as much among them as among all the faction's results, so that their
weighted win rate is the faction's. A record none of whose results says is left out; the Units tab
says when some records have no list (with Grimstat alone, its units are what the winners play).

Success (`metric.py`) = popularity x relative win rate: the share of the faction's lists with the
choice, times its win rate smoothed towards the faction's (`SMOOTHING` = 10 games at the
faction's rate added) over the faction's. Unsmoothed, it is the share of the faction's wins the
lists with it earned. A draw counts half; choices in fewer than `FEW_LISTS` lists are dimmed; the
sample's win rate has its 95% margin, and under `RELEVANT_LISTS` (30) lists the summary says so.
Detachments and Force Dispositions are drawn as `charts.RateChart`s (a row each, most successful
first: the pick rate as a wide bar, the win rate as played as a thin bar over it, a dashed line at
the faction's win rate; the numbers in the tooltip). `metric.combinations` gives the five most played
detachment combinations whose Detachment Points (`Catalogue.dp`, UWUr's `Detachment.dp`) add up to
`ARMY_DP` (3), a lone 3 DP detachment included; their popularity is over every list.
Archetypes (`archetypes.py`): lists from the best record down join the group of their detachments
whose core (units in half its lists) is most like theirs (Jaccard similarity of datasheet sets,
0.5 at least), or start one; a group's success is reckoned as a choice's; the two best groups of
several lists are summed up as their core units (copies most of them have), flex picks (a quarter
to a half of the lists), most played Force Disposition and best list.

## Engagement Optimizer

Tick attacking and defending units, then build each unit's tests (Tests tab): tick what the
test is among what UWUr offers the unit against the other list's units (all of them, both
phases: the same options as the Armies Auspex's), and press **Add test**. Everything ticked is
used **together**, as one test; add as many tests as you like, and click a saved test to tick
it again and make another from it. An attacker test also has a distance and says which phases
it runs in (Shooting, Fight or both); in each phase a test keeps only what that phase offers
(*remained stationary* in the Fight phase is dropped), which can make two tests the same: they
are then run once. A test can also have supporting units (by their label in the list; the
options shown are then those with what they lend, `OptimizerWindow.unit_options(..., support)`);
the sweep puts them in the duel's sides (`AttackerSpec.helpers`). Ticking a
unit gives it a test with nothing selected; unticking it deletes all its tests. Tests saved
before UWUr (hand-picked modifiers) are dropped when read.

Every attacker test (in each of its phases) is run against every defender test, each a UWUr
duel (`analysis/sweep.py`), in worker processes with an engine each, one per CPU
(`sweep.default_workers`; the window says how many; on one thread with `ctx.sim_engine` when
there is one): an attacker with {nothing: both phases} and
{remained stationary, Command Re-Roll: Shooting} against a defender with {nothing} and {in cover}
makes 3 x 2 = 6 tests. Plans are saved per list file, side and unit.

Each unit also gets the variants the army plan weighs its tests with (`sweep.variants`): a test's
**floor** (its stratagems left out: no CP spent) and its **twin** without a board state that may not
happen (an attacker's *charged*, a defender's *in cover*). They are run with the rest (the count
includes them) but are `TestRecord.implicit`: the results' views leave them out (`ResultSet.implicit`).
Every test keeps its whole distributions (`wounds_dist`, `kills_dist`) and its key, stratagems and
flags, and is played in the attacker's turn (`Conditions.turn`).

The window opens without counting the tests first: a test keeps, in each phase, only what that
phase offers, which takes what UWUr offers each included unit against every unit of the other
list (hundreds of `engine.options` for two full lists with saved tests). That is asked on a
thread of its own (`OptimizerWindow._count_later`, with `ctx.sim_engine`), and the tests are
counted (and **Cogitate** enabled) once it is known.

Results open in their own window. The **Phase** selector shows the Shooting phase,
the Fight phase, or their **total**: for each pairing, each phase's value (from its
own best / average / worst attacker test) is added up, capped at the whole defending
unit; the chance to destroy the unit becomes "destroyed in either phase". Phases are
simulated separately, so a total doesn't account for Shooting casualties before the Fight.

- **Two swings.** The Optimizer has a panel pair per swing (`OptimizerWindow.panels`, switched by
  "Your swing" / "Their swing", `set_swing`): yours (the launcher's attacker list attacks, as before)
  and theirs (the defender list's units as attackers, ours as defenders: the lists the other way
  round, their tests saved under those roles in the plan store). The window's caches are keyed by
  swing. Cogitate runs both swings' tests in one sweep (`gather`: `build_cases(..., direction,
  first_id)`, `TestCase.direction` / `TestRecord.direction`). His swing falls back on the defaults
  when none of his units is ticked in it (`specs_for`, `reverse_specs`: his units ticked in your swing,
  nothing selected, charged in the Fight phase; ours with nothing selected), and on ours with nothing
  selected when none of ours is.
- **Army plan** (`analysis/planner.py`, the study and its decisions in `docs/optimizer-rework.md`) -
  what each army does to the other: each side swings twice, the sides independent of each other.
  - *A side's two swings* (`Planner._two_swings`): the 2nd is at what the 1st left of the other army
    (`_after`: each unit's chance to be there, the value of what is left, its tests capped at the models
    or wounds of its most likely state; UWUr plays it from that state, `Swing.states`), and counts for
    `Settings.second` (⅔). The 2nd swing brings 1 CP more on each side and one more use of each stratagem
    (`EXTRA_CP`, `EXTRA_USES`: 4 CP, 3 uses over both, still at most `uses` in a swing: `TurnSolver.limit`,
    `enemy_limit`). Both players spend all they can on the 1st swing (the safer course: the most it can do
    now, on either side), and the 2nd has what is left of their CP and uses.
  - *A swing* (`Planner._swing`, `TurnSolver`): each attacker gets a slot per phase it has tests in (a
    target to shoot, one to charge). An option is a target and a set of stratagems bought; its attack
    is the unit's best test with them against the defender's best free choice (`TurnData.options`),
    with *charged* and *in cover* weighed by their likelihood against their twins (`Settings.charged`,
    `cover`, `cover_big` for MONSTER / VEHICLE units, read from `engine.profile`). The attacks into a
    unit are convolved (models slain; wounds for a single model). Value removed = value × (λ · share +
    (1 − λ) · P(destroyed)). Coverage first, then value; offensive stratagems within `Settings.cp_attack`
    (3), each at most `Settings.uses` times (2: two turns' worth; costs from the lists' stratagems). The
    defender answers each candidate with his defensive stratagems (tests of his with stratagems),
    greedily by value taken away per CP, within `cp_defend` (3), each at most `uses` times. Search:
    greedy starts (coverage first, value first), then local search (change a slot, swap two targets).
    When his swing is the defaults, only his units whose melee removes more than their shooting, on
    average over ours, charge (`chargers`). How long a stratagem lasts is UWUr's (`catalog.duration` /
    `covers`, read by `OptimizerWindow.strat_durations`): one use of a lasting one (Instant of Grace, until
    the next Command phase) covers a unit's shooting and its fight, charged once (`TurnSolver.spend`), and
    the same for a defender's answer on a unit; an answer lasting for one attacking unit (Armour of
    Contempt) protects from the attacker it saves most from only (`answer_to`).
  - *Playing a swing* (`Planner._play`): its attacks into each unit are played by `engine.sequence`
    (damage carried over), the likely charges and cover as separate sequences, weighed (`MAX_COMBOS`).
  - *Values* (`unit_values`): what each unit removes of the other army (floors, both swings), weighted
    by the value of what it removes, solved as a damped fixed point:
    `mine = μ · points + (1 − μ) · k · A · his` (and the other way), each army's total kept at its
    points. μ is the "points ↔ value in this game" slider.
  - *Report* (`Planner._report`, per side; `_part`, per swing): per unit attacked its status
    (unanswered, under-answered, buff-dependent, fragile, overcommitted, answered), what both swings remove
    of it and their chance to destroy it, the 1st without stratagems, the best any one unit does to it
    alone (and who), who deals with it alone; the units attacked grouped by profile (`profile_label`, from `engine.profile`), the gaps
    first; per attacker its attacks, what the swing loses without it, its best alone, regret, edge.
  - *The tab* shows the conclusions first: a line (what each swing removes), the enemy units needing
    attention (statuses but answered, as links), our units at risk in his swing (destroyed at least
    half the time) and the profiles with gaps. Then the **Swings** (`optimizer/turn_map.py`: a painted
    map per side, both its swings on it, our units left and theirs right, an arrow per attack, blue to
    shoot, orange to charge, solid in the 1st swing, dashed in the 2nd (`Link.second`), its width what it
    does alone, the stratagems bought on it; on each unit hit, a bar of what is expected to be left of it
    and of what each swing removes (`Node.losses`: the 1st in green on theirs, red on ours, the 2nd in a
    darker shade, next to what is left), its chance to be destroyed, and the stratagems answered with;
    an attacker faded when it does nothing). A unit clicked (on the map, in the attention line or in a
    table) shows its details beside the map (`show_unit`: its status and the sentence behind it, the
    attacks on it, the best answer alone, without stratagems, who deals with it alone, what it does in
    the other swing; for ours, its attacks and the tests used, contribution, regret, edge, what hits
    it). Before the map, the **Turn card** (`analysis/turn_card.py`, from the report alone): the plan in a
    sentence (also the attention block's first line), each swing's orders numbered (shooting first, the
    most valuable target first, its attackers the strongest first), what they do together to each target,
    the opponent's answers, the units with nothing to do, the units at risk; **Copy** puts `as_text` on the
    clipboard, and the Servitor's bridge sends the same text (`/v1/optimizer/plan`: `turn_card`). The tables
    (their units, ours, profiles) hold every number. The settings are folded
    (**Settings**: the value slider, the CP and uses, the likelihoods; numbers in `widgets.SpinBox`, its
    arrows drawn as `Combo`'s); the top bar and the filters are hidden on this tab (`_tab_changed`), as
    they only drive the matrix (and which tests the next plan uses).
  - The plan is made on a thread of its own when the results open, and again on **Make the plan**
    (settings changed, tests hidden). It is saved, one per pair of lists (attacker list, defender list,
    user_data/army_plans.json): each unit's 1st and 2nd target are its targets in our swing, the most
    valuable first, and the settings. Other windows read it through `ctx.army_plans`:
    `get(attacker_list, defender_list)`, then `targets_of(unit)` / `attackers_of(unit)` (any unit of a
    group finds it), and `subscribe(callback)` to hear about changes.
  - Not modelled: a timeline (the swings are independent, at full strength), whether a charge can
    reach (beyond its likelihood).
- **Matrix** - attackers x defenders heatmap, of one swing (**Swing**: `matrix_swing`, a `ResultSet` per
  swing, each with its filters and hidden tests); click a cell for every test behind it, right-click to
  hide the pairing.
- Filters on the left (attackers, defenders, phase, scenarios), metric
  (damage, models slain, % wounds, wipe chance, points removed, points per 100 pts),
  best / average / worst over attacker scenarios and defender tests, CSV export.

## Field Holomap

Uses each list's `Force Disposition:` line (shown as a badge, set in the list) to show the
primary mission each player plays, a compact view of both armies (Leaders and Support
characters merged into their unit), and the three battlefield layouts of the pairing:
deployment zones, terrain, objectives and, optionally, the table-setup measurements.
Needs the mission data from `python -m command_center fetch`.

Each layout can be taken off the view (Layout A / B / C, next to the legend). The boards
left and the legend and options are then rearranged to draw the boards as large as the
window allows: the legend and options in a cell beside the boards, in a column on their
right, or in a strip under them.

Tick a unit (✓) to put it on every map, each at its own random spot in its side's
deployment zone; drag it anywhere on its board, it stops at the edges. A single model
is its base (the datasheet's base size); a unit is one ellipse holding every base with 1"
between neighbours (Leaders and Support characters included). Models without an
official base size (vehicles: "Use model") get an oval estimated from their Wounds,
drawn dashed. Units are half see-through so terrain shows underneath, and new ones are
placed clear of those already on the board when there is room. A unit's name is
written inside its base, along it: as large as fits (10 to 6 points), on as many lines
as that takes, and cut short with an ellipsis when the base is too small for all of it
(`map_view.fit_label`). Hover a unit for its whole name, its
models and size; click to select it (one selection for the window, highlighted in the
roster), right click (on no unit) to release the selection. A right click on a unit opens
its menu; under "Rotate" it turns the unit by 15° or 45°, clockwise (↻) or
counter-clockwise (↺).

For a unit of several models the menu also has a **Formation**, which sets the size and
shape of its token on that board (`deploy/bases.py`; the one it is in is ticked):

- **Compact**: every base touching its neighbours, as tight as bases pack.
- **1" space**: 1" between neighbours, the rule above; what every unit starts in.
- **Max spread**: up to 2" between neighbours.
- **Line spread**: up to 2" between neighbours, in a tube (a rectangle with round ends): the models
  in a row, up to 2" apart, as long as the 9" allows; models that don't fit in one row,
  even touching, make more rows, as few as it takes.

In the last three, every model is within 9" of every other: the token is no further
across than 9" plus its two largest bases. A unit too long for that is rounder instead;
one too large even as a circle has its gaps narrowed until it fits.

Rings, distances, line of sight and target arrows follow the token's shape.

Under **Unit**, the menu counts the unit's models on that board:

- **-1 Model** takes a model off: those that are not characters first, and among them
  the smallest bases first; then the characters (`bases.remaining_bases`). Taking the
  last one destroys the unit.
- **+1 Model** gives one back, up to the strength the unit started at (greyed out there).
- **Full strength** gives them all back at once, to a destroyed unit too; it stays
  where it is.
- **Destroyed** takes them all: the token turns grey and fainter, keeps the size it had
  and goes to the reserves; it can be put back on the board, where nothing is measured
  or seen from it and no line of sight glows on it. Only "+1 Model" (with its first model) or
  "Full strength" gives it its colour back.

The token is sized again for the models left, in its formation, and while some are
missing "left/started" (6/11) is written above it.

Under each board is a **Reserves and Transports** space, split in half: the attacker's on
the left, the defender's on the right. In a unit's menu, "To
Reserves..." takes it off the board into its side's half, "To the board..." puts it back
where it stood. Each board has its own reserves. A unit in reserve is dragged within its
half only; it has no movement rings, distances or line of sight, and no line of sight
from the board gets to it, but the arrows to and from planned targets are drawn all the
same. The boards are drawn a little smaller to make room for it (`map_view.DRAWN`,
which `deploy.arrange` is told).

Options for the selected unit (under the legend), following it as it moves:
movement range (M, the slowest model's), advance (M + 3.5", the average D6), charge
(7", the average 2D6; M + 7" with movement ticked too; M + D6 + 2D6 = M + 10.5" with
advance ticked too) - each a line
at that distance from the unit's footprint edge - and the distance to each objective,
as a dash-dot line from the footprint edge to the nearest point of the objective. An
objective is the whole terrain its marker stands on; terrain areas touching along an
edge (at least 1" of outline in contact, not just a corner) count as one piece.

Targets (option): arrows from attackers to their targets in the Engagement Optimizer's army plan for
these two lists, edge to edge, redrawn as units move and as soon as the Engagement Optimizer re-plans.
By default the selected unit's 1st target (for a selected defender: the attackers aiming at
it); "2nd" adds the 2nd targets (dashed), "all" shows them for every attacker on the maps.
With Line of sight on too, the part of the selected unit's line of sight that reaches its
1st target (and 2nd, with "2nd") is shaded faint green instead of grey: no green, no line
of sight to that target.

Line of sight (option): what the unit sees up to its longest ranged weapon, shaded very
lightly, with a circle (and its distance) per weapon range, all from the base edge. Rays
leave from points around the base (24 points, a ray every 2 degrees; half the points and a
ray every 3 degrees while the unit is dragged, the full count again once it is let go:
`deploy/sight.py`); a dense terrain feature stops a ray, and a ray can
cross one terrain edge (see into a ruin, not through it), two when it starts inside one.
A piece of terrain counts as one whole, as for objectives: the footprints of an area, and
areas touching along an edge, have no inner borders (seams up to 0.3" wide included).
Light features don't block; the board edges do; elevation is ignored. Every enemy unit the
line of sight gets to, be it by a corner of its base, has a faint glow around it
(`deploy.sight.sees`); units don't hide one another. Its sub-option
Hidden: nothing inside a terrain area can be seen from more than 15" - a ray entering a
terrain area stops 15" from its source (or at the area's edge if it gets there beyond 15");
and Hidden's own sub-option Go to Ground brings that down to 12".

### Score Oracle

A floating score sheet, one per Field Holomap (`score_oracle.py`; the maths are in
`command_center/deploy/scoring.py`). The two players face to face, a column per battle round
and one for the end of the battle.

- Primary mission: a row per scoring line of its card (`primary_options()`), placed in the
  rounds it can be scored in: a tick box where it is scored once, a - n + counter where it is
  scored "for each ..." (and, limited to 2, where it is scored at the end of "a turn": either
  player's). Ticking an "OR" line unticks its alternative. Without a known card, a row of VP
  cells to fill by hand.
- Secondary missions: a row each; "+ Secondary" draws one at random among those the player
  hasn't had (a mission is on a sheet once). A round's cell is a drop-down: nothing, "-" (not
  active), 1 to 5, or "x" (discarded); scoring or discarding locks the row and marks the rounds
  after as not active.
- Caps: 15 VP a battle round for the primary and for the secondaries (the end-of-battle column
  is outside it), 5 VP a secondary mission, 45 VP each over the game, Battle Ready 10 (scored
  by default). VP above a cap can be entered and don't count: the round's total shows a "!".
- CP gained and used per round (- n +), and what remains, carried over.
- The header gives the WTC result: the VP difference as a 20-point split.
- **Reset sheet** starts the sheet again from nothing (the players' names stay), after
  asking: the sheet is otherwise kept, see below.
- **Import Estimate** fills the two primaries from the Cogitator's Estimate of the game's
  pairing, with the player ticked "Went first" going first (`game_estimate()`: Player 1 is the
  disposition that comes first in the matrix; in a mirror game, the attacker). The circle next
  to it has that Estimate's difficulty colour, from the attacker's point of view; it is empty
  when there is none, or when nobody is ticked "Went first" yet.

### The game is kept

The Field Holomap keeps its game per pair of lists (`deploy/games.py`), in
`user_data/games/<attacker's list> vs <defender's list>.json`; the same lists the other
way round are another game. It is saved a moment after each change and when the window
closes, and put back when the two lists are opened again, in this run of the app or a
later one:

- the Score Oracle's sheet: names, went first, Battle Ready, what was scored on the
  primaries (kept only for the mission it was scored on), the secondary missions and
  their cells, the CP;
- the layouts viewed;
- the units put on the maps and, for each layout, where each stands, how it is turned,
  whether it is in reserve (and where it stood on the board), its formation and its
  models (lost, destroyed).

What is only a way of looking at the board is not kept: table-setup measurements, the
selected unit and its options (movement, distances, targets, line of sight). A unit that
is no longer in its list is left out; a file that can't be read is no game.

Looking around (`map_view.UnitView`): the wheel zooms around the pointer (`zoom`, 1 to `ZOOM_MAX`, the board
fitted to its room times it, `set_zoom`); the middle button, or the left one on the ground while zoomed,
drags the board; a double-click on the ground fits it again. **Shift + drag** measures (`UnitMap.ruler`,
`measure_text`): the length, and edge to edge between two units' bases (`distance_to_region`); the next click
or Esc takes it off. A board's **Focus** shows it alone (the layouts viewed before come back on a second
press: `HolomapWindow.focus`). **Ctrl+Z / Ctrl+Y** (`undo`, `redo`) go through the boards' states
(`board_state`: the layouts viewed, the units placed, each map's `units_state`), one step per burst of changes
(the same 400 ms as the save), at most `UNDO_STEPS`; what is undone is saved. With Charge on, every enemy unit on the board
shows the selected unit's chance to charge it (`UnitMap.charge_needed`: the gap edge to edge less the 2"
engagement range, less its Move with the Movement ring on; `HolomapWindow.charge_odds`: UWUr's
`Engine.charge`, its modifiers and re-rolls, cached to the quarter inch). The plan's arrows carry its odds
(`PlanTarget.frac_wounds`, `p_destroyed`).

## The Servitor's bridge

The Servitor (WarhammerServitor's MCP server, which the user runs from Claude Code or Claude Desktop) reads
the app and asks it to act through a local HTTP API; the contract, API 1, is WarhammerServitor's
`docs/command-center-bridge.md`. The app serves it (`command_center/bridge/`, no Qt), on 127.0.0.1 and a
free port, from a thread of its own (`server.BridgeServer`):

- **Discovery** (`discovery.py`): `%LOCALAPPDATA%\CommandCenter40K\servitor_bridge.json` (macOS:
  `~/Library/Application Support/CommandCenter40K/`; elsewhere `$XDG_STATE_HOME`), with the API version,
  the app's, `user_data`, `live` ({port, token, pid, mode, started_at}, null once stopped) and `headless`
  (the command starting the bridge without windows). `$CC40K_BRIDGE_FILE` names another file (the tests').
- **Security:** a bearer token, new at every start; a Host that isn't 127.0.0.1 / localhost, or any Origin
  header, is refused (403): no browser gets in.
- **Answers** (`provider.Provider`): JSON, with `as_of`, `source` and `saved` (read from saved work rather
  than a live window); errors as `{error: {code, message, names}}` (`names`: what there is, on a 404). A list
  is named by its stem in the lists folder, else its absolute path; a unit by its index in the list.
  Nothing is computed for a request that the app hasn't computed: a duel or a plan is read as shown.
- **Live** (`ui/bridge_host.py`): the app starts its bridge in `ui.app.main` (and stops a headless one); what
  the windows show is read on their thread (`MainThread.run`: a blocking queued call), from the window the
  user last had the focus in (they are in Claude when they ask): the context (`describe`), the Auspex's
  duel on show (`AuspexWindow.last_duel`), the Optimizer's results and plan (`ResultsWindow.made_at`,
  `plan_at`), the Holomap's boards and, between units, distance, sight, cover, engagement and ranges.
- **Actions** (`actions.py`, POST `/v1/actions/<kind>` → 202 `{id, status: pending}`, then GET
  `/v1/actions/<id>`): `open_auspex`, `show_in_faction_review`, `add_optimizer_test` (into the open Optimizer's
  store, else the saved test plans), `place_unit`. The provider checks a request (`_check_<kind>`: lists,
  units, names) and says in a sentence what it will do; the app shows that in a small window above the others
  (`bridge_host.ActionPrompt`, not modal), and does it (`_do_<kind>`) only if the user accepts: done or
  failed, with a message; declined, or expired after two minutes. Headless, every action is `not_live`.
- **Headless** (`headless.py`, `python main.py --bridge-only`, the packaged app with `--bridge-only`): the
  saved work (lists, test plans, army plans, games, Estimates) and the meta, until 10 minutes without a
  request, or until the app starts; what only a window knows is `409 not_live`.

## Adding a new window (tool)

1. Create `command_center/ui/tools/<name>.py` (or a package `command_center/ui/tools/<name>/`).
2. Subclass `ToolWindow` and register a factory:

```python
from command_center.ui.registry import Selection, register_tool
from command_center.ui.toolwindow import ToolWindow


class GamePlanWindow(ToolWindow):
    title_text = "Game plan"

    def __init__(self, app, selection: Selection):
        super().__init__(app, selection)
        # self.ctx.engine   -> UWUr's engine: datasheets, rules, options, duels
        # self.ctx.missions -> missions and layouts
        # self.selection.attacker / .defender -> the two lists (command_center.lists.store.SavedList)


@register_tool("gameplan", "Game plan", "Deployment and objectives for both lists", order=20)
def open_gameplan(app, selection):
    return GamePlanWindow(app, selection)
```

That's all: the launcher discovers it and shows a **Game plan →** button next to
**Armies Auspex →**. Reuse `command_center.ui.widgets`, `command_center.ui.theme` and `command_center.ui.views`
for a consistent look.

## Lists

A list comes from a NewRecruit share link (`lists/store.py`): UWUr's importer
(`Engine.load_newrecruit`) maps it onto UWUr's database (faction, detachments, units with their
model counts and wargear, Leader and Support attachments, enhancements, Force Disposition) and
reports what it couldn't match; the app saves the link and that `ArmyList` as `lists/<name>.json`,
so a list loads offline and the same way every time; the launcher's **Update** fetches it again
from its link (`store.refetch`, over its file). The launcher's preview adds UWUr's checks
(`Engine.validate`: points, detachments, eligibility). A unit of the list (with what is attached
to it) is a `uwur.api.Side` in a matchup: `army.side(i)`.

Split units (`lists/split.py`): UWUr offers the splits of the Declare Battle Formations step
(`Engine.split_options`: a unit's own rule, such as Combat Squads, or a TRANSPORT of the list, one
unit per copy) and makes the split list (`Engine.split(army, {index: rule})`: each chosen unit
replaced in place by "X (1/2)" / "X (2/2)", points shared by model count, `UnitSpec.split` marking
them). `split_list(engine, saved, choices)` is the `SavedList` the windows show: the same file and
link, the split units' labels; choices UWUr no longer offers are dropped, none means the list itself.
The choices are indices in the list as saved. The **Split Units** button (`ui/split_dialog.py`: a
tick box per unit with one option, a choice of rule or none with several; transports say how many
the list has; choices a transport can't cover are refused) sits next to the army's eye in the Auspex
and the Optimizer. The Auspex keeps its choice per side for the window's life (it goes with its list
on a swap; the side's panel is made again, its first unit selected). The Optimizer saves it in the
test plans' file (`PlanStore.splits` / `set_splits`, the `__splits__` entry, keyed by list file and
role); tests stay keyed by unit label, so each half has its own. A run's splits go with its results
into the army plan (`SavedPlan.splits`, `splits_of(role)`), and the Field Holomap builds its rosters
from the lists split as that plan's run had them (none without a plan). A saved game keeps the splits
its units were placed with: another split, and its units are not put back (their rows are other
units).

## Engine rules

The rules engine is UWUr's: how it resolves an attack (11th edition), and what it does and doesn't
model, are in its `docs` (`api.md`, `encoding.md`, `decisions.md`, `questions.md`).

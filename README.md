# Command Center 40K

A desktop companion for Warhammer 40,000 (11th edition). Drop in two army lists and it helps you
answer the questions that come up before and during a game: *what does this unit actually do to
that one? Who should shoot what? Where do I deploy? How is this mission going to score? And
what's the score right now?*

- **Know how your disposition scores.** Every Force Disposition against every other, with the
  primary mission each side plays. Tick how you expect a game to go, round by round, and see at
  a glance which matchups are your hardest and which your easiest, going first or second.
- **Know the attrition of your matchup.** Any unit against any other, or your whole army
  against theirs: the damage to expect, the models it kills, the odds of wiping a unit out, and
  from there who should be sent at what.
- **Bring it all to the table.** The matchup's battlefield layouts, with your units to drag
  into their deployment zones: their moves and charges, their lines of sight, the targets your
  plan gave them, and a score sheet that follows the game.

It runs on your own computer, comes with the rules of every faction (UWUr's database, with the
rules encoded so the simulations apply them), fetches the missions by itself, and remembers your
work between sessions.

![The launcher](assets/screenshots/launcher.png)

## Getting started

**On Windows, nothing to install:** download `CommandCenter40K-windows.zip` from the
[latest release](https://github.com/ErestorX/CommandCenter40K/releases/latest), unzip it where
you like and double-click `Command Center 40K.exe`. Windows may warn about an unknown
publisher the first time: **More info**, then **Run anyway**. Your lists and saved work stay in
that folder.

**On a Mac (Apple Silicon), nothing to install either:** download `CommandCenter40K-macos.zip`
from the same page, unzip it and move `Command Center 40K` to your Applications folder. The app
isn't signed with an Apple developer certificate, so macOS refuses to open it the first time:
open **System Settings › Privacy & Security**, scroll down and click **Open Anyway**. Your lists
and saved work are in `~/Library/Application Support/Command Center 40K`.

**The key:** the army rules come from UWUr, whose database is encrypted. The first time, the app
asks for the key you were given: paste it, it is checked and remembered (in `user_data/`), and
not asked again.

On both, when a new version is out, the app offers to install it at start-up: say yes and it comes back updated, with your lists and saved work as they were.

**From the source:** you need a recent Python 3 (it is developed on 3.14); its windows are made
with Qt (PySide6), and its rules come from [UWUr](https://github.com/ErestorX/UWUr), which the
first line below installs (with git). UWUr's key is asked for at the first start, as above (or
UWUr finds it by itself in `$UWUR_KEY`, the file named by `$UWUR_KEY_FILE`, or `~/uwur.key`).

```bash
pip install -r requirements.txt
python main.py                 # or double-click run_app.bat
```

The app comes with two small demonstration lists, DemOrks and TestMarines, and with work
already saved for them (Optimizer tests, an army plan, Estimates), so every tool has something
to show straight away.

The first time it starts, the app downloads the mission deck (from Wahapedia) and the
battlefield layouts: give it a minute. After that it checks for new ones once a day at start-up,
and simply carries on with what it has if you are offline. The army rules come with the app.

**Coming from an earlier version?** The app no longer reads Wahapedia's army data, nor the
NewRecruit text exports: add your lists again from their NewRecruit link (below). The `.txt`
files in `lists/` are no longer used and can be deleted. The downloaded data now lives in
`mission_data/`: at its first start the app moves the missions and layouts there from
`wahapedia_data/` and deletes the army data it no longer uses.
The Engagement Optimizer's tests of hand-picked modifiers can't be carried over either: a unit
that had some starts again from a single test.

### Bringing your lists in

Lists come from [NewRecruit](https://www.newrecruit.eu), by their share link. In the launcher,
click **Add...** and follow the note in the dialog:

1. In NewRecruit, when the list is finished, open the list's menu, then **Share**
2. Copy the link (`https://www.newrecruit.eu/app/list/...`)
3. Paste it in the dialog, and give the list a new name

The app fetches the list and keeps it: it loads the same way afterwards, offline too. Changed
the list in NewRecruit? Select it and click **Update**: it is fetched again from its link. The
launcher's preview says if anything in the list didn't match UWUr's data, or if its points differ.

![Adding a list](assets/screenshots/add-list.png)

Your lists come first in the launcher; the two demonstration lists are under them, tagged
**[DEMO]**. To remove one of your own lists, select it and click **Delete...**: its file goes to
your system's bin, and what the app had saved for it (its tests, its army plans, its games) is
removed with it. The demonstration lists can't be deleted.

The list is saved next to the others (in `lists/`) and selected straight away. Pick an attacker
and a defender, the **⇄** button swaps them, then choose a tool.

One thing worth knowing: the mission tools read the list's Force Disposition (Take and Hold,
Purge the Foe, Disruption, Reconnaissance or Priority Assets), so make sure the list has one in
NewRecruit.

## The tools

### Armies Auspex - one unit against another

Pick a unit on each side and see what happens when one attacks the other: the damage to
expect, the models it kills, the odds of wiping the unit out, and the whole spread of outcomes
rather than just an average.

![Armies Auspex](assets/screenshots/armies-auspex.png)

- A unit fights with the Leader and Support characters its list attaches to it. Switch between
  Shooting and Fight.
- The units' own rules, their army's and their detachment's are applied for you. Each side
  shows what else matters in this matchup, to tick: the board state (*remained stationary*,
  *charged*, *in cover*, *on an objective*...), the optional rules being used, the rules' choices
  (a Combat Doctrine, an Order...) and the stratagems that change the attack. Give the distance
  to the target: weapons out of range don't fire, and half-range rules apply when close enough.
  *Engagement* means the units are engaged: infantry shoot only their Close-Quarters weapons,
  monsters and vehicles shoot everything at -1 to hit, Blast weapons can't fire. The fight phase
  is always at Engagement. Each model shoots either its pistols or its other guns: tick a weapon
  to choose that type for the whole unit. A Hunter weapon (melta rifle, thunder hammer...) is one
  entry: it uses its Hunter profile against monsters and vehicles by itself.
  Each stratagem shows its cost ("Command Re-Roll · 1 CP"); hover an option to read its rule (a
  stratagem's timing, and how long it lasts, too). The numbers update as you tick. A weapon that
  doesn't fire says why when you hover it.
- Other units of the same list can help: each side lists the units whose auras and abilities
  can change this fight (the Incursors' *Divinator-class Auspexes*, a Warboss's aura...). Tick
  one and its rules join the duel, taken to be within range; what they need (a target they
  have *scanned*, an ability being used) then shows with the other options. Every effect
  comes from a rule or a stratagem of the lists: there are no hand-made buffs.
- Untick weapons you wouldn't fire, drag the attacker's weapons to change the order they fire
  in, and drag the defender's models to change who takes the wounds first, model by model
  (identical models share a row: the Intercessor with the grenade launcher has one of its own),
  and pick the character Precision attacks go to. After each duel the defender's table shows
  the order UWUr used (the rules keep models of one profile together, and characters last) and
  each model's chance to survive. The table under the chart follows the firing order; hover a
  weapon to see the rules applied to it.
- The little eye icons open the army's rules, detachments and stratagems, or a unit's
  abilities, each saying whether the simulation applies it fully, in part or not; a stratagem
  the simulation doesn't play says what it does instead ("it acts on: movement, charges").
- **Split Units**, next to the army's eye: the units that can be split in two in the Declare
  Battle Formations step, by a rule of their own (Combat Squads, Let Loose the Wolves...) or by a
  transport of the list (a Venom splits one Kabalite Warriors unit). Tick the ones to split (or
  pick the rule, when a unit has several); they become "Kabalite Warriors (1/2)" and "(2/2)",
  their points shared by model count. Nothing is split unless you ask.

### Engagement Optimizer - every unit against every unit

The Auspex, for whole armies. Tick the units you care about, give each a few "tests" (a
selection among what the Auspex would offer it: *remained stationary and Command Re-Roll*, *in
cover*, *charged, at 6"*, *with the Incursor Squad, scanned*...), press **Cogitate**,
and it plays every attacker test against every defender test.

That is **your swing**. **Their swing** (the switch in the middle) is the same the other way
round: tick his units and give them attacker tests, and your units defender tests, so that his
attack on you is as considered as yours. Until you do, his units attack with nothing selected
(charging if they are better in melee than at shooting) and yours defend with nothing selected.

![Engagement Optimizer](assets/screenshots/engagement-optimizer.png)

The results window then answers the practical questions:

- **Army plan**: what each army does to the other. Each side swings twice: your units at his,
  then again at what that left of them; his units at yours, as if you had never struck first,
  then again at what that left. A 2nd swing counts for two thirds of the 1st. In a swing every
  unit gets a target to shoot and one to charge; the attacker spends its CP on offensive
  stratagems where they change the most: 3 CP, and 1 more for the 2nd swing, each stratagem used
  at most twice in a swing and three times in both. Both players spend all they can on their 1st
  swing; the 2nd has what is left. The defender answers the same way with his
  defensive ones (Armour of Contempt...), where they hurt most. A stratagem that lasts (Instant of
  Grace) is played once for a unit's shooting and charge; one that lasts for one attacker (Armour
  of Contempt) protects from that attacker only. A charge counts for 70% and cover for 80% (50%
  for monsters and vehicles). A slider says what a unit is worth: its points, or what it removes
  of the other army in this game. These are all under **Settings**.
  The plan opens on its conclusions: what each side's swings remove, the plan in a sentence ("shoot
  their Boyz with your Hellblasters, then charge their Warboss with your Captain"), the enemy units that need
  attention (not dealt with, only with stratagems, or by a single unit of yours), your units at
  risk in his swings, and the kinds of units your army struggles with. Under them, the **Turn card**:
  your two swings as numbered orders, the shooting first, then the charges, with the stratagems and
  their CP, what the orders on each target do together, what the opponent may answer with, your units
  with nothing to do, and what to watch out for (**Copy** puts it on the clipboard as text, to paste or
  print). Then each side's swings as a map: your units on the left, theirs on the right, an arrow from each attacker to
  its target (blue to shoot, orange to charge; solid in the 1st swing, dashed in the 2nd) with the
  stratagems on it, and on each unit hit a bar of what is expected to be left of it, of what the
  1st swing removes (green on theirs, red on yours) and of what the 2nd removes (a darker shade),
  with its chance to be destroyed. Click a unit to read why,
  next to the map; the numbers behind it all are in the tables beside (their units, yours,
  profiles). The filters and the metric only show on the Matrix tab.
- **Matrix**: the attackers down the side, the defenders across the top, one glance for the good
  and the bad matchups, of your swing or of his (**Swing**). Click a cell for every test behind
  it, right-click to hide a pairing.

![The army plan](assets/screenshots/optimizer-army-plan.png)

![The matrix](assets/screenshots/optimizer-matrix.png)

Your tests are remembered for each list, and the army plan is saved too: the Field Holomap
uses it to draw who is aiming at whom. Units can be split here too (**Split Units**, as in the
Auspex): the choice is remembered with the tests, each half gets tests of its own, and the
Field Holomap splits the units the army plan was made with.

### Field Holomap - the table, before the game

Shows the primary mission each player gets from the two Force Dispositions, and the three
battlefield layouts of that matchup with their deployment zones, terrain and objectives.

![Field Holomap](assets/screenshots/field-holomap.png)

- Tick a unit in the roster to drop it on the boards, then drag it where you want it. Double
  click turns it. The units are those of the Optimizer's army plan: split if it split them.
- Select a unit and switch on what you want to see around it: how far it moves, advances and
  charges, its distance to each objective, its line of sight and weapon ranges, and the
  targets the Optimizer planned for it.
  With Charge on, each enemy unit shows the selected unit's chance to charge it from where it
  stands (after its move, with Movement on too), its own charge rules and re-rolls included.
  The Optimizer's targets carry what the plan expects: "1st · 50% · kills 25%".
- Select a unit, then right-click an enemy unit: under **Armies Auspex** the menu opens the duel
  between the two as they stand, either one attacking, shooting or charging (the distance edge
  to edge, the target in cover when its base is on terrain).
- Only interested in one layout? Press **Focus** on it, and it takes all the room (press it
  again for the others), or untick the others next to the legend.
- The mouse wheel zooms around the pointer; drag the ground (or with the middle button) to move
  around, double-click the ground to see the whole board again.
- **Shift + drag** measures, anywhere: from one unit to another it also gives the distance edge
  to edge, as the rules measure. Click or Esc to take the measure off.
- **Ctrl+Z** undoes what you did to the boards (a unit put on, moved, turned, its models...),
  **Ctrl+Y** does it again.

![One layout, larger](assets/screenshots/field-holomap-one-layout.png)

### Score Oracle - the score sheet

Opens from the Field Holomap and stays next to it during the game.

![Score Oracle](assets/screenshots/score-oracle.png)

- The primary mission is laid out line by line, as on its card: tick what you scored each
  round, or count with **- +** when it scores "for each...". No mental arithmetic.
- **+ Secondary** draws a secondary mission you haven't had yet; pick the points from the
  drop-down, or **x** when you discard it.
- It knows the caps (15 points a round, 5 per secondary, 45 over the game). You can still enter
  more: a **!** shows where points are going to waste.
- Command points gained and used per round, with what you have left.
- The result at the top is the WTC 20-0 score.

### Disposition Cogitator - thinking about matchups

This one needs no list. It lays out every Force Disposition against every other, with the
primary mission each side plays.

![Disposition Cogitator](assets/screenshots/disposition-cogitator.png)

Click a matchup to show its **Estimate** to the right of the matrix: the two primary missions
side by side, where you tick how you expect the game to go round by round, above the three
layouts of that matchup. Battlefield Dominance's is there when the Cogitator opens.

![An Estimate](assets/screenshots/estimate.png)

- There is an Estimate for each player going first: switch at the top of the Estimate.
- Everything is saved as you go, and the circles on the matrix colour themselves from your
  Estimates, from red (your hardest matchups) to green (the easiest).
- On game day, **Import Estimate** in the Score Oracle fills the score sheet with the Estimate
  of the matchup you are actually playing.

### Faction Review - one faction, and what wins with it

This one needs no list either. Pick a faction (and its sub-faction, for Space Marines' chapters
or other books) and browse it in two tabs, with its meta analysis always in the right third:

- **Rules & detachments**: the army rules, then each detachment (with its Detachment Points, the
  most first) with its rules, enhancements and stratagems.
- **Datasheets**: every unit of the faction by category (Epic Hero, Characters, Battleline,
  Infantry, Beast, Swarm, Mounted, Monster, Vehicle, Dedicated Transport, Fortifications, then any
  other), the cheapest
  first, to filter by name or keyword, with its profiles, weapons, abilities, composition, points
  and keywords.
- **Meta analysis**: what tournament results of the faction say, from the app's **meta
  database**. **Update** fills it from two sources:
  - **Grimstat** ([grimstat-corpus](https://github.com/N041M/grimstat-corpus), on GitHub): every
    player's result at the Best Coast Pairings and Tabletop Herald events Listhammer collects, with
    the lists of those who went undefeated or lost once.
  - **MiniHeadQuarters** ([miniheadquarters.com](https://miniheadquarters.com)): the results and,
    at most events, every list of its Warhammer 40,000 solo events since the 11th edition (mostly
    French), read one page a second.

  The first Update creates the database: it downloads the app's own PostgreSQL (about 25 MB,
  150 MB once unpacked, in `user_data/meta/pg`), then reads everything (about four minutes:
  some 85,000 results and 11,000 lists). Later updates only add what is new (half a minute).
  The server runs while the app does, on your computer only, and stops when you quit.

  The button beside Update opens a calendar (ISO week numbers down its side): click a day, and
  the analysis keeps the results from that day's week on (a balance update changes the meta);
  **All dates**, under it, takes them all. Lists you pasted in earlier versions are kept in the
  database. The Lists tab shows where each list came from; double-click one for its event.
  Thirty results or more make a sample worth reading. **Trends** follows the faction month by month (its results,
  win rate, and how often its most played detachments are picked); **Factions** ranks every
  faction of the period by results, with its share and win rate (double-click one to show it).

  Every detachment and unit the analysis names is clickable (a bar, a row, an archetype's units,
  a list's or a month's detachments): the window shows it on the left, its rules or its datasheet.
  A combination of several detachments offers a menu of them.

The detachments and Force Dispositions are bar charts: how often each is picked, its win rate
over it, and a dashed line at the faction's win rate (hover a bar for its numbers). Under the
detachments, the five most played combinations of detachments worth 3 DP (a 3 DP detachment on
its own counts as one). They are ordered, and the units ranked, by **success**: the share of the
faction's wins earned by the lists that chose them. It is how many players chose it (whatever
they scored) times how well it did against the faction's average: a choice everyone plays and
that wins as often as the rest scores its popularity; a rare one that wins far more can still
rank high. A win rate over few games is pulled towards the faction's average, so a single 5-0
doesn't top the table, and a draw counts as half a win. In their own tab, the two most
successful **archetypes**: the lists grouped by detachment and units, each summed up as one list
(its core units, its flex picks, its usual Force Disposition and its best result).

Sites publish the best results' lists more than the others', so each table counts the results
that say (their detachments, their units) as standing for all the results of the same record:
a 3-0 list weighs as much as 3-0s are common, not more. Where only the winners' lists are known
(Grimstat), the Units tab says so: its units are what the winners play.

### The Servitor - ask about rules, lists, the meta and your game

The Servitor is an assistant you talk to in **Claude** (Claude Code, or Claude Desktop), on your own
Claude subscription. It answers from the rules (core rules with their numbers, FAQ and errata,
datasheets, stratagems, missions), from UWUr's simulation, from the meta database, and from what
Command Center shows: your lists, the duel in the Auspex, the Optimizer's plan, the game on the
Holomap. It can also ask the app to do things: open a duel in the Auspex, show a datasheet in the
Faction Review, add an Optimizer test, place a unit on the Holomap. Each time, a small window asks
you first, and nothing happens unless you accept.

- **Ask the Servitor**, at the top of every window (or **Ctrl+Shift+S**), opens a Claude Code session
  told where you are ("I'm in Command Center's Armies Auspex: Boyz vs Intercessor Squad").
- Setting it up, once: the Servitor is its own project,
  [WarhammerServitor](https://github.com/ErestorX/WarhammerServitor). Clone it, create its virtual
  environment and install it (`pip install -e .`, and UWUr with the same key as this app), import its
  data (`servitor fetch --import`, `servitor fetch-rules --import`, `servitor fetch-factions --import`),
  then run `servitor setup`: it registers the Servitor with Claude Code and Claude Desktop, and tells
  Command Center where it is.
- Command Center answers the Servitor while it runs, through a connection open to your own computer only;
  when it isn't running, the Servitor starts a window-less part of it to read your saved work and the
  meta.

## Good to know

- Nothing leaves your computer: lists are in `lists/`, your saved work in `user_data/` (on a Mac,
  both in `~/Library/Application Support/Command Center 40K`). The Servitor, an assistant you talk
  to in Claude (Claude Code or Claude Desktop), reads the app through a connection open to your own
  computer only: what you ask it, and what it reads to answer, goes to Claude as any chat does.
- The numbers come from a simulation (thousands of dice rolls per matchup), so they are very
  close to the true odds but can move by a decimal from one run to the next.
- Not every special rule is simulated: the rules windows (the eye icons) say which ones are, in
  full or in part.
- Each tool has a **← Command Center** button to come back and pick other lists.

Curious about how it works, or want to add a tool? The technical notes are in
[command_center/README.md](command_center/README.md).

## Credits

Army data, rules and stratagems from UWUr, the rules engine this app is built on, which imports
them from [Wahapedia](https://wahapedia.ru); missions from Wahapedia; battlefield layouts from the
Event Companion via [Rapid Ingress](https://rapidingress.com). Rules, names and stats are © Games
Workshop. This is a fan-made tool, not affiliated with Games Workshop.

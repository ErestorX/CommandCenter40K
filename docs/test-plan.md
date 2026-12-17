# Command Center 40K: large-scale test plan, user-experience audit and the Servitor

Written 2026-12-17, on v2.1.1 (UWUr `80bb27f`). Five parts:

1. **The test base:** generated lists for every faction view: UWUr's corpus (`UWUr/corpus/`, `tools/make_corpus.py`).
2. **The campaign:** how to test the app from a user's seat, in what order, and how to report.
3. **The Armies Auspex checklist:** everything to look at in every UWUr representation and in the display,
   organised by the kinds of errors already fixed.
4. **The audit:** the pain points of the Auspex, the Engagement Optimizer and the Field Holomap, and what
   the Optimizer knows that the Holomap should show.
5. **The Servitor:** a draft of an agent in the app that the user can ask about rules, datasheets, the meta,
   strategy and tactics.

UWUr's side of the same plan is in `UWUr/docs/test-plan-from-command-center.md` (written by the UWUr
session at the same time). It covers what UWUr should test itself: invariants over every datasheet, the
"inert rule" sweep, the checks on `options()`, golden numbers, and the API a rules agent needs.
Where the two overlap, this document points there.

---

## 1. The test base: generated lists

### 1.1 What they are

**Update (same day): UWUr now owns the generator.** `python tools/make_corpus.py` in the UWUr repository
(`uwur.testing.corpus`, published at UWUr `e49deb6`, which the app now pins) writes **591 lists for the 34
views, plus `corpus/_panel/`** (the target panel of 2.2) into `E:/Developement/UWUr/corpus/<view>/`, in
about 35 seconds. The app's interim script and its `test_lists/` folder were removed. What follows
describes the first version; UWUr's adds:
- "Max size N" lists, at the largest model counts;
- "Stepped points" lists, with 3 copies of tiered datasheets;
- "Split units" lists, with the splittable units and their transports;
- supporting units in `ArmyList.support` on the detachment lists;
- units picked by UWUr's own eligibility (a stratagem's TARGET as `options()` reads it).

1,877 datasheets are covered, and all 4,490 units fire in both phases. All 599 files load in the app.

Load them with the launcher's **Browse...**. They are not in `lists/`, so the launcher's own picker and the
demonstration lists stay as they are. Each file is the app's own list format, `source: ""` (built by hand,
no NewRecruit link).

Lists come in two kinds:

**Detachment lists.** One per detachment of the view, named after it ("05 Frenzied Host.json"). Each is
made to bring out the most interactions between the detachment and the datasheets it names:

- **Enhancements.** Every enhancement of the detachment is given once, to a CHARACTER UWUr says is eligible
  (`Engine.enhancements(view, [detachment], datasheet)`). Different characters are preferred, and so are
  the ones the detachment names most.
- **Keywords.** The keywords in capitals are collected from:
  - the detachment's rules;
  - its stratagems' TARGET, WHEN and effect texts;
  - its enhancements' eligibility.

  Each datasheet scores by the keywords it has, and a keyword weighs less the more of the view's datasheets
  carry it. The faction's own keyword names nearly every datasheet, so it weighs nothing. The 10 best
  non-characters and 2 more characters are taken: the units that ADEPTUS ASTARTES INFANTRY, MONSTER,
  DAEMONETTES or FLY stratagems are written for.
- **Leaders.** Every character that can lead is attached to a bodyguard it can lead (`Datasheet.attachments`).
  The list's own bodyguard is used when it has one; otherwise one is added. "While leading" rules and
  enhancements are then in play.
- **Force Disposition.** One the detachment allows, taken in turn so that the lists vary. The Field Holomap
  and the Cogitator then get every disposition pairing.

**Coverage lists.** "Coverage N", in lists of 10 under the view's first detachment, holding every datasheet
no detachment list took. Coverage lists carry no enhancement.

**Every datasheet of every view is in at least one list.**

**Unit sizes and loadouts.** Units are at their smallest size. Their first model of each type carries its
default wargear **plus every weapon its datasheet's wargear options name for that type** ("armoury"
loadouts). The rest of the unit keeps the default.
- So every option weapon is fired somewhere, next to the default ones.
  - Example: an Intercessor Squad shoots Bolt Rifle, Hand Flamer, Plasma Pistol and Grenade Launcher; its
    Sergeant also carries Chainsword, Power Fist, Power Weapon and Thunder Hammer.
- **This is deliberately not legal.**
  - No points limit, several "replaced with" options at once.
  - UWUr doesn't check wargear: its options are text. The UWUr plan proposes structured wargear options,
    which would make legal "max loadouts" possible.
- **What these lists are for:** testing that every rule and weapon is represented, not playing.

### 1.2 Checked so far

Every list loads as the app loads it (`lists.store.load_list`). All 3,968 units build, and each fired at
the TestMarines Intercessors in both phases: **7,936 duels, no error**.

One finding came from building the lists. **22 enhancements have no datasheet UWUr finds eligible**:

| View | Detachment | Enhancements | Eligibility |
|---|---|---|---|
| Aeldari | Corsair Coterie, Eldritch Raiders | all 8 | ANHRATHE (no Anhrathe datasheet in the view); Pirate Prince → PRINCE YRIEL |
| Chaos Knights | Houndpack Lance | 4 | WAR DOG (none found) |
| Chaos Space Marines | Pactbound Zealots | 4 (Eye of Tzeentch...) | HERETIC ASTARTES TZEENTCH / SLAANESH / NURGLE / KHORNE: a Mark of Chaos is a keyword *choice* (`UnitSpec.keyword_choice`), not tested by the eligibility check |
| Astra Militarum | Steel Hammer | 3 | ASTRA MILITARUM TITANIC CHARACTER |
| Death Guard | Contagion Engines | Parasitic Woe-Reaper (an Upgrade) | CONTAGION ENGINE |
| Space Wolves | Gravis Siege Force | Narthecis Gauntlet | APOTHECARY BIOLOGIS |
| Tyranids | Subterranean Assault | Trygon Prime | TRYGON |

**Fixed in UWUr `e49deb6` (21 of 22).** Narthecis Gauntlet stays unusable: Space Wolves have no Apothecary
Biologis. The fixes:
- muster-time keywords (`UnitSpec.keywords`): CHARACTER for Steel Hammer's TITANIC and Houndpack Lance's WAR DOG
  units, a Mark of Chaos for Pactbound Zealots (whose Marks now test the unit's keyword, no longer
  `selections["Marks of Chaos"]`);
- "<KW> unit only" enhancements as Upgrades;
- keywords a detachment grants counted;
- named datasheets allowed "unless otherwise stated".

The diagnosis, as it was:

- **Steel Hammer, Houndpack Lance.** The detachment's KEYWORDS section lets the player give CHARACTER to
  TITANIC / WAR DOG units while mustering, and UWUr doesn't read muster-time keyword grants.
- **Pactbound Zealots.** The Marks of Chaos are a keyword choice the detachment imposes, and the
  eligibility check ignores it. The generator will also have to pick the Mark when it gives the enhancement.
- **Corsair Coterie, Eldritch Raiders.**
  - "ANHRATHE unit only" enhancements aren't marked as Upgrades, so they require a CHARACTER.
  - Pirate Prince names Prince Yriel, and the blanket EPIC HERO exclusion refuses it.
- **Still to diagnose:** Narthecis Gauntlet and Trygon Prime. Parasitic Woe-Reaper is to be checked again.

### 1.3 Limits, and where the generator should go

- **Not covered:**
  - units at their largest size, or several copies of a datasheet (stepped points);
  - the second and later enhancements of a character;
  - two-detachment lists;
  - supporting units in `ArmyList.support`;
  - Split Units choices.

  The campaign (section 2) covers them by hand, and a second generator pass could add them:
  - a "max" variant at the largest size;
  - 3 copies of every tiered datasheet;
  - the DP combinations of the meta database's most played pairs.
- **The generator is UWUr's** (done): UWUr owns eligibility, targeting and wargear, and both projects test
  the same lists. Of the gaps above, UWUr's corpus already has max sizes, stepped points, supporting units and
  splits.

---

## 2. The campaign

### 2.1 Order

Each pass has an exit criterion. A pass ends when its findings are filed, not when they are fixed.

| Pass | What | Lists | Exit |
|---|---|---|---|
| **P0 smoke** (automated) | Load every list, build every unit, fire every unit in both phases, `options()` for every unit against a panel of 6 targets, `support_options` for every unit. | all 478 | no exception. A census of what is offered per unit is saved: it is the baseline the next passes compare against. |
| **P1 Auspex, one detachment per faction** | The checklist in section 3 on every unit of one detachment list per view, against the target panel (2.2). | 34 lists | every check done once on every faction |
| **P2 Auspex, every detachment** | Section 3.4 (stratagems, enhancements, detachment rule) only, on every detachment list | 444 lists | every stratagem and enhancement of the database seen once: offered or not, does something or not |
| **P3 coverage** | Sections 3.2, 3.3 and 3.6 on the coverage lists: profiles, weapons, abilities | coverage lists | every datasheet seen once |
| **P4 Optimizer** | Two full lists per faction pair of the meta's top 8 factions; both swings; the plan explained (section 4.2) | 28 pairings | the plan matches what the Auspex says pairing by pairing (2.3) |
| **P5 Holomap** | Every Force Disposition pairing; units placed, rings, LoS, targets from the plan, Score Oracle | 25 pairings | section 4.3's checks |
| **P6 regressions** | After each UWUr update: P0 again, and the census diff read | all | no unexplained change |

P0 and P6 should be a script (`scripts/smoke_test_lists.py`): the check already run for section 1.2,
extended with the `options()` census and its diff. The census could live in UWUr's L4 checks instead. The
app's version tests what the app asks of UWUr, in the app's way: per side, per turn, with supporting units.

### 2.2 The target panel

A fixed set of defenders, chosen to cover the defensive rules. Every attacker in P1 to P3 is fired at each
of them:

| Target | Why |
|---|---|
| Intercessor Squad (TestMarines) | the plain MEQ: 2 W, 3+ save, T4 |
| Boyz (20) | horde: [BLAST], [TORRENT], many models, a Nob in the allocation |
| Custodian Guard | 2+ / 4++, FNP-like rules |
| a Knight (Knight Paladin) | TITANIC, damage reduction, [ANTI-VEHICLE], Hunter profiles, close-quarters shooting at a MONSTER/VEHICLE |
| Hive Tyrant + Tyrant Guard | MONSTER, a CHARACTER led unit, [PRECISION] |
| Leman Russ | VEHICLE, -1 Damage, [LANCE] versus a vehicle |
| a Necron Warriors unit with a Lord | reanimation rules (`fidelity` partial / none), a Leader's defensive rules |

UWUr's corpus has them: `UWUr/corpus/_panel/` (8 target units).

### 2.3 Cross-checks that need no rule knowledge

These catch most bugs without reading a single rule:

- **Auspex against Optimizer:** the duel A→B in the Auspex and the same pairing in the Optimizer matrix
  (the test with the same selections) give the same expected damage.
- **Swap sides:** after "Swap sides", each side's options and choices are the ones it had; B→A then A→B
  again gives the first numbers back.
- **Determinism:** the same duel twice gives the same expected values. Simulated values vary within their ±.
- **Monotony:**
  - ticking a stratagem that only adds (+1 to hit, re-rolls, Lethal Hits) never lowers expected damage;
  - ticking the defender's "In cover" never raises it;
  - a shorter distance never removes a weapon.
- **Bounds:**
  - expected damage ≤ the unit's total wounds;
  - models slain ≤ models;
  - the distribution of models slain sums to 100%;
  - "at least k" falls as k grows;
  - "Unit destroyed" equals "at least all models".
- **Totals:**
  - points removed ≤ the unit's points;
  - the list's points equal the sum of the units' points plus enhancements (stepped copies included).

### 2.4 A finding

Each finding is one line in a shared sheet: the list file, attacker, defender, phase, what is ticked,
distance, what is shown, what the rule text says should be shown, and a screenshot. It is triaged into one of:

| Class | Goes to |
|---|---|
| **App**: display, layout, input, a wrong label, a tooltip missing | the app's backlog |
| **UWUr representation**: a rule applied wrongly, not applied, offered when it shouldn't be, a wrong profile | a `UWUr/docs/request-*.md`, as today (never patched in the app) |
| **UWUr data**: a datasheet, points, keywords, base size or eligibility wrong compared with the source | the same, flagged "data" |
| **Not modelled**: `fidelity none` / `partial`, said so in the rule's notes | the inert-rule report (UWUr plan, section 4); the app badges it (3.8) |
| **Rules question**: the text is ambiguous | `UWUr/docs/questions.md`, with the ruling chosen |

---

## 3. What to look at in the Armies Auspex

Go through these for every unit of a P1 list, against the target panel. The errors already fixed come
first, by class. Each class came back more than once in a new form, so each gets its own checks.

### 3.1 Already fixed, and the shape a recurrence would take

| Class fixed | Where it came from | What to look at now |
|---|---|---|
| **Melee weapons:** every melee weapon fired at once; [EXTRA ATTACKS] not added on top of a chosen weapon | UWUr D56 | A model with several melee weapons offers them as one choice (Lucius: Blade of the Laer / Lash of Torment). The per-weapon results show **one** melee weapon per model plus its [EXTRA ATTACKS] ones. The armoury loadouts make this visible everywhere: a Sergeant with Chainsword + Power Fist + Thunder Hammer must fight with one of them. |
| **Re-rolls:** one die per pool, not per unit; Command Re-Roll on saves | UWUr D56 | Command Re-Roll offered to the attacker (hit, wound, damage) and to the defender (a save). Its gain is about one die, not a whole re-roll. |
| **Stratagem duration:** lasting stratagems not offered in later phases | UWUr `c92af53`, `509ba95` | A stratagem played in the Command phase, or "until the end of the turn", is offered in the Shooting phase and the Fight phase, and on the opponent's turn when its text says so. A one-phase stratagem isn't offered in the other phase. |
| **Keywords given by a stratagem** (Instant of Grace gives CHARACTER) | UWUr `509ba95` | Ticking it makes the unit's rules that test that keyword apply: the per-weapon tooltip lists them. |
| **Options only a stratagem tests** (Gene-Wrought Might's doctrine) | UWUr `c7eb109` | The choice or flag is shown even when no rule of the unit tests it, as soon as an offered stratagem does. |
| **Hunter profiles** used against everything | UWUr D54, app v2.1.0 | A Hunter profile is never a row to tick. Its weapon's tooltip names what it hunts. Against the Knight the Hunter profile fires, against the Boyz the standard one. Old test plans with a Hunter profile ticked still fire the weapon. |
| **[CLOSE-QUARTERS] / shooting while engaged** (24.07, 10.06) | UWUr D50, app | At ∞: pistols off when the unit has other guns. At Engagement: only [CLOSE-QUARTERS] for INFANTRY; everything at -1 to hit for MONSTER/VEHICLE; [BLAST] never. Shooting a target engaged elsewhere: only at a MONSTER/VEHICLE. Ticking a pistol selects pistols for every model. |
| **[LANCE] on the charge**: "Has charged" not turning it on | app | Ticking *Charged* gives +1 to wound on [LANCE] weapons in the Fight phase only. |
| **Enhancement weapons** (Imperium's Sword) | app | The enhancement's weapon is in the weapons table of the character with it, and only there. |
| **Chapter datasheets** (Black Templars Impulsor), "(Upgrade)" labels | app | The chapter view lists the chapter's own datasheets. An upgrade enhancement shows as a label, not a weapon. |
| **Model lines named differently** from the datasheet | app | Lists from NewRecruit: every model line finds its datasheet model. The models table has no "unknown" row. |
| **Precision target, allocation order, CHARACTERs last** | UWUr, app | The defender's allocation table puts CHARACTERs last. Dragging a row changes the simulated survivals, not the expected damage. The Precision drop-down lists only CHARACTER models. |
| **Stepped points** (1st-2nd / 3rd+ copies) | UWUr D46 | A third copy shows its higher cost in the unit's points and in "pts removed". |
| **Lent rules:** naming, double lending | UWUr D49 | A supporting unit's rule shows as "Rule (Unit)". An aura two supporting units have is lent once. A unit's own copy of the rule isn't lent again. |
| **Choice scope / window** (Combat Doctrines: army, once a battle round) | UWUr D55 | An army-wide choice made on one unit is the same on all its units. A per-unit choice isn't. |
| **BEAST / BEASTS** and per-model unit types | UWUr D52 | Anti-BEAST, Anti-MONSTER and the like hit a unit whose type is per model correctly. |
| **Split Units** | UWUr D53, app | "X (1/2)" and "X (2/2)" share the points by model count. The first half keeps the leader and the enhancement. A TRANSPORT split covers one unit per transport. |
| **A Leader whose bodyguard is gone** | UWUr D55 | In the Optimizer's second swing: "while leading" rules stop. |
| **Extra effects** (hand-made buffs) | app, by the user's rule | Nothing is offered that doesn't come from a rule or a stratagem of the two lists. No "Extra:" in any tooltip. |

### 3.2 The unit and its models

- **Units table.**
  - A unit's label names its attached characters ("Librarian + Intercessor Squad").
  - The models count includes them.
  - Its points include their enhancements and the copy's tier.
  - Two units of one datasheet are "X #1", "X #2".
- **Models table.**
  - One row per model profile.
  - CHARACTERs starred and listed last.
  - M, T, Sv, Inv and W as the datasheet gives them, with the unit's own rules applied: compare with
    `profile()`, Faction Review's datasheet, and the source.
  - Per-model keywords (a Sergeant's different T or Sv; Leagues of Votann's per-model wargear
    characteristics).
- **The eye** (rules window).
  - Every ability of the unit, its attached units', its army's and detachment's rules, and its enhancement
    is listed.
  - Nothing of another detachment. Nothing of the other army.
- **Damaged state.** After an Optimizer second swing, a unit's state (models lost, wounds on a model) shows
  in the Holomap and in the plan as UWUr returns it.

### 3.3 The weapons

For each weapon row:
- **Profile.** Range, A, Skill, S, AP and D are the datasheet's. Dice are written whole: "D6+1", "2D6", never
  truncated "D3...". Abilities are in brackets, with their numbers (Sustained Hits 2, Anti-INFANTRY 4+,
  Melta 2, Rapid Fire 1).
- **The `#` count:** how many models carry it. Armoury loadouts make it 1 for the option weapons.
- **Several profiles** (frag / krak, standard / supercharge):
  - one at a time;
  - the best against this target by default (UWUr's choice);
  - the user's pick kept when the target changes.
- **Hunter profiles** (3.1).
- **Range against distance.**
  - At 12" a 24" Rapid Fire weapon gets its extra attacks, and a Melta weapon its extra damage.
  - At 30" a 24" weapon is left out, and the results say so.
  - At ∞ no half-range rule applies.
- **[BLAST]** against the 20 Boyz: +4 attacks. Against a single model: none. Never at Engagement.
- **[TORRENT]** auto-hits; **[INDIRECT]** off unless ticked; **[HEAVY]** with Remained stationary;
  **[ASSAULT]** with Advanced; **[TWIN-LINKED]** re-rolls wounds; **[PRECISION]** follows the Precision target;
  **[HAZARDOUS]** hurts the attacker, not the target (if it isn't modelled, it should say so); **[ONE SHOT]** fires once; **[PSYCHIC]** goes with the
  rules that test it; **[IGNORES COVER]** against a defender in cover; **[LETHAL HITS]** / **[SUSTAINED
  HITS]** / **[DEVASTATING WOUNDS]** follow the crit rules (and their interplay with the defender's FNP and
  damage reduction).
- **Firing order.**
  - Dragging a row changes the order of the per-weapon results and the simulated distribution, not the
    expected damage.
  - "Reset order" restores UWUr's.
- **Phase.**
  - The Shooting phase lists ranged weapons, the Fight phase melee weapons.
  - A unit with no weapon in a phase shows a clear message, not an empty result.
  - Fortifications and TRANSPORTs with no weapons are the cases to check.

### 3.4 The situation: flags, optional rules, choices, stratagems

The heart of the representation. For each option offered, on each side:

1. **Its source is in the lists.** Hovering shows the rule's text and where it comes from (unit, army,
   detachment, enhancement, stratagem, lent). No option without a tooltip.
2. **It belongs to its side.**
   - The attacker's board states (charged, stationary, advanced) are on the attacker's panel; the target's
     (in cover, on objective) on the defender's.
   - A state only a lent rule tests goes with the side it is lent to: the attacker's Incursors scan the
     target.
3. **It is offered when it can matter.**
   - In the phase, in the turn (`Conditions.turn`).
   - A stratagem usable only in the opponent's turn isn't offered to the attacker in its own Shooting phase.
   - Every stratagem of the detachment that changes attacks appears on the units it targets (P2: every
     detachment list) and not on the others: its TARGET keywords.
4. **It does what its text says.** Tick it and compare the per-weapon row with the rule text:
   - to-hit and to-wound needed;
   - re-rolls;
   - crits;
   - AP and damage changes;
   - the defender's save, FNP, damage reduction.

   The per-weapon tooltip ("rules applied") must list it. **An option that changes nothing must say why**:
   - its condition isn't met (a keyword, a phase, a weapon type);
   - it isn't modelled.

   Today nothing distinguishes the two from "does something" (see 3.8 and the UWUr plan's `Engine.explain`).
5. **Choices.**
   - Every label is a real option of the rule.
   - "Model" choices list only eligible models (Epic Challenge: CHARACTER models).
   - An army-scope choice is shared (3.1).
   - A choice that lasts a battle round or a battle says so.
6. **Supporting units.**
   - The units UWUr says can change this fight are offered: auras, orders, marks, an enemy-scoped rule.
   - Ticked, their rules appear as "Rule (Unit)".
   - Their own optional rules and choices become options.
   - A defender's supporting units (a Lieutenant's aura) work the same way on the defender's side.
7. **Enhancements.** Every enhancement of the detachment lists is on a character (section 1). Check:
   - the character's rules window lists it;
   - its effect applies to the unit it leads when its text says "the bearer's unit", and to the bearer alone
     when it says "the bearer";
   - its weapon, if it gives one, is fired.
8. **Detachment rule.** Every detachment list's units show it in the rules window. Its condition (a
   keyword, a phase, an objective, a doctrine) is offered as a flag or a choice when it matters.
9. **What is kept.**
   - What is ticked stays when the unit or the phase changes, and is used for as long as it is offered.
   - Swapping sides takes each side's choices with its list.

### 3.5 The defender

- **Allocation rows.**
  - Identical models together, each CHARACTER alone, CHARACTERs last.
  - The order UWUr used shows after each duel.
  - Each row's chance to survive is between 0 and 100% and adds up with the models slain (the sum of
    survivals = models − models slain).
- **Precision.** "UWUr's choice" or a CHARACTER model. With [PRECISION] weapons the chosen character's
  survival drops.
- **Defensive options.** In cover, on objective, its stratagems (Armour of Contempt and the like) and
  optional rules. Each one lowers what the attacker does or leaves it unchanged with a reason.

### 3.6 The results

- **The three tiles** (expected damage, models slain, unit destroyed):
  - consistent with each other and with the bounds of 2.3;
  - "of 14 wounds" and "of 6 models" right for the unit with its attached characters;
  - points removed ≤ the unit's points.
- **The distribution.**
  - Bars sum to 100%, the "at least k" line falls, the mean marker sits at the expected models slain.
  - For a single-model target (a Knight) the chart should be about wounds, not models (today it shows
    0 or 1).
- **Per-weapon rows.**
  - In firing order, one per pool.
  - Att ≥ Hits ≥ Wnds ≥ Unsv for weapons without Sustained / Lethal Hits (with them, Hits can exceed Att,
    and wounds can come from hits without a roll).
  - The tooltip lists the rules applied.
- **Footer.** "N simulated attacks in Xs · rules applied: ...". Notes such as "not in this turn: X" or "out
  of range: Y" must be visible, not lost in a status line.

### 3.7 The cases most likely to go wrong

Take these on purpose, they have broken before or are complicated:

- **Units with an attached Leader and a Support character** (two attached units): both lend, both are
  allocated last.
- **Mixed-toughness units:** the toughness used is the majority's; a character attached doesn't change the
  bodyguard's T.
- **Units that split** (Combat Squads, a Venom's Kabalites) and their halves' points.
- **Monsters and vehicles** at Engagement: close-quarters rules and [BLAST].
- **TITANIC, Towering, Fortifications:** targetable, their own rules.
- **Psychic rules, Pain tokens, Yield Points, Battle Focus:** resources UWUr models as options or flags. Each
  must be an option, not silently absent.
- **Re-roll stacks** (a detachment's re-roll 1s plus a stratagem's full re-roll): never re-rolled twice.
- **Modifier caps** (+1/-1 to hit, the cap UWUr applies, `roll_mod_cap`).
- **FNP and damage reduction** against [DEVASTATING WOUNDS] mortal wounds.
- **Necron reanimation, Daemon returns, Sustained by Agony:** healing and returns are `fidelity none`. The
  Auspex should say "not modelled", not offer them as if they did something.

### 3.8 Display checks for the whole window

- Every option, weapon and rule has a tooltip, and every tooltip has the source name.
- No text is truncated without its tooltip ("Busta Rokkit Launcha - Sta...").
- Tables are as tall as their rows (no empty scroll areas), the situation box takes the rest.
- At 1280×800 and at 2560×1440 the three columns stay readable. Below 900 px the tables scroll.
- Dark theme contrast: greyed rows (weapons off) are readable but clearly off.
- A rule `fidelity none` / `partial` carries a badge "not modelled" / "partly modelled" with its note: the
  UWUr plan's `Engine.inert(view)` report gives it.

---

## 4. The audit: pain points

The audit is from the screenshots of v2.1.1 (`assets/screenshots/`), the code, and using the windows. Each
point says what the user feels and what would help. Priorities: **H** (blocks or misleads), **M** (slows or
confuses), **L** (polish).

### 4.1 Armies Auspex

**Reading the situation**

- **H. The options don't say whether they did anything.**
  - The user ticks *War cry*, *Close-Range Dakka* or *Force Dome* and has to compare numbers to know whether
    it applied, didn't apply (condition), or isn't modelled.
  - That is the single most frequent source of the bugs reported so far.
  - What would help:
    - a mark on each option after the duel: ✓ applied (with the weapons it changed), ○ condition not met
      (the condition), ✗ not modelled;
    - its marginal value: "+1.8 damage", computed by running the duel without it (UWUr's analytic duel takes
      ~23 ms: affordable for the ticked options).
- **H. The rules applied are a line in the footer.** "rules applied: More Dakka, [HEAVY]" is grey 9 pt text
  under the chart. It should be a panel of its own: per weapon, the rules applied, the to-hit / to-wound /
  save needed, re-rolls, crits. In effect, the worked example the UWUr plan proposes.
- **M. Stratagems show no CP cost, phase or duration.** UWUr's `Resource` has `cp`, `turn`, `lasts`. The tick
  box could read "Close-Range Dakka · 1 CP". A lasting one could say "(until your next Command phase)".
- **M. Board-state labels are jargon without their rule.**
  - Examples: "Riled up", "Snap", "Indirect", "Visible to friendly", "Plunging fire".
  - The meaning is only in the hover.
  - What would help: grouping by meaning (movement this turn, position, terrain, marks) and a short
    subtitle naming the rule that tests it ("Snap — Kustom Job").
- **M. Supporting units are a bare list of tick boxes.**
  - There's no indication of what each would lend before ticking.
  - What would help: the lent rules' names next to the unit (from `support_options`), greyed when out of the
    aura's range (the distance isn't asked today: "within any aura range").

**The weapons**

- **M. Weapon names and dice are truncated.** "Busta Rokkit Launcha - Sta...", "D3...". Profile names should
  wrap or drop the weapon's name on the second profile line ("— Standard", "— Hunter").
- **M. Rows the user can't use.**
  - The Hunter profile row is still drawn (greyed) next to the standard one.
  - The close-quarters pistol is greyed without saying why ("off: the unit has other guns at ∞").
  - What would help: a reason in the row, or not showing it.
- **L. "#" means two things.** In the weapons table it is the number of models with the weapon, in the
  allocation table the order. "Models" and "Order" would say it.

**The defender and the results**

- **M. "Survives 0.2 of 3" and "Intercessor (basic) ×3".** Fractions of models are hard to read. "≈ 0.2 of 3
  left (7%)" or a per-model bar would be clearer.
- **M. The distribution chart takes most of the centre**, and the per-weapon table, the most informative part,
  gets 3 rows' height.
  - Halve the chart.
  - For a single-model target show wounds, not "0 / 1 model".
  - Give the table the room.
- **M. No comparison.** The user tries one stratagem, then another, and has to remember the first numbers.
  What would help:
  - a "pin" button keeping the current result as a ghost bar and a ghost row, the next duel compared with
    it ("+2.4 dmg, +18% kill");
  - better, a "what each option is worth" table (all single toggles, analytic: under a second).
- **M. Charge odds are not shown** although UWUr computes them (`engine.charge`). In the Fight phase with
  *Charged* ticked, the chance to make a 9" charge (with the unit's re-rolls) belongs next to the result.
- **L. Points efficiency** ("points removed per 100 pts") exists in the Optimizer's matrix but not in the
  Auspex.

**Inputs**

- **M. Distance is a combo box of text** ('12"', ∞, Engagement). A slider with marks at the half-ranges
  and weapon ranges of the attacker, and Engagement at 0, would show when a band changes.
- **M. Long lists:** no filter. A 20-unit list scrolls. A filter box over the units table and keyboard
  navigation (↑↓ to move, Enter to select) would help.
- **L. No keyboard shortcuts anywhere in the app:**
  - Ctrl+1/2 for the phase;
  - Ctrl+S for "swap sides";
  - Ctrl+F for the rules window's find (only the rules panes have a find bar).

### 4.2 Engagement Optimizer

**Building tests (the heaviest input in the app)**

- **H. Tests are built one unit at a time, by hand.**
  - The demonstration's 6 attackers × 4 defenders already make 480 tests a swing. A real 2,000-point list
    has 10-15 units.
  - The user ticks, presses *Add test*, ticks again, for every unit and both swings.
  - What would help:
    - **test presets**, generated from what UWUr offers: "basic" (nothing), "each board state alone", "each
      stratagem alone", "everything favourable";
    - applied to all ticked units in one click;
    - "copy these tests to every unit of this datasheet / of this list".
  - The plan's variants (floor, twin) already show the app can derive tests. The same logic could propose
    them.
- **H. The cost of a run is unknown before *Cogitate*.**
  - "480 tests" doesn't say how long; the progress bar is a thin line.
  - What would help: an estimate from UWUr's measured times (~74 ms per duel at 4,000 trials, divided by
    the workers) and a time left while running.
  - Trials could adapt (fewer for tests whose result is settled: a 0% or 100% wipe) rather than a fixed
    5,000 the user can't judge.
- **M. The centre column wastes the room.**
  - A table repeating each unit's test count, under a long paragraph of explanation.
  - The room could show the test matrix to be run (units × tests, both swings) or a preview of the plan's
    inputs.
- **M. The tests' labels** ("Both · Nothing selected", "Fight · Charged") say what was ticked, not what was
  meant. User-named tests ("Turn 2 alpha strike") would be easier to read in the matrix's filters.

**The army plan**

- **H. The vocabulary is the model's, not the player's.**
  - *Value 277*, *swing*, *coverage*, *regret*, *edge*, *buff-dependent*, *overcommitted*, *answered*,
    *μ (points ↔ value)* are defined only in "How it works" (small grey text at the top right).
  - The conclusion line "Your swings remove 558 of their value · his swings remove 510 of yours" needs the
    definition of value to mean anything.
  - What would help:
    - percentages of the army ("you remove 62% of their army, they remove 57% of yours");
    - a tooltip on every term;
    - a plain-language summary first: "Your plan: shoot X with Y, charge Z with W. Watch out: their V kills
      your U 98% of the time".
- **H. The plan isn't a sequence of actions.**
  - The swings map is a picture of who hits whom, but a player wants, in order:
    - which units shoot what;
    - which stratagem on whom, at what CP;
    - what to keep back;
    - what to screen.
  - What would help: a "Turn card", one line per unit, numbered, printable or kept in the Holomap (4.3).
- **M. Inconsistent and gendered words:** "Their swing" (Optimizer), "His swings" (army plan), "he answers
  with 0 CP", "In his swings". "Their" / "the opponent" everywhere.
- **M. The swings map becomes a tangle.**
  - Six attackers make about twenty crossing curves.
  - Width encodes "what it does alone", which the eye reads as importance, while the faint dashed second
    swing hides under the first.
  - What would help:
    - selecting a unit dims everything not connected to it (today only the details change);
    - a toggle per swing;
    - straight lines in a bipartite layout sorted to minimise crossings.
- **M. The details panel is a text wall**, with "alone 2%", "removes 4%, destroyed 0%". Of what? The same
  facts as a small table (attacker, phase, removes, destroys, CP) would read faster.
- **L. Settings are folded and their effect unexplained.** Changing CP or the likelihoods and pressing *Make
  the plan* gives a new plan with no diff ("now X shoots Y instead of Z").

**The matrix**

- **M. One blue hue for every value:**
  - the dark cells' white text has low contrast;
  - a diverging scale around the median would show good and bad pairings at a glance.
- **M. Drop-downs are truncated** ("Total (Shooting + Figh", "Average of defender t"). They need to be wider,
  or have shorter labels.
- **M. The pairing detail** under the matrix:
  - shows 10 identical bars with long two-line labels;
  - identical results should be grouped ("8 tests: 3.1, the fight phase's");
  - the label should name only what differs.
- **L.**
  - No sorting of rows or columns by value.
  - No row and column totals ("what this attacker does on average", "how exposed this defender is").

**Workflow**

- **M. Two windows.** The results open in a window of their own, over the Optimizer. With a plan, the
  Auspex and the Holomap, the user juggles four windows. Tabs, or a docked results pane, would help.
- **M. A test plan doesn't travel.** Tests are per list file and unit label. Duplicating a list in NewRecruit
  and refetching under a new name loses them. "Copy the tests from list X" would keep them.

### 4.3 Field Holomap

**Is the map display ergonomic? Not yet, for play.** It is good for a quick look at a pairing's three
layouts. It is cramped for deploying and for following a game. The reasons:

- **H. Three boards at once, no zoom.**
  - At 1920×1080 each board is ~470 px wide for 44": about 10 px per inch.
  - A 32 mm base is 13 px, so labels are cut to "Red...", "Big Mek With Sh..." and "Captain + ...".
  - There is no zoom or pan (no wheel handling in `map_view`), and no way to make one board fill the
    window except unticking the two others.
  - What would help:
    - a **focus mode**: one board large, the two others as thumbnails that swap in on a click;
    - the mouse wheel zooming around the pointer, a drag on empty ground panning, "fit" on a double-click.
- **H. No free ruler.**
  - Distances are drawn from the selected unit to the objectives only.
  - The most frequent question at a table, "how far is this unit from that one?", has no answer.
  - What would help: a ruler (drag with the right button, or Shift+drag) measuring edge to edge between
    bases, as the rules measure.
- **H. No undo.**
  - A unit dragged by mistake, a model removed, a unit sent to reserves: none can be undone, except by doing
    the opposite by hand.
  - Ctrl+Z / Ctrl+Y over the game's changes, which are already saved per change, would be cheap.
- **M. Placement isn't checked.** Nothing says a unit is outside its deployment zone, within 9" of an enemy
  after arriving from reserves, or overlapping terrain it can't stand in. A red outline when a rule is
  broken would turn the map into a deployment aid.
- **M. No objective control.**
  - The objectives are drawn and distances measured, but nobody "controls" one.
  - Summing the OC of the models within range of each objective (UWUr has every model's OC: `profile`)
    would show, per objective, who holds it and by how much.
  - This is what the primary missions score, and it would feed the Score Oracle ("you control 3
    objectives") instead of the user ticking it.
- **M. The units' tokens say little.**
  - Colour is only the side.
  - A token could carry its role's badge (character, vehicle, monster) and its state: losses ("6/11" is
    there), battle-shocked, embarked.
  - Hovering gives the name and models. It could give the profile line (M T Sv W OC) too.
- **M. The left column doubles the mission text and the armies.** Two mission cards side by side are long
  and scroll. The two army tables take as much room as a board.
  - The mission could fold into its title and VP lines.
  - The army tables could be one table with a side column.
- **M. The options for the selected unit are at the bottom right**, far from the map they change. Movement,
  charge, targets and line of sight are toggled there, and their state isn't visible on the unit. A small
  toolbar over the boards, or the unit's right-click menu, would put them where the eye is.
- **L. Reserves strips** take a fifth of each board's height three times over. One strip shared by the three
  boards (reserves are the same units) would give the boards the room.
- **L. Random placement** puts units in odd spots each time. "Place in a line along the deployment edge" or
  "copy the placement of layout A to B" would save time.
- **L. Elevation** is ignored by line of sight (said in the README). Plunging fire, a ruin's upper floor and
  Towering need it. That is a bigger piece of work.

**What the Optimizer knows that the Holomap should show**

The Holomap already draws the plan's targets as arrows. It could show far more of what the Optimizer
computed, where the units stand:

1. **The odds on the arrows.**
   - Each target arrow labelled with what the plan expects: "1st: 49% kill · 11 dmg", taken from the
     plan's pairing.
   - When a unit is moved, the arrow could turn grey when the target is out of range or out of sight. Both
     are already computed: range rings, `sight.sees`.
2. **The charge odds.** From the selected unit to each enemy unit, the chance to make the charge at the
   current distance (`engine.charge`, the unit's re-rolls, a Command Re-Roll if CP remain). It could be
   written on the enemy token while the charge ring is on.
3. **The danger map.**
   - For the selected friendly unit, every enemy unit that can reach it this turn, by movement plus weapon
     range or by charge.
   - Each coloured by what it would do to it: the Optimizer's "their swing" numbers.
   - "Your Intercessors are in range of 4 units; the Wraithknight kills them 80% of the time."
4. **Threat ranges of the enemy.**
   - Each enemy unit's movement + longest range, and movement + charge, as faint zones.
   - The union shows where it is safe to stand.
   - This is what players measure by hand at deployment.
5. **The plan's values and statuses on the tokens.**
   - Each token gets a small value bar.
   - "At risk" (destroyed ≥ 50% in their swing) gets a red ring; "unanswered" enemy units get a mark.
   - The Optimizer's attention line becomes visible on the board.
6. **The second swing's state.** After a turn, "apply the expected losses of the 1st swing" could set each
   unit's models to their most likely state from the plan (`UnitState`). The second swing's arrows then
   match.
7. **The Auspex from the map.** A right-click on an enemy token, "Auspex: X → Y here", could open the duel
   with the distance (edge to edge), cover (a token in a terrain area) and *charged* filled in from the
   board.
8. **Stratagems and CP planned.** The plan's stratagems per unit, and the CP they cost, next to the Score
   Oracle's CP. "This turn's plan costs 3 CP, you have 2."

Points 1, 2, 5 and 7 are cheap: the data exists and only needs drawing. Points 3, 4 and 6 need the plan
to be queried per position, and an engine call per enemy unit when the selected unit moves. That is
affordable with analytic duels (~23 ms each) and a delay after the drag.

### 4.4 Everywhere

- **No keyboard shortcuts** in any window (no `QShortcut` in the code). Esc to close a popup, Ctrl+F to
  find, Ctrl+Z to undo, arrows in tables, Delete to remove a test.
- **Four main windows,** each full screen, each opened from the launcher. Going from the Auspex to the
  Holomap on the same lists means going back to the launcher. A tool bar to switch tools on the same lists,
  or tabs in one window, would help.
- **Help is prose in grey at the top of each window.** Once read, it takes the room for good. A "?" that
  opens it, and tooltips on the terms, would free the room.
- **The display font** (Caliban Angelus) on buttons and tabs is part of the look but hard to read at small
  sizes (in the screenshots, "Cogitate" and "Results" read like "Bogitate" and "Kesults"). Keep it for titles; buttons in the body font with the accent colour would
  read faster.

---

## 5. The Servitor: an agent in the Command Center

A panel the user opens from any window ("Ask the Servitor"), to talk about:
- rules and datasheets;
- the meta (the meta database);
- strategy and tactics for the lists and the game on the screen.

It answers from the app's data and engines, through tools, and says where each answer comes from.

### 5.1 What exists already

- **WarhammerServitor** (`E:\Developement\WarhammerServitor`) is the user's own project for this. Its
  `servitor-mcp` (stdio) server already offers:
  - rules search over the core rules, FAQ, errata and the mission deck (`search_rules`, `get_rule` by
    number);
  - `get_datasheet`, `get_detachment`, `list_detachments`, `get_points` (with history), `validate_army_list`,
    `rules_changes`;
  - mathhammer on UWUr (`mathhammer_duel`, `_sequence`, `_charge`, `_options`, `_unit`, `_list_matchup`,
    `_plan_targets`).

  Its roadmap's next steps are a strategy corpus (transcripts by creator, date, edition) and an eval set of
  about 40 verified rules questions.
- **UWUr** has the rules as data and the engine. Its plan proposes the tools an agent needs most:
  - `Engine.explain` (every rule in play, applied or not and why);
  - `search`, `targets`, `datasheets_with`;
  - rule and datasheet cards with their fidelity.
- **The app** has what neither has:
  - the user's lists, and the units selected in each window;
  - the Auspex's situation and result, the Optimizer's tests, results and army plan;
  - the Holomap's game (positions, distances, line of sight, losses, the Score Oracle's sheet);
  - the Cogitator's Estimates;
  - the meta database (standings, lists, archetypes, trends).

So the Servitor in the app should be a client of WarhammerServitor and UWUr, with tools of its own for
the app's state. It should not be a third rules database.

### 5.2 Architecture

```
Command Center (PySide6)
  ServitorPanel (a dock, any window) ── a worker thread (ui/worker.Task) ── signals ──> streamed text
     │
     └── servitor/agent.py   the conversation, the tool loop, the cost meter
           ├── Anthropic Messages API (anthropic SDK, streaming)
           ├── tools: rules      → UWUr (engine in-process) + WarhammerServitor (rules text, missions, points)
           ├── tools: meta       → MetaDB (the app's PostgreSQL)
           ├── tools: app state  → AppContext: lists, Auspex, Optimizer results and plan, Holomap game, Estimates
           └── tools: actions    → open / fill a window (asks the user first)
```

- **No Qt below the agent:** `command_center/servitor/` like `analysis/` and `deploy/`, testable without a
  screen.
- **The tool loop runs in the app.** The tools are local Python functions: UWUr, the database, the app's
  state.
  - The SDK's Tool Runner (`client.beta.messages.tool_runner` with `@beta_tool` functions) drives the loop.
    Its per-turn hooks give the approval gate the action tools need.
  - A hand-written loop is the alternative if the beta is unwanted.
  - The API's MCP connector can't be used for `servitor-mcp`: it needs a server reachable by URL, and
    `servitor-mcp` is a local stdio process.
  - Its tools are reached one of two ways:
    1. by importing the `servitor` package in-process (both are Python, on the same machine; simplest);
    2. by running `servitor-mcp` as a subprocess with the `mcp` client library and bridging its tools.

    The first is preferred. The second keeps WarhammerServitor's process separate if its dependencies
    clash.
- **Model:** Claude Opus 5.5 (`claude-opus-5-5`), with adaptive thinking.
  - **Effort per kind of question.** `low` for a lookup ("what's the save of a Wraithlord?"); `high` for
    strategy ("how do I play this list into Custodes on Take and Hold?").
  - **Fallbacks.** Opus 5.5 can decline a request (`stop_reason: "refusal"`). The server-side fallback
    (`fallbacks: "default"`) keeps the conversation going. Forced `tool_choice` isn't available on this
    model: the prompt and `strict` tool schemas steer instead.
  - **Model choice.** Cheaper models (Sonnet 5.5, Haiku 5.5) are a setting for the user to choose, not a
    default.
- **Streaming** to the panel: text as it comes, tool calls shown as one line each ("⚙ Looking up Wraithlord
  in UWUr…"), so a 20-second strategy answer doesn't look frozen.
- **Prompt caching.** The system prompt (the Servitor's role, the 11th-edition core-rules summary, how to
  cite, what not to do) and the tool definitions are stable. They are cached: written once, then read at a
  tenth of the price. Volatile content goes after the cache point:
  - the current lists;
  - the selected units;
  - today's date.

  Check `usage.cache_read_input_tokens`. Zero on the second question means something in the prefix changes.

### 5.3 Tools

All read-only at first. Each result carries its source and, for a rule, its fidelity.

| Group | Tools | From |
|---|---|---|
| **Rules** | `search_rules(query, view?)`; `rule_card(name, view)` (text, source, CP/phase/turn/duration for a stratagem, fidelity); `core_rule(number)` (01.03, 24.07, with FAQ / errata); `datasheet_card(view, name)`; `detachment_card(view, name)`; `targets(view, stratagem or enhancement)`; `datasheets_with(view, keywords)` | UWUr (+ proposed API), WarhammerServitor |
| **Engine** | `duel(attacker, defender, situation)`; `explain(attacker, defender, situation)`; `options(attacker, defender, phase, turn)`; `charge(unit, distance)`; `profile(unit)`; `matchup(list_a, list_b)` | UWUr |
| **Lists** | `my_lists()`, `list_details(name)` (units, points, warnings), `validate(name)`, `points_history(datasheet)` | the app, UWUr, WarhammerServitor |
| **Meta** | `faction_meta(view, since?)` (sample, win rate ± margin), `standings(view, kind)` (detachments, dispositions, combinations, units), `archetypes(view)`, `trends(view)`, `factions(since?)`, `lists(view, filter)` | MetaDB |
| **App state** | `auspex_state()` (sides, options, result); `optimizer_plan(pair)` (targets, statuses, stratagems, values); `optimizer_results(pair, filter)`; `holomap_state(pair)` (positions, distances, LoS, losses, objectives); `score_sheet(pair)`; `estimate(pairing)` | AppContext |
| **Missions** | `mission(disposition_a, disposition_b)` (primaries, layouts), `secondary(name)` | the app's mission data, WarhammerServitor |
| **Actions** (later, each one confirmed) | `open_auspex(a, b, situation)`, `show_in_faction_review(view, item)`, `add_optimizer_test(unit, selection)`, `place_unit(board, unit, position)` | the app |

The `explain` trace is the most valuable. "Why didn't my +1 to hit apply?" is the question the testing in
this document will produce by the hundred, and the one users ask. The UWUr plan has it as its fifth step.

### 5.4 What it answers, and how it is kept honest

- **Rules questions** ("Can a unit that Fell Back shoot with Assault weapons?"):
  - from the core-rules text with its number;
  - from the stratagem or datasheet card, never from memory;
  - quoting the rule's number or source ("Core Rules 24.07", "Angelic Inheritors: Instant of Grace").
- **Datasheet questions:** from UWUr's card, with points from the dated points table.
- **Mathhammer:** UWUr's duel, with the situation stated ("at 12", remained stationary, target in cover"), and
  the rules applied listed.
- **Meta:**
  - from the meta database, with the sample's size and margin ("38 lists, win rate 54% ± 9%");
  - never "X is the best" on fewer than 30 results.
- **Strategy and tactics.** The most open part. It combines:
  - the lists (what each unit does to each: the matchup);
  - the plan the Optimizer made;
  - the mission (primaries, layouts);
  - the meta (what this opponent's faction usually plays);
  - the game state on the Holomap.

  The answer reasons from those numbers and says which are estimates. Later, a strategy corpus
  (WarhammerServitor's roadmap) can add what good players say, with its source and date.

**System prompt rules:**
- Rules and numbers come from tools only.
- A rule `fidelity none` is said to be "not modelled by the engine".
- When the tools don't know, say so.
- Every effect discussed must come from a rule or stratagem of the lists (the app's standing rule).

**Evals.**
- WarhammerServitor's planned set of 40 verified rules questions.
- A set generated from the test lists, whose answers UWUr knows exactly: "what does X's Y do to Z?",
  "which units can take Enhancement E?".
- A dozen strategy prompts graded by the user.
- Each change of prompt, tools or model is run against them.

### 5.5 Decisions for the user, before any code

1. **Sending rules text to a model provider.**
   - UWUr's database is published encrypted on purpose. WarhammerServitor says "never publish rules text".
   - The Servitor sends rule texts in prompts to Anthropic's API.
   - Options:
     - (a) accept it for personal use;
     - (b) send only structured fields (names, numbers, keywords, effects) and short quotes;
     - (c) make the Servitor a feature of personal builds only, not of the released app.
2. **The API key.**
   - The app's users bring their own Anthropic API key, like the UWUr key.
   - It is pasted once and kept in the system's keyring (or `user_data/`, like `uwur.key`).
   - Never shipped, never logged.
   - Without a key the panel says how to get one, and the rest of the app works as today.
3. **Cost.**
   - About 10-20k tokens of system prompt and tools, cached.
   - A rules question with 2-4 tool calls: ~20-40k input tokens (mostly cache reads at $0.20/M) and
     1-2k output tokens. On Opus 5.5 ($4/M in, $20/M out): roughly 2-6 cents.
   - A strategy conversation with matchups and plans: 10-30 cents.
   - The panel should show the conversation's cost as it goes.
4. **Where WarhammerServitor's code lives:**
   - imported as a dependency (pinned, like UWUr);
   - merged into the app;
   - or run as a separate process.

   The first keeps the projects apart and testable.

### 5.6 Phases

| Phase | What | Depends on |
|---|---|---|
| S0 | The decisions of 5.5. A spike: the panel, the key dialog, one tool (`datasheet_card`), streaming. | - |
| S1 | Rules and datasheet Q&A: the Rules tools, WarhammerServitor imported, citations, the eval set. | UWUr `search` / `rule_card` (or WarhammerServitor's) |
| S2 | Mathhammer and "why": Engine tools, `explain`, the Auspex state ("explain this result"). | UWUr `explain` |
| S3 | Meta and the Optimizer: meta tools, the army plan explained in plain words (it would also answer 4.2's vocabulary problem). | - |
| S4 | The game: Holomap and Score Oracle state, missions; tactical advice for the board on screen. | 4.3's objective control, threat ranges |
| S5 | Actions: the Servitor fills an Auspex, adds Optimizer tests, places units, after asking. | S1-S4 |
| S6 | The strategy corpus (WarhammerServitor's roadmap item 6), with sources and dates. | its licensing |

---

## 6. Order of work

1. **P0 smoke script and census** (2.1), with the 22 unplaceable enhancements sent to UWUr. *1 day.*
2. **The "did it apply" marks in the Auspex** (4.1, first point). It needs UWUr's `explain`, or a
   first version from `pools[].applied` and the inert report. It makes every later pass faster: the tester
   sees at once what a rule did. *2 days after UWUr's `explain`.*
3. **P1 and P2 passes** with the checklist (section 3), findings filed (2.4). *A week per ten views.*
4. **Optimizer test presets** (4.2, first point): the heaviest input goes. *2-3 days.*
5. **Holomap focus mode, zoom, ruler, undo** (4.3, H points). *3-4 days.*
6. **Holomap ← Optimizer:** odds on arrows, charge odds, plan statuses on tokens, Auspex from the map (4.3,
   points 1, 2, 5, 7). *3 days.*
7. **Army plan in plain words** and a turn card (4.2). *2-3 days.*
8. **Servitor S0-S1** once 5.5 is decided. *1 week.*
9. The rest by priority (M, then L), and P3-P6.

The generator moves to UWUr when its `uwur.testing.corpus` lands (UWUr plan, section 1). The app then
loads its lists from there.

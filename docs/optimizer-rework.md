# Engagement Optimizer rework: study

Branch `optimizer-rework`, started 2026-12-15.

**Simplified** (2026-12-16): the two-round timeline (turns in sequence, damaged units, CP banked)
skewed the plan towards one course of events. The plan is now two independent swings at full strength,
your units at his and his at yours, each with 3 CP to attack (each stratagem at most twice) and 3 CP to
answer (the same), and his swing has tests of its own, set like yours. Section 8's turn by turn plan is
superseded; `command_center/README.md` describes what is built.

**Status: implemented** (2026-12-15), on UWUr `2b16290` and its planning blocks
(`docs/request-optimizer-blocks-done.md`): `command_center/analysis/planner.py`, the Army plan tab of the
results window, `tests/test_planner.py`. What was built, and what it leaves out, is in
`command_center/README.md` (Engagement Optimizer). Sections 1 to 5 describe the Optimizer before the
rework.

This started as a study, not a decision: it looks at how the
Optimizer turns tests into an army plan, what goes wrong, and how to rework it. It covers three
questions:

1. How to weigh tests against one another, given that players stack rules (stratagems, support
   characters, optional rules) on their strongest units, in attack and in defence.
2. Which heuristics best measure how well one unit hits another. Are we limited to points removed
   per 100 points and the share of the target destroyed?
3. How to assign targets so that each unit does what it does best, while covering the weaknesses of
   the rest of the force, and so that the result shows which enemy profiles are left poorly dealt with.

## 1. What the Optimizer does today

- **Sweep** (`analysis/sweep.py`): every attacker test × every defender test, in each phase the
  attacker test runs in, is one UWUr duel (5,000 trials; tests of the same pair and phase share a
  seed). A `TestRecord` keeps summaries only: mean / sd / p5 / p95 of damage and models slain,
  `p_wipe`, `frac_wounds`, `pts_removed` and `pts_per_100`. The distributions themselves are
  dropped.
- **Aggregation** (`analysis/results.py`):
  - For each attacker test, the defender tests are combined (mean, defender's best, defender's
    worst). Then the attacker tests are combined (best, mean, worst).
  - The Total adds Shooting and Fight, capped at the unit, as if both phases hit the same target
    separately.
- **Army plan** (`analysis/assign.py`):
  - Each pair gets a score `w · frac/max(frac) + (1−w) · ppp/max(ppp)`, where `w` is the "Guide by"
    slider.
  - Each attacker gets a 1st target and a 2nd target; the 2nd counts for half
    (`SECONDARY_WEIGHT`).
  - The plan maximises, in order:
    1. the number of defenders targeted (coverage first, a deliberate choice that stays);
    2. the total score, with overkill removed: a defender's score is divided by the share of its
       wounds sent at it, once that goes above 1.
  - The search is local search from greedy, coverage-first and 12 seeded random starts.

## 2. What goes wrong, measured

**Case study:** your Bloodless Inheritors (9 attackers) against Kaan Black Templars (11 defenders),
with the tests saved in `user_data/test_plans.json`.

- The sweep ran 490 tests at 2,000 trials, with no errors.
- The script is
  `C:\Users\hugol\AppData\Local\Temp\claude\E--Developement-40k-App\7323e46d-392d-4d7c-9a7f-cd1b7b7198c7\scratchpad\stacking_study.py`.
  It works on a copy of the test plans and writes nothing to `user_data`.

### 2.1 Stacked buffs are counted once per pair, not once per army

"Best attacker test" chooses for each pair, separately, the test that does the most. The plan then
adds these pairs up as if each unit had all its buffs at the same time. In the plan the app makes
(best attacker test, average of defender tests, 50/50):

| Resource | Limit | Units in the plan using it in the same phase |
|---|---|---|
| Focused Fury (1 CP stratagem, Fight) | once per phase | **3**: Ancient + Assault Intercessors, Bladeguard Ancient + Bladeguard, Librarian + Terminators |
| Strike Now for Glory (1 CP stratagem, Shooting) | once per phase | **2**: Eradicators, Inceptors |
| CP | about 1 to 2 per battle round | **5 CP** in one battle round |
| *Charged* (a state, not a rule) | only units that charged, and only into the unit they charged | 7 of 9 units |

The plan is therefore not playable as shown. Its value is also inflated exactly where the player
would stack rules: on the strong units.

Buffs aren't worth the same on every unit. On their best targets, Focused Fury adds:
- **+4 %** of the target's wounds, on average, to Mephiston, who already kills most of what he
  fights;
- **+13 %** to the Ancient + Assault Intercessors, on top of their charge.

The buff belongs where its *marginal* value is highest, and that is often not the strongest unit,
because overkill caps the strong unit's gain. Evaluating each pair alone can't see this.

### 2.2 Defensive options are averaged, or given to everyone

- **"Defender's best option"** puts Armour of Contempt on all 5 units that have it, in every phase.
  It is a 1 CP stratagem usable once per phase. On those units it leaves only 77 to 95 % of the
  attacker's damage.
- **"Average of defender tests"** counts it as used half the time on every unit. That is arbitrary,
  and it depends on how many tests the user happened to tick.

The opponent actually spends it once, on the unit whose loss hurts them the most: a reaction to our
plan.

### 2.3 The score mixes two scales and penalises units for their cost

- **Rescaling by the best pair:** each metric is divided by its best pair. One outlier, such as a
  cheap target for an efficient unit, squeezes every other pair. Scores also can't be compared
  between settings.
- **Points per 100 attacker points is a list-building metric.** Once the list is on the table, a
  unit's points are spent. Dividing by them gives the important targets to the cheap units for no
  reason. What matters in assignment is opportunity cost: what else the unit could have done.
- **Share of wounds treats every unit as equal.** Removing a 65-point Scout Squad counts as much as
  removing Grimaldus' 485-point block. The slider mixes in `ppp` to make up for this, but a value
  per defender would do it directly.
- **Partial damage counts in full.** 60 % of a vehicle's wounds counts for 60 %, though the vehicle
  keeps fighting with almost all its output.

### 2.4 Several attackers on one unit: means added, not odds

Two attackers each removing 50 % of a unit's wounds on average sum to a "load" of 1.0. The chance
that they destroy it together is far lower than that suggests. It can be well under 50 % when their
damage is spread out. The plan never sees how likely the kill is.

UWUr already has what is needed: `allocate()` simulates attacks in order with damage carrying over
(`TargetState` / `resolve_pool`, vectorised). But only `allocate`'s own greedy plan can use it.

### 2.5 Smaller things

- **Shooting and Fight:** a unit shoots one unit and charges another. The Total adds both phases as
  if both hit the same unit, and the charge is treated as certain.
- **No floor test:** three attackers (the Bladeguard, Inceptors and Librarian + Terminators) have
  no test with nothing selected. Their value without buffs is unknown, so we can't tell how much
  they depend on them.
- **The 2nd target is worth a fixed half**, whatever the overkill on the 1st.

## 3. Weighing tests against one another

### 3.1 Sort the ingredients of a test by what they cost

A test is a set of ingredients (`TestPackage`: flags, rules, stratagems, choices, support,
distance). They don't belong in the same bucket:

| Kind | Examples | What limits it | How it should count |
|---|---|---|---|
| **Own choices** | remained stationary, at 12", a weapon profile | nothing; they exclude one another | the unit's best compatible choice, as now |
| **Board states** | charged, target in cover, ingressed | luck and position | a **likelihood** per state (set by the user); expected over the states |
| **Army-wide modes** | Combat Doctrines, detachment "pick one" rules | one value for the whole army in a phase | one consistent choice per phase across the plan |
| **Scarce resources** | stratagems (CP, once per phase); "once per battle / turn" rules (`Rule.usage`); support characters (one recipient); Oath of Moment-like single-target rules | a budget | **allocated by the plan**, not assumed |

UWUr already gives what is needed for the last row:
- `Stratagem.cp`, `.phases`, `.turn`;
- `Rule.usage` and `Rule.optional`;
- the support units through `support_options`.

The once-per-phase limit on a stratagem is a core rule, so it applies even when `usage` is `None`.

### 3.2 Floor, uplift and synergy

For every attacker / defender / phase:

- **floor** = the value with no scarce resource (always run, even if the user didn't tick such a
  test: an implicit test);
- **uplift(R)** = value with R − floor: the marginal value of resource R on this pair;
- **synergy(R1, R2)** = v(R1+R2) − v(R1) − v(R2) + floor, when the tests exist.
  - It is positive when buffs multiply: rerolls with +1 to wound, Lethal with Sustained.
  - It is negative when they overlap: two sources of +1 to hit, or a unit that already kills its
    target.

This is the marginal contribution behind the Shapley value. For a handful of resources per unit,
the exact differences are cheap, so no Shapley approximation is needed.

Expected damage is roughly attacks × p(hit) × p(wound) × p(unsaved) × damage, so buffs multiply.
In absolute terms, a buff is always worth most on the unit that already does the most. That is the
player's instinct to stack on the strong unit, and it is right until the strong unit already kills
its target. Past that point, overkill makes its marginal value drop to zero. The way to settle it
is to measure uplift **inside the plan** (overkill counted), never pair by pair.

### 3.3 Proposal: the plan allocates the buffs

Make the resources part of what the plan decides:
- the plan chooses targets **and** gives each scarce resource to at most one (attacker, phase);
- it stays within a CP budget per battle round (a setting, default 2);
- each support character goes to one unit;
- once-per-battle rules are used once.

Local search gets two more moves:
- give resource R to attacker a;
- move R from a to b.

Overkill-aware gains then send each buff where it changes the outcome. The result reads as a **buff
plan**: *Focused Fury → Ancient + Assault Intercessors (Fight), Strike Now for Glory → Eradicators
(Shooting), 2 CP*. It is shown next to the plan's value with no buff at all, so the dependence on
buffs is plain.

### 3.4 Defence: the opponent reacts to our plan

Treat the defender's options as the opponent's own budget, used after seeing our plan: a
Stackelberg leader–follower game. We commit to a plan; the opponent spends its CP where it removes
the most of our value, each stratagem once per phase. Free defensive states (cover) get a likelihood,
like board states.

- **Evaluating a plan:** its value after the opponent's best response. With a budget of 1 to 3
  stratagems per phase, a greedy best response is exact or close enough.
- **Choosing a plan:** maximise that worst case. That is maximin, which is known to be conservative.
  Minimax regret is the less pessimistic alternative (Aissi et al.; Nguyen et al.). A setting can
  offer "opponent reacts (k CP)", "no reaction" (the floor) and "every option everywhere" (today's
  *defender's best option*, kept as a pessimistic bound).

### 3.5 What becomes of the attacker / defender test modes

| Today | Rework |
|---|---|
| Best attacker test (per pair) | floor + allocated resources + expected board states |
| Average of attacker tests | expected over board-state likelihoods |
| Worst attacker test | the floor (no resources, unfavourable states) |
| Average of defender tests | expected over defensive states, then the opponent's reaction |
| Defender's best option | the opponent's best response within its budget (the unlimited version as a bound) |

## 4. How to measure one unit hitting another

| Metric | Measures | Use | Weakness |
|---|---|---|---|
| Share of wounds removed | raw damage | progress over several turns (wounds stay on a damaged model) | every unit worth the same; partial damage on a single model counts in full |
| Share of models slain | output and OC removed from multi-model units | multi-model units | blind to damage on single models |
| P(destroyed) (`p_wipe`) | decisive removal: no actions, no OC, secondaries such as Bring it Down | single models, characters, key units | all or nothing |
| Points removed | value, by points | a common currency | points are GW's price, not the unit's threat in *this* matchup |
| Points per 100 attacker pts | efficiency | **list building** only (cost is sunk in assignment) | biases assignment toward cheap attackers |
| **Threat removed** | the defender's own damage against our army × the share removed | protecting our army | needs the reverse sweep |
| **OC removed** | objective control lost (OC × models slain) | missions, Force Dispositions | mission-dependent |
| **Turns to kill** ≈ 1 / share per turn | how long the target keeps acting | ordering targets over turns | ignores the variance |
| p5 / P(≥ threshold) | reliability | risk-averse players | another dimension to weigh |

### 4.1 Recommendation: one currency, with the kill made explicit

Value removed from a defender d by what is sent at it:

    value(d) × [ λ · E(share removed) + (1 − λ) · P(d destroyed) ]

- **share removed** is the share of models slain for a multi-model unit, or the share of wounds for
  a single-model unit (damage stays on a model between turns).
- **P(destroyed)** comes from the attackers' combined damage (§5.2), not one at a time.
- **λ** (default 0.5) says how much partial damage counts against a sure kill.
- **value(d) = μ · points(d) + (1 − μ) · threat(d)**, both rescaled to points.
  - μ replaces the wounds ↔ points slider with **points ↔ threat**, which is the trade-off a
    player actually faces.
  - Without the reverse sweep, μ = 1 (points only).

Points per 100 points stays in the matrix and rankings as a list-building view, out of the plan.

### 4.2 Threat, and the order of the targets

The defender's threat comes from running the sweep the other way: the defender list attacking ours,
with the defender units' floor tests. One sweep, half the tests or fewer.

It also orders the targets. In attrition games where fire is concentrated, the order that minimises
the damage you take kills targets by decreasing **attack / health** ratio (Furtak & Buro, AIIDE).
That is Smith's rule for scheduling: weight / processing time. Here that becomes:

    priority(d) = threat(d) / turns to kill d with what the plan sends at it

This gives the plan's 1st and 2nd targets a meaning: *kill first what removes the most threat per
turn spent*. It also says which defenders to leave for turn 2.

## 5. The assignment

### 5.1 Objective

It stays a weapon–target assignment (WTA) problem, the static kind, with diminishing returns: a
second attacker adds less to a unit the first already nearly kills. The objective becomes:

- **coverage first**, as now (a decision kept);
- then **Σ value removed (§4.1)**, after the opponent's response (§3.4), with the buffs allocated
  (§3.3);
- shooting and fight as **two slots** for units that have both: shoot one target, charge another,
  the charge weighted by its likelihood. The secondary target becomes "where the unit's leftover
  attacks go", not a fixed half.

The objective is submodular (diminishing returns), so greedy on marginal gain is a good start
(UWUr's `allocate` already does it). The present local search with restarts stays as the solver.
Armies of up to about 20 × 20 units remain small for it.

### 5.2 Combined odds against one unit

The plan needs P(destroyed) for a *group* of attackers on one unit.

- **During the search:** keep each test's damage distribution (`wounds_dist`, `kills_dist`, of
  length wounds + 1 at most) in `TestRecord`. Convolve the distributions of a group's attackers
  (independence). For single models this is close to exact. For multi-model units, adding the
  models slain, capped, is a fair approximation (some damage is lost on each model).
- **To check the chosen plan:** UWUr's sequential simulation (damage carried from one attacker to
  the next). It is inside `allocate()` today and would need a public entry point, for example
  `Engine.focus(defender, [(attacker side, weapons, conditions), ...], trials, seed)`. That would be
  a request to UWUr, not a patch.

### 5.3 "What each unit does best"

That is **comparative advantage**, not absolute strength. A unit that is best at everything should
go where it beats the next-best attacker by the most. An objective of total value removed does this
by itself, and the report should show it:

- **attacker regret**: its value in the plan against the best it could have done on its own. A high
  regret means the unit was sent to cover a gap (coverage first), which is worth saying;
- **attacker edge**: its value on its target against the next-best available attacker for that
  target. This is why it was chosen.

### 5.4 Showing what is left poorly dealt with

For each defender, the report states:

| Measure | Meaning |
|---|---|
| Plan's answer | P(destroyed) and the share removed by the units sent at it |
| Ideal | the best any one attacker could do to it, floor and buffed |
| Buff reliance | the answer with the buffs against without them |
| Redundancy | the number of attackers that remove ≥ 50 % on their own (0 = no answer, 1 = a single point of failure) |
| Fragility | what the answer becomes if its best attacker is lost (leave one out) |

These give each defender one status:
- **Unanswered**: no attacker gets anywhere, even buffed;
- **Buff-dependent**: dealt with only with stratagems or support;
- **Fragile**: a single answer;
- **Overcommitted**: low value, a lot sent at it;
- **Answered**.

**Enemy profiles.** Group the defenders by defensive profile:
- toughness band;
- save and invulnerable save;
- wounds per model;
- Feel No Pain and damage reduction;
- number of models;
- keywords (VEHICLE, MONSTER, INFANTRY...).

The app reads these through `engine.build(side).unit` (stats of the living models). The report then
states the gaps by profile, not by unit name. For example: *"T10–12 vehicles with a 4++: the best
answer removes 35 %, only the Eradicators come close, and only with Strike Now for Glory."* That is
the force's weakness. It is useful even across opponents, because the profiles come back.

## 6. Decisions (your answers, §7)

- **What is scarce: CP and charges.**
  - The optional rules of a unit, its Leader or its support characters cost almost nothing to use. They
    count as the unit's own choices, not resources.
  - The floor of a test is that test **without its stratagems**, and not charged. The app derives it
    and runs it as an implicit test. No "nothing selected" test is needed.
- **CP.**
  - The plan covers **two battle rounds of fighting, from the bottom of round 2**.
  - Each side starts it with **4 CP** banked: 6 gained by then, 2 spent on other things.
  - Over the next two rounds each side gains 6 and spends 2 on mobility and actions.
  - That makes **8 CP for combat stratagems over the plan**. They can be banked for the go-turn, the
    way players save on the quiet turns.
  - Each stratagem is used at most once per phase of each player turn.
  - These figures are settings: the CP banked, gained per round and spent elsewhere per round.
- **Board states** have a likelihood, set once per state:
  - charged: 70 %;
  - in cover: 80 % (not MONSTER / VEHICLE), 50 % (MONSTER / VEHICLE).

  Other states: to ask you, state by state, when they come up.
- **A unit's value: "my threat ↔ his threat"**, with the points as the fallback (§8.2). It is not too
  convoluted: it is a recursion with a well-defined answer, computed the way PageRank is.
- **Horizon:** two battle rounds in sequence. The second round starts from what the first left of
  both armies.
- **Robustness:** the plan faces the **opponent's best response** (maximin), within the opponent's own
  CP.

## 7. Questions for you

- **CP budget per battle round** for both sides. Default 2?
  - It is best to consider 1.5CP per battle round for both sides. The base rules give 1 per player turn, and a recent update added the strategic commander rule to all armies so every one gains an extra CP at the start of each battle round. On average players spend half of their CP on mobility or non-combat stratagems. So 1.5 is a realistic measure.
  - Addressing the fact that a stratagem can only be used once per phase, most of the games have the biggest fights happening during 2 consecutive battle rounds (usually between rounds 2 and 4). This lets the player "bank" around 2 thirds of their CPs on the quiet turns before the go-turn.
- **Board states.** Should their likelihood be set per test, or per state once for the whole list
  ("charged: 60 %")?
  - We can define various board state likelihoods indeed. "charged: 70 %" is a reasonable take, "cover (non-Monster/Vehicle): 80%", "cover (Monster/Vehicle): 50%", ask me for more values on specific states.
- **The slider.** Is points ↔ threat the trade-off you want in place of wounds ↔ points? This
  needs the reverse sweep, which roughly adds half the time again.
  - Can we also construct a metric based on "my threat" ↔ "his threat"? Because in the end what I value to keep is the unit that is the most efficient in this game, not the points that I paid to include it into my army to face all the armies that I'm maybe going to face.
  - If my guess is too convoluted (I suspect I am proposing something somewhat recursive already), go for the points ↔ threat.
- **Horizon.** Is the plan one battle round (as now: what the units do in one turn), or a sequence
  over two turns (§4.2)?
  - As already mostly answered, it is most likely that the battle plan has to be computed of 2 rounds.
  - Let's assume that all our battle plans start at the bottom of round 2. So both player would have gained 6CP and spent 2CP on various actions. Across the next 2 rounds, 6 more CP are going to be gained and 2 more used on non-combat actions.
- **Robustness.** Should the plan face the opponent's best response, or minimax regret, which is
  less pessimistic?
  - The plan should face the opponent's best response. It is pessimistic, but it ensures the most robust plan made to begin with.

- **My own notes.** Some units were flagged for missing a floor. I have chosen not to provide them as the opportunity cost on datasheet abilities of that same unit or its attached leader or support character are close to null. The only real scarcity comes from CP economy and the fact that the charges are often staged over 2 turns with some loss to enemy response in between.

## 8. The rework, built on UWUr's blocks

UWUr is asked for generic building blocks only (`UWUr/docs/request-optimizer-blocks.md`). This plan
assumes they are provided:

1. `UnitState`, a unit part-way through the battle;
2. `Engine.sequence`, several attacks into one unit, in order, with its end states;
3. `Conditions.turn`;
4. `SituationOptions.resources`, with each one's CP and limits;
5. `Choice.scope` / `.window`;
6. `Engine.profile`;
7. later, the charge odds.

Everything specific to the Optimizer stays in the app, in `command_center/analysis/`.

### 8.1 Tests: floor, likelihoods, resources

- **The floor** of each test: its stratagems and the charge removed (§6). It runs as an implicit test.
- **Board states** are expanded by their likelihood:
  - a test with *charged* is run charged and not charged, then weighted 70 / 30;
  - cover follows the target's keywords (80 % or 50 %).
- **Scarce resources** are the stratagems in `SituationOptions.resources` (block 4): their CP, once per
  phase per army. A test's stratagems become *options the plan may buy*, not part of the unit's value.
- **Army-wide choices** (block 5) take one value per window across the whole plan. The plan tries each
  value: there are few.
- **Turns** (block 3): our turn and theirs, so that each side's stratagems and rules are the ones
  their turn allows.

### 8.2 Values: my threat ↔ his threat

Two matrices, from the floor tests over one round:
- **A**[a, d]: the share of his unit d that my unit a removes;
- **B**[d, a]: the same, his units into mine.

B needs the sweep run the other way, with his units' floor tests. The value of a unit is what it
removes of the other army, weighted by the value of what it removes:

    mine  = μ · points_mine  + (1 − μ) · k · A · his
    his   = μ · points_his   + (1 − μ) · k · B · mine

- k rescales so that each army's values add up to its points.
- The system is solved by iterating it to a fixed point. This is PageRank's computation, with the
  points as the prior and 1 − μ as the damping, so it converges.
- μ is the slider, **points ↔ value in this game**:
  - at μ = 1, the points;
  - towards μ = 0, the leading eigenvector of A·B (Perron–Frobenius): the units that remove the
    most of what matters most.
- It answers your "my threat ↔ his threat": a unit of mine that only kills harmless units is worth
  little, and an enemy unit that kills my best units is worth a lot.

### 8.3 The plan, turn by turn

Two battle rounds, four player turns (our turn first, from the bottom of round 2, or their turn
first if they go first). Each turn:

1. **The active side's choices:**
   - each unit gets a shooting target and a charge / fight target;
   - the side's stratagems for the turn, within its CP;
   - a buff goes where its marginal value in the plan is highest (§3.3).
2. **The other side's response:** its defensive stratagems where they take away the most (best
   response, greedy within its budget). They go to the attacks as `Attack.defense`.
3. **What each target suffers:**
   - **While searching:** the attackers' damage distributions (duels, cached), convolved. This is
     cheap.
   - **For the chosen plan:** `Engine.sequence` (block 2), which gives P(destroyed) and the unit's
     end states.
4. **The next turn** starts from those end states (block 1), on both sides:
   - his surviving units attack mine (his turn), with what they have left;
   - mine fight back.

   The most likely end states are used, weighted by their probability (the top few, the rest summed).

The value of a plan is the value removed from his army (§4.1, with the values of §8.2), minus the value
he removes from mine, over the two rounds. Coverage stays first.

**CP:** the plan spends the 8 CP where it pays most, which may mean banking them for round 3.

### 8.4 The report

- **The plan by turn:** who shoots and charges what, and the stratagems with their CP; the CP left
  after each turn.
- **His units:**
  - each one's status (§5.4): answered, buff-dependent, fragile, unanswered, overcommitted;
  - P(destroyed) by the end of each round.
- **Profiles** (block 6): his units grouped by profile, with the gaps of the army stated by profile.
- **My units:** what each does in the plan against what it could have done (regret), and why it
  was chosen (edge).
- **The values (§8.2):** which of his units matter most in this game, and which of mine.

### 8.5 Order of work

1. **Now, with UWUr as it is:**
   - the floor derivation and the likelihoods;
   - the values from the existing duels (both ways);
   - a one-round plan with resources and the opponent's response, using the convolved distributions.

   That already fixes §2.1 to §2.4.
2. **With blocks 1–4:**
   - `sequence` checks the plan;
   - two rounds, with end states and turns;
   - resources read from UWUr instead of guessed from names.
3. **With blocks 5–6:** army-wide choices kept consistent; the profile report.

## Sources

- [Weapon target assignment problem](https://en.wikipedia.org/wiki/Weapon_target_assignment_problem): the static WTA
  objective, with survival probabilities multiplying (diminishing returns).
- [Furtak & Buro, *On the Complexity of Two-Player Attrition Games Played on Graphs*, AIIDE](https://ojs.aaai.org/index.php/AIIDE/article/download/12410/12269/15938):
  focus fire in decreasing order of attack / health.
- [Lanchester's laws](https://en.wikipedia.org/wiki/Lanchester%27s_laws): aimed fire rewards
  concentration (square law).
- [Shapley value](https://en.wikipedia.org/wiki/Shapley_value): marginal contribution, synergies
  between players (here, buffs).
- [Aissi, Bazgan, Vanderpooten, *Complexity of the min-max and min-max regret assignment problems*, Oper. Res. Letters 2005](https://www.lamsade.dauphine.fr/~bazgan/Papers/ORL05.pdf):
  robust assignment.
- [Nguyen et al., *Regret-based optimization and preference elicitation for Stackelberg security games*, AAAI 2014](https://personal.ntu.edu.sg/boan/papers/AAAI14-regret.pdf):
  leader–follower games, minimax regret against maximin.
- [PageRank](https://en.wikipedia.org/wiki/PageRank) and the
  [Perron–Frobenius theorem](https://en.wikipedia.org/wiki/Perron%E2%80%93Frobenius_theorem): values defined by
  one another, as a damped fixed point and a leading eigenvector (§8.2).
- [Frontline Gaming, durability as points per wound](https://frontlinegaming.org/?p=98880): the community's efficiency
  metrics, and their limits.

# Evaluation, baseline v2 — 57-exercise catalog vs the expanded catalog (issue #46)

Baseline v1 (`evaluation/results/`, `evaluation/comparison.md`) measured the planner on the
57-exercise catalog of #2 and is frozen: `run_evaluation.py --check` reruns it against a frozen
copy of that catalog (`evaluation/fixtures/catalog-v1.json`) and must stay byte-identical, so it
can never be moved by a catalog change. Baseline v2 (`evaluation/baseline-v2/`) runs the **same 40
frozen scenarios** (`scenarios.json`, version 1) on both catalogs with the measurements the brief
asked for after the catalog grew: constraint violations by rule, eligible-exercise coverage per
scenario, plan completeness, variety across repeated sessions, and generation time. The expanded
catalog is the committed `data/sample/exercises.json` (511 exercises when this baseline was first
measured; 552 after #50 added 41 machine exercises, when only `catalog_size` and the
`eligible_share` ratios changed; **747 since #53** imported the reviewable rest of the source — the
files under `baseline-v2/catalog-expanded` were regenerated on 2026-11-22 and the table below shows
that catalog, with the 511 values kept in the text for comparison). Both deterministic arms are
run: `rules` and `hybrid_mock`; `hybrid_live` was not run (no provider key authorised; the mock
provider says nothing about AI quality, see v1 §2).

Reproduce: `cd backend && uv run python ../evaluation/run_evaluation.py --v2` (writes
`baseline-v2/<catalog>/<arm>/{per_scenario.json,.csv,summary.json,metrics.json,timing.json,run_meta.json}`
and `baseline-v2/comparison.json`, plus the second scenario set under `baseline-v2/scenarios-v2/`
the third under `baseline-v2/scenarios-v3/` and the cardio set under
`baseline-v2/scenarios-cardio/`, see below); `--check` verifies v1, v2 and the scenario sets
byte-for-byte (except the two machine-dependent files). CI runs `--check`.

## What is measured (`evaluation/metrics_v2.py`)

| Measurement | Definition | Independent of the planner? |
|---|---|---|
| Constraint violations | `eval_validator.validate` violations of a returned plan, counted per rule: equipment, experience (level), restrictions (excluded ids and tags), volume, duration, catalog | yes — re-derived from the raw catalog file and the scenario input |
| Eligible-exercise coverage | exercises the scenario could use (`eval_validator.feasible_main`: equipment ⊆ location, level allowed, not excluded, no excluded tag, not a warm-up pattern), per pattern, and how many of the five movement families (knee, hip, push, pull, core) have at least one option | yes |
| Plan completeness | distinct patterns in the plan, families covered (of those available), whether a warm-up exercise was named, recomputed total ≤ budget, budget utilisation | yes (time recomputed by the independent validator) |
| Variety across sessions | the planner is run 4 times per scenario; each plan becomes the most recent session of the next call (window 3). Mean overlap between consecutive plans (shared ids ÷ plan size), scenarios with an identical consecutive plan, distinct exercises ÷ slots | uses the planner (that is what is measured) |
| Generation time | wall-clock ms of `generate()` per scenario, first call only | machine-dependent; `timing.json`, not compared by `--check` |
| Annotation quality | the independently reviewed random sample of the rule-proposed annotations (`evaluation/annotation_review_sample.json`) | yes — judged from the source text |

## Results (rules arm; `baseline-v2/comparison.json`)

| | 57-exercise catalog (v1) | Expanded catalog (747, #53) |
|---|---|---|
| Plans returned / no_plans | 33 / 6 | **36 / 3** |
| Feasible per independent ground truth | 33 | 36 |
| Pre-labelled expected outcome matched | 40 / 40 | 37 / 40 (see note) |
| Constraint violations (equipment · level · restrictions · volume · duration) | 0 · 0 · 0 · 0 · 0 | **0 · 0 · 0 · 0 · 0** |
| Eligible exercises per scenario: mean / median / min | 26.1 / 24 / 0 | **91.3 / 67 / 9** |
| Eligible share of the catalog | 45.8 % | 12.2 % |
| Scenarios with all five movement families available | 20 / 39 | 20 / 39 |
| Distinct patterns per plan (mean) | 3.97 | 4.28 |
| Families covered per plan (mean) / plans covering every available family | 3.61 / 20 | 3.56 / **22** |
| Plans with a named warm-up exercise | 33 / 33 | 36 / 36 |
| Plans within the time budget / mean budget utilisation | 33 / 33 · 80.6 % | 36 / 36 · 86.1 % |
| Variety: mean overlap between consecutive plans | 0.306 | **0.154** |
| Variety: scenarios with an identical consecutive plan | 8 / 33 | **2 / 36** |
| Variety: distinct exercises ÷ slots over 4 sessions | 0.709 | 0.800 |
| Generation time, median / p95 / max (ms, Apple M-series laptop) | 0.09 / 0.56 / 0.59 | 0.40 / 1.91 / 2.06 |

On the 511-exercise catalog of #46 the right-hand column read 36 / 3, 86.1 / 63 / 7, 16.8 %, 4.06,
3.58 / 23, 86.5 %, 0.206, 3 / 36, 0.760 and 0.35 / 1.75 / 1.76 ms: #53 raised the eligible counts
(the v1 scenarios' locations gain mostly bodyweight, bench, dumbbell and barbell entries — the
incline push-ups, the box squats, the inverted row), improved variety further (two identical
consecutive plans instead of three) and cost one plan that covers every available family. No
scenario of this set lists any of the new items.

Reading the table:

- **Nothing got less safe.** The independent validator finds no violation of any hard rule in any
  plan on either catalog, in either arm, including the 4 × 36 variety plans (they go through the
  same `generate()` and validator). The level rule holds with 28 expert exercises now in the
  catalog: none is ever prescribed.
- **Coverage is the point of the change.** A bodyweight-only beginner had 3 eligible exercises
  and now has 7–10 (depending on exclusions); the mean rose from 26 to 86 and no feasible scenario
  is left with fewer than 7 options. The share of the catalog a scenario can use fell (16.8 %)
  because most new exercises need a barbell, kettlebells or a pull-up bar that the frozen
  scenarios' locations do not have — the scenarios predate those items.
- **Three scenarios flip from no_plan to plan** (EQ-09, RE-04, RE-07): they were written as
  "bodyweight beginner with the only three bodyweight moves excluded → nothing left". With the
  expanded catalog that premise no longer holds, the independent ground truth agrees (7–9 eligible),
  and a plan is the right answer. Their pre-labels describe the v1 catalog, which is why
  "expected outcome matched" is reported but is not a target for the expanded catalog.
- **Completeness is unchanged in kind:** about four patterns per five-exercise plan, families
  covered when the location has them; 23 instead of 20 plans cover every family that is available.
  Budget utilisation went up because the planner can now fill 5 slots where it used to find 3.
- **Variety improved** where the catalog allows it: consecutive-plan overlap fell by a third and
  only three scenarios still repeat a plan verbatim — the three tight-budget cases (TB-03, TB-07,
  TB-09) where the cheapest-fit fallback has no alternative. On the v1 catalog eight scenarios
  repeated the same plan, five of them bodyweight-only beginners with three options.
- **Generation time** grew with the catalog (about 5 × at the median) and stays under 2.5 ms;
  the hybrid arm adds the provider call on top, which the mock does not model.

### The hybrid (mock) arm

| | 57 (v1) | 747 |
|---|---|---|
| Plans / violations | 33 / 0 | 36 / 0 |
| Families covered per plan (mean) | 2.58 | 1.92 |
| Variety: consecutive overlap / identical consecutive plans | 0.85 / 28 | 0.84 / 30 |

The mock provider orders the feasible candidates in reverse on purpose and ignores history, so its
plans are monotonous and pattern-poor; with more candidates it has more same-pattern exercises to
pick from, which is why completeness drops. This measures that the pipeline stays rule-compliant
with a bad model answer — exactly as in v1 — and says nothing about a real model.

## Annotation review sample

The expanded catalog's metadata is 81 % rule-proposed. 40 `auto` entries were drawn at random
(seed 46) and judged from the source text: 32 agree on every field, equipment 36 / 40, pattern
39 / 40, tags 36 / 40; two tag misses would have removed a restriction a user asked for
(`Hip_Extension_with_Bands` `single_leg`, `Push_Up_to_Side_Plank` `rotation`), three were
over-tags. Five verdicts led to rule fixes afterwards; the verdicts are kept as reviewed. Details,
the remaining known limits and the rules' 88 / 95 agreement with the hand-made entries are in
`docs/catalog-audit.md` §6.

## Scenario set version 2 — the new equipment (issue #48)

The 40 version-1 scenarios have no kettlebells, barbell, bands, pull-up bar, medicine ball,
exercise ball, E-Z curl bar or foam roller, so the expanded catalog's largest additions were not
exercised above. `evaluation/scenarios.v2.json` (version 2, 42 scenarios, same record shape) is a
**second set**, not an edit of the frozen first one: every new item on its own for a beginner and
an intermediate (16), six combinations up to "every supported item" (8), four tight budgets on the
new gear, eight restriction cases that bite on the new entries, four history cases built from the
new exercises and two hybrid failure injections. Expected outcomes were pre-labelled with the
independent `eval_validator.feasibility` on the committed 511-exercise catalog (a test re-derives
every label), each with a one-line note, so here "expected outcome matched" **is** a target. The
freeze rule applies to this file as well: a later catalog change that flips a label means version 3,
not an edit — which #53 did (next section). Since #53 this set runs on a **frozen copy of the
552-exercise catalog** its labels describe (`evaluation/fixtures/catalog-v2.json`, the catalog of
#50; its labels were computed on 511 and did not move at 552), so the table below never moves
again. `--v2` writes `baseline-v2/scenarios-v2/{rules,hybrid_mock}/` and
`baseline-v2/scenarios-v2/comparison.json`; `--check` compares them like the rest.

| | rules | hybrid (mock) |
|---|---|---|
| Plans returned / no_plans | 38 / 4 | 38 / 4 |
| Feasible per independent ground truth | 38 | 38 |
| Pre-labelled expected outcome matched | **42 / 42** | **42 / 42** |
| Constraint violations (equipment · level · restrictions · volume · duration) | **0 · 0 · 0 · 0 · 0** | **0 · 0 · 0 · 0 · 0** |
| Eligible exercises per scenario: mean / median / min | 54.7 / 28 / 1 | same |
| Scenarios with all five movement families available | 18 / 42 | same |
| Distinct patterns per plan (mean) / families covered (mean) | 4.34 / 3.53 | 2.71 / 2.21 |
| Plans covering every available family | 26 / 38 | 0 / 38 |
| Plans within the time budget / mean budget utilisation | 38 / 38 · 88.6 % | 38 / 38 · 87.7 % |
| Variety: mean overlap between consecutive plans / identical consecutive plans | 0.175 / 2 | 0.947 / 36 |
| Hybrid arm: AI used / fell back (injected failures fell back) | — | 34 / 8 (2 / 2) |
| Generation time, median / p95 (ms, same laptop) | 0.25 / 0.72 | 0.27 / 0.90 |

Reading the table:

- **The new entries obey the rules.** No plan on any of the eight new items, alone or combined,
  violates equipment, level, restriction, volume or duration per the independent validator, and
  the catalog's 28 expert entries (mostly kettlebell and barbell lifts) are never prescribed.
- **Every pre-label holds**, including the four refusals: 13 min is too short for an intermediate
  on kettlebells (75 s rests; 819 s minimum), 12 min for a beginner on a pull-up bar (740 s), and
  the two "only the new item is left" cases (E-Z bar → two curls; pull-up bar with `overhead`
  excluded → Wind Sprints only) are refused as `too_few_feasible_exercises`. The 12-minute barbell
  case that ground truth calls feasible only with three isolation picks **is planned** (two curls
  and a calf raise, 720 s), so the v1 limitation seen in TB-07/TB-09 does not bite here.
- **Restrictions bite where the catalog says they should.** `overhead` on a pull-up bar removes
  every pull-up and chin-up (all eleven carry the tag), leaving `pull_vertical` empty; `bent_over`
  on a barbell drops 25 rows, deadlifts and good mornings while squats, presses and curls stay;
  `jump` on a medicine ball only touches the warm-up (the Scoop Throw), and the suggested warm-up
  is the Chest Push instead.
- **The new gear is used when it matters and ignored when it is warm-up only.** Kettlebell,
  barbell, band and pull-up-bar locations get those exercises in most slots (EQ2-02, EQ2-04,
  EQ2-05, EQ2-07); foam-roller and medicine-ball locations get bodyweight mains, as the catalog
  has only mobility or conditioning entries for them (a roller entry is suggested as the warm-up
  in the all-equipment case EQ2-22).
- **History rotates away from the new exercises:** after three barbell sessions repeating the big
  lifts, none of the five returns (HF2-02); a beginner on a pull-up bar necessarily repeats a
  pull-up (HF2-03, as pre-labelled); never-imported and made-up ids in the history are ignored.
- **Variety is better than on the v1 set** (overlap 0.175 vs 0.206, two identical repeats instead
  of three) because these locations have more alternatives; the two repeats are the tight-budget
  cases TB2-02 and TB2-04, where the cheapest fit has no alternative.
- **The hybrid (mock) arm** stays rule-compliant: the reversed candidate order is validated and
  the four tight-budget plans fall back to rules (`validation_failed`), the two refusals have no
  candidates, and both injected failures fall back. Its completeness and variety are poor by
  construction, as in the sections above, and say nothing about a real model.
- Eligible-exercise coverage is lower on average than for the v1 set on the expanded catalog
  (54.7 vs 86.1) because half of these locations are a single item: a medicine ball, exercise
  ball, E-Z bar or foam roller adds one to three mains to the bodyweight set, which is a catalog
  fact, not a planner one.

## Scenario set version 3 — the #53 gear and the neck cap (issue #53)

Importing the reviewable rest of the source (`docs/catalog-audit.md` §9) flipped two version-2
labels: the two **bodyweight neck isometrics** (30 s holds, beginner) are main-pattern exercises
available everywhere, so TB2-03 (pull-up bar, 12 min) now fits in exactly 720 s and RE2-08 (E-Z
bar with every bodyweight main excluded) has three mains instead of two. Per the freeze rule the
version-2 file was pinned to its catalog (above) and `evaluation/scenarios.v3.json` (version 3,
**61 scenarios**) carries the 42 version-2 scenarios **relabelled on the live 747-exercise catalog**
(inputs untouched, the two flipped notes say why) plus 19 scenarios for the new gear: the cable
station alone and with the crossover station and a bench, the suspension trainer at both levels,
a strongman yard (sled, tyre, sledgehammer, yoke, axle, keg, sandbag, box, rickshaw) at both
levels and with `bent_over` excluded, a plyo box and cones only, the fifteen new machines at both
levels, the neck kit (plate, harness, bench) at both levels with a history case and an
every-tag-excluded case, two tight budgets on the cable items, a cable restriction case, a cable
history case and a hybrid timeout injection. Labels were pre-computed with the independent
`eval_validator.feasibility` on the committed catalog (a test re-derives every one), and the
independent validator now mirrors the neck rules (at most one, placed last; the cheapest
rule-compliant workout counts one neck isometric at most). `--v2` writes
`baseline-v2/scenarios-v3/{rules,hybrid_mock}/` and its `comparison.json`; `--check` compares them.

| | rules | hybrid (mock) |
|---|---|---|
| Plans returned / no_plans | 59 / 2 | 59 / 2 |
| Feasible per independent ground truth | 59 | 59 |
| Pre-labelled expected outcome matched | **61 / 61** | **61 / 61** |
| Constraint violations (equipment · level · restrictions · volume · duration) | **0 · 0 · 0 · 0 · 0** | **0 · 0 · 0 · 0 · 0** |
| Eligible exercises per scenario: mean / median / min | 52.0 / 30 / 3 | same |
| Scenarios with all five movement families available | 29 / 61 | same |
| Distinct patterns per plan (mean) / families covered (mean) | 4.34 / 3.47 | 2.86 / 2.15 |
| Plans covering every available family | 36 / 59 | 1 / 59 |
| Plans within the time budget / mean budget utilisation | 59 / 59 · 87.6 % | 59 / 59 · 86.5 % |
| Variety: mean overlap between consecutive plans / identical consecutive plans | 0.183 / 5 | 0.944 / 55 |
| Generation time, median / p95 (ms, same laptop) | 0.28 / 0.73 | — |

Reading the table:

- **The new entries obey the rules**: no plan on any of the new items violates equipment, level,
  restriction, volume or duration per the independent validator, and every pre-label holds,
  including the two relabelled ones (TB2-03 is planned as Scapular Pull-Up, Plank and one neck
  isometric in 720 s; RE2-08 as the two curls and one neck isometric).
- **The neck cap and placement hold everywhere**: no plan has two neck exercises, and whenever one
  appears it is the last exercise. With five other patterns available (the neck kit on its own,
  EQ3-10/11, HF3-02) **no** neck exercise is chosen, as §12 of the planner rules says: the pattern
  only closes a session that has few options left.
- **Cable stations are used as intended**: the one-pulley station alone gives a beginner 37 mains
  (pushdowns, curls, crunches, face pull, pull-through, shotgun row) and its plan takes a row, a
  straight-arm pulldown and a pull-through from it (EQ3-01); adding the crossover station and a
  bench raises an intermediate to 86 mains and the plan uses the face pull, the two-pulley
  pulldown and the bench (EQ3-02). `overhead` + `spinal_flexion` removes the overhead triceps work
  and every cable crunch and the plan still fills five slots (RE3-01).
- **The strongman yard** contributes hinges and conditioning: the intermediate plan takes Sled Row
  and Keg Load (EQ3-05); with `bent_over` excluded every floor lift is gone and only the bodyweight
  set remains (RE3-02) — the restriction tags bite exactly where the review put them. A beginner
  gains little (EQ3-06): the drags and box drills are conditioning (warm-up only) and the lifts
  are intermediate, which is a catalog fact.
- **The fifteen new machines** fill an intermediate's plan with a hack squat, a T-bar row and a
  glute-ham raise (EQ3-08); a box-and-cones location is bodyweight mains with a box drill as the
  warm-up suggestion (EQ3-07).
- **Tight budgets** on the cable items are planned with three isolation moves at 2 sets (TB3-01
  exactly 720 s; TB3-02 801 of 840 s); the two refusals of the set are the version-2 ones that
  still hold (13 min on kettlebells, the pull-up bar with `overhead` excluded).
- **The hybrid (mock) arm** stays rule-compliant and falls back on the injected timeout (FI3-01);
  its completeness and variety are poor by construction, as before.
- Variety is slightly worse than on the version-2 set (five identical repeats instead of two)
  because the new single-item locations (suspension trainer, box and cones, the neck kit) have
  few alternatives — again a catalog fact, not a planner one.

## Cardio scenario set — sessions and finishers (issue #54)

Cardio is a modality of its own since #54 (planner rules §13): a `cardio` session is one
steady-state block after the warm-up, prescribed as a duration, and a strength session may end
with a 5–10 min cardio finisher. No earlier scenario lists cardio equipment and cardio entries are
never strength mains, so the version-1/2/3 results are unchanged by the import (only
`catalog_size` 747 → 761 and the `eligible_share` ratios moved in the live-catalog runs).
`evaluation/scenarios.cardio.v1.json` (**27 scenarios**, a set of its own with `input.goal` and
`input.cardio_block`) covers: each cardio item on its own at the level the source allows (the
owner's case first — a stationary bike and 60 min), a location without cardio kit asked for a
cardio session, the request floor (10 min) and the 60 min cap, four restriction cases (`jump` as
impact on the treadmill and the rope, `bent_over` on the rower, `single_leg` on skates), an
exclusion of every bike entry by id, five finisher cases (45 min with a bike, 20 min, the finisher
declined, a treadmill with `jump` excluded, no cardio kit at all), two history cases and a hybrid
timeout. Labels were pre-computed with `eval_validator.feasibility` (which now knows the cardio
goal) and the independent validator mirrors the duration, one-block and placement rules. `--v2`
writes `baseline-v2/scenarios-cardio/{rules,hybrid_mock}/` and its `comparison.json`; `--check`
compares them.

| | rules | hybrid (mock) |
|---|---|---|
| Plans returned / no_plans | 23 / 4 | 23 / 4 |
| Feasible per independent ground truth | 23 | 23 |
| Pre-labelled expected outcome matched | **27 / 27** | **27 / 27** |
| Constraint violations (equipment · level · restrictions · volume · duration) | **0 · 0 · 0 · 0 · 0** | **0 · 0 · 0 · 0 · 0** |
| Plans within the time budget / mean budget utilisation | 23 / 23 · 93.4 % | 23 / 23 · 92.4 % |
| Variety: identical consecutive plans | 8 (single-option cardio locations) | 12 |
| Generation time, median / p95 (ms, same laptop) | 0.23 / 0.61 | — |

Reading the table (the strength-oriented completeness measures — families, patterns — are
reported in the files but do not apply to a one-block plan):

- **A bike and an hour become a cycling session** (CA-01): warm-up 3 min, Bicycling (Stationary)
  for 56 min, one transition. The 90 min case is capped at a 60 min block (TBC-03); the 10 min
  request floor leaves a 6 min block, so a cardio session is never refused for time (TBC-01).
- **No cardio kit, no cardio session** (CA-10): the request is refused with `no_cardio_option`,
  never turned into a strength plan silently. A beginner on a rower (CA-04) or with both bike
  entries excluded (REC-05) gets the same answer; a beginner on skates still has the trail
  (CA-08), since skating is intermediate but the outdoors flag is there.
- **Restriction tags bite as reviewed**: `jump` (impact) leaves only the treadmill walk (REC-01,
  REC-02); `bent_over` empties the rower (REC-03); `single_leg` removes skating (REC-04).
- **The finisher is added only when it fits**: the 45 min strength session with a bike ends with
  a cardio block (BLK-01), the 20 min one does not (BLK-02), nor the declined one (BLK-03); the
  treadmill finisher respects `jump` (BLK-04, a walk); without cardio kit the plan is exactly the
  plan the planner made before #54 (BLK-05).
- **History rotates the option** where there is one to rotate to (HFC-01: treadmill after a bike)
  and repeats it where there is not (HFC-02), as pre-labelled.
- **The hybrid arm** never calls the provider for a cardio session (FIC-01: rules, nothing to
  rank) and adds the same finisher after its own strength ordering.

## History experiment and recognition comparison (issue #85)

`docs/evaluation-audit.md` traces which profile settings and history fields reach the planner and
the AI prompt, lists the personalisation claims the code does not support, and fixes the protocol
of two bounded experiments: the detector versus the vision model on six identical labelled photos
(`equipment_recognition/manifest.experiment1.json`, 12 requests, both coverage views; run on
29 Nov 2026, results in the audit §C2 and `equipment_recognition/experiment1/live/`), and
rules-with-history versus AI-without-history versus AI-with-history on the frozen
`scenarios.history.v1.json` (`history_experiment.py`; 15 scenarios, 30 live calls, criteria in
`rubric.md` §6). The mock arms under `history_experiment/mock/` are a harness check reproduced by
`history_experiment.py --check`; results appear only under `history_experiment/live/` and the
audit note's §C once the owner runs the approved live calls.

## Limitations

- The version-2 set covers each new item at both levels but only six combinations, and the
  version-3 set covers the #53 gear in groups rather than item by item (43 new items); no
  paired human review has been run on either (their `paired_review` flags only mark eligibility).
- The cardio set has no human rating of whether a 56 min steady block is a *good* session; the
  bounds (5–60 min, 5–10 min finisher) are project rules, not training guidance.
- Variety is measured with a synthetic history (the planner's own plans fed back); real users log
  partial sessions.
- Single machine for timing; the hybrid arm's latency is the provider's, not measured here.
- No human rating of plan quality on the expanded catalog (rubric §3) and no live AI arm.
- No scenario reaches the thirteen machine items of #50 (the version-3 set reaches the #53
  machines and cable stations, not those); the photo recognisers have their own, separate
  harness (`evaluation/equipment_recognition/`; both recognisers were run once on six labelled
  stock photos on 29 Nov 2026, `docs/evaluation-audit.md` §C2, and the detector earlier on one
  owner photo, `docs/equipment-recognition.md` §8).

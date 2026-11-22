# Evaluation, baseline v2 — 57-exercise catalog vs the expanded catalog (issue #46)

Baseline v1 (`evaluation/results/`, `evaluation/comparison.md`) measured the planner on the
57-exercise catalog of #2 and is frozen: `run_evaluation.py --check` reruns it against a frozen
copy of that catalog (`evaluation/fixtures/catalog-v1.json`) and must stay byte-identical, so it
can never be moved by a catalog change. Baseline v2 (`evaluation/baseline-v2/`) runs the **same 40
frozen scenarios** (`scenarios.json`, version 1) on both catalogs with the measurements the brief
asked for after the catalog grew: constraint violations by rule, eligible-exercise coverage per
scenario, plan completeness, variety across repeated sessions, and generation time. The expanded
catalog is the committed `data/sample/exercises.json` (511 exercises when this baseline was first
measured; 552 since #50 added 41 machine exercises — the files under `baseline-v2/catalog-expanded`
and `baseline-v2/scenarios-v2` were regenerated on 2026-11-21 and the only values that changed are
`catalog_size` and the `eligible_share` ratios derived from it: no scenario lists a machine, so
every plan, violation count and eligible count is identical). Both deterministic arms are
run: `rules` and `hybrid_mock`; `hybrid_live` was not run (no provider key authorised; the mock
provider says nothing about AI quality, see v1 §2).

Reproduce: `cd backend && uv run python ../evaluation/run_evaluation.py --v2` (writes
`baseline-v2/<catalog>/<arm>/{per_scenario.json,.csv,summary.json,metrics.json,timing.json,run_meta.json}`
and `baseline-v2/comparison.json`, plus the second scenario set under `baseline-v2/scenarios-v2/`,
see below); `--check` verifies v1 and v2 byte-for-byte (except the two machine-dependent files).
CI runs `--check`.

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

| | 57-exercise catalog (v1) | Expanded catalog (511) |
|---|---|---|
| Plans returned / no_plans | 33 / 6 | **36 / 3** |
| Feasible per independent ground truth | 33 | 36 |
| Pre-labelled expected outcome matched | 40 / 40 | 37 / 40 (see note) |
| Constraint violations (equipment · level · restrictions · volume · duration) | 0 · 0 · 0 · 0 · 0 | **0 · 0 · 0 · 0 · 0** |
| Eligible exercises per scenario: mean / median / min | 26.1 / 24 / 0 | **86.1 / 63 / 7** |
| Eligible share of the catalog | 45.8 % | 16.8 % |
| Scenarios with all five movement families available | 20 / 39 | 20 / 39 |
| Distinct patterns per plan (mean) | 3.97 | 4.06 |
| Families covered per plan (mean) / plans covering every available family | 3.61 / 20 | 3.58 / **23** |
| Plans with a named warm-up exercise | 33 / 33 | 36 / 36 |
| Plans within the time budget / mean budget utilisation | 33 / 33 · 80.6 % | 36 / 36 · 86.5 % |
| Variety: mean overlap between consecutive plans | 0.306 | **0.206** |
| Variety: scenarios with an identical consecutive plan | 8 / 33 | **3 / 36** |
| Variety: distinct exercises ÷ slots over 4 sessions | 0.709 | 0.760 |
| Generation time, median / p95 / max (ms, Apple M-series laptop) | 0.09 / 0.56 / 0.59 | 0.35 / 1.75 / 1.76 |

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
- **Generation time** grew with the catalog (about 4 × at the median) and stays well under 2 ms;
  the hybrid arm adds the provider call on top, which the mock does not model.

### The hybrid (mock) arm

| | 57 (v1) | 511 |
|---|---|---|
| Plans / violations | 33 / 0 | 36 / 0 |
| Families covered per plan (mean) | 2.58 | 1.94 |
| Variety: consecutive overlap / identical consecutive plans | 0.85 / 28 | 0.86 / 31 |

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
not an edit. `--v2` writes `baseline-v2/scenarios-v2/{rules,hybrid_mock}/` and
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

## Limitations

- The version-2 set covers each new item at both levels but only six combinations; no
  paired human review has been run on it (its `paired_review` flags only mark eligibility).
- Variety is measured with a synthetic history (the planner's own plans fed back); real users log
  partial sessions.
- Single machine for timing; the hybrid arm's latency is the provider's, not measured here.
- No human rating of plan quality on the expanded catalog (rubric §3) and no live AI arm.
- No scenario reaches the thirteen machine items of #50; the photo-recognition model has its own,
  separate harness (`evaluation/equipment_recognition/`, live evaluation **not run**).

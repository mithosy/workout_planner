# Evaluation, baseline v2 — 57-exercise catalog vs the expanded catalog (issue #46)

Baseline v1 (`evaluation/results/`, `evaluation/comparison.md`) measured the planner on the
57-exercise catalog of #2 and is frozen: `run_evaluation.py --check` reruns it against a frozen
copy of that catalog (`evaluation/fixtures/catalog-v1.json`) and must stay byte-identical, so it
can never be moved by a catalog change. Baseline v2 (`evaluation/baseline-v2/`) runs the **same 40
frozen scenarios** (`scenarios.json`, version 1) on both catalogs with the measurements the brief
asked for after the catalog grew: constraint violations by rule, eligible-exercise coverage per
scenario, plan completeness, variety across repeated sessions, and generation time. The expanded
catalog is the committed `data/sample/exercises.json` (511 exercises). Both deterministic arms are
run: `rules` and `hybrid_mock`; `hybrid_live` was not run (no provider key authorised; the mock
provider says nothing about AI quality, see v1 §2).

Reproduce: `cd backend && uv run python ../evaluation/run_evaluation.py --v2` (writes
`baseline-v2/<catalog>/<arm>/{per_scenario.json,.csv,summary.json,metrics.json,timing.json,run_meta.json}`
and `baseline-v2/comparison.json`); `--check` verifies v1 and v2 byte-for-byte (except the two
machine-dependent files). CI runs `--check`.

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

## Limitations

- Same 40 scenarios as v1, none of which has kettlebells, a barbell, bands or a pull-up bar: the
  expanded catalog's largest additions are not exercised by the suite. A v2 scenario set is the
  natural follow-up (freeze rule: bump the version, never edit version 1).
- Variety is measured with a synthetic history (the planner's own plans fed back); real users log
  partial sessions.
- Single machine for timing; the hybrid arm's latency is the provider's, not measured here.
- No human rating of plan quality on the expanded catalog (rubric §3) and no live AI arm.

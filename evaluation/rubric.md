# Evaluation rubric and human-review procedure

Committed **before** any result in `evaluation/results/` (check `git log -- evaluation/rubric.md`
against `git log -- evaluation/results/`). Brief §5. Scores are proposed project criteria, not
instructor thresholds. The app is not a medical device: "passes" means *rule-compliant on the
tested scenarios*, never "safe".

## 1. Automated metrics (computed by `run_evaluation.py`)

| Metric | Method | Denominator | Proposed target |
|---|---|---|---|
| Hard-rule compliance | every **returned plan** is re-checked by the independent validator (`eval_validator.py`: catalog, equipment, experience, restrictions, volume, duration recomputed from the documented time model) | plans returned | 100 % pass, 0 violations |
| Generator reliability | every scenario ends in a defined outcome: `plan`, `no_plan` with a reason code, `rejected_input` (validation error), or — hybrid only — a reported, validated fallback; exceptions are caught and counted | 40 | 40/40 defined, 0 unhandled errors |
| Feasible-case coverage | a scenario is **feasible** when the independent validator finds ≥ 3 feasible main exercises whose cheapest 2-set prescription fits the budget (pre-labelled in `scenarios.json`, recomputed and cross-checked at run time); count feasible scenarios that received a valid plan; list incorrect no-plans separately | feasible scenarios | ≥ 90 % |
| No-plan appropriateness | for every `no_plan`, was refusing correct (scenario infeasible)? | no-plan responses | all appropriate |
| AI arm integrity (hybrid) | fallback rate, fallback reasons, violations after AI ordering, ids dropped by the rules | hybrid scenarios | 0 violations; failure-injection scenarios all fall back |
| UI logging & persistence | Playwright journey (desktop + 375 px), backend-restart persistence test | smoke cases | all pass |

`no_plan` is never counted as a valid workout.

## 2. Human rubric (1–5 per criterion, per plan)

Rate each plan on its own, then the pair is compared by the sheet.

| Criterion | 1 | 3 | 5 |
|---|---|---|---|
| **Relevance** — fits the scenario's equipment, level and time | wrong for the setting (would need unavailable gear, feels far too hard/easy, or wastes most of the budget) | usable but with an odd choice or a clearly poor use of the time | every exercise is a sensible pick for this setting, level and time budget |
| **Variety** — balanced movement patterns | several exercises hit the same pattern/muscles; obvious gaps (e.g. all pushing) | mostly balanced with one redundancy or gap | balanced lower/upper/core, no redundant pair, order makes sense (compound first) |
| **Practicality** — could be done as written | awkward sequencing, impractical set/rep choices, equipment juggling | doable with minor annoyance | flows naturally; sets/reps/holds and rest are realistic for the level |
| **History awareness** — relation to recent sessions (scored only when the scenario has history; otherwise mark `n/a`) | repeats most of the last session although alternatives exist | partial variation | varies patterns/exercises away from recent sessions where the catalog allows, without dropping essentials |

Overall score per plan = mean of the applicable criteria. Target (proposed): mean ≥ 4 / 5.

## 3. Blind paired-review procedure

1. `run_evaluation.py --review-sheet` writes `results/review/review_sheet.md` with the ≥ 20
   scenarios flagged `paired_review: true`. For each, the two plans (rules vs hybrid) appear as
   **Plan A** and **Plan B** in an order randomised with a fixed seed; the mode labels are written
   only to `results/review/review_key.json`, which the rater must not open before scoring.
2. The rater fills `results/review/human_scores.csv` (one row per scenario and plan letter, four
   criteria, optional comment) without seeing the key.
3. `run_evaluation.py --score` joins scores with the key, reports per-mode means and medians,
   per-scenario deltas (hybrid − rules), the count of scenarios where each mode scored higher, and
   the fallback rate. No significance test is run: n ≈ 20 and one rater.
4. Hybrid plans that fell back to rules are identical to the rules plan; the sheet marks them
   `identical` and they are excluded from the delta (reported as fallback count).

## 4. Rater and limitations (disclosed in `comparison.md`)

- Single rater (the project owner, not a certified trainer): subjective, possible bias; scores are
  indicative only.
- Synthetic scenarios, 57-exercise catalog, no clinical validation, no significance claim.
- The AI arm is scored **only** when produced by a real recorded model (model id, prompt version,
  settings in `run_meta.json`). Mock runs prove integration and fallback behaviour and are never
  scored for quality. Without a live run the AI-quality metrics are reported as `not evaluated`.

## 5. Freeze rule

`scenarios.json` and this rubric are frozen once results are committed. Any later change bumps
`version` in `scenarios.json`, is described in `comparison.md`, and the suite is rerun.

## 6. History experiment (issue #85): three arms, criteria fixed before the live run

Scenarios: `scenarios.history.v1.json` (15: 4 locations × history states none / one session / three sessions / three sessions + older loads, the bodyweight location without the loads state; frozen under the same rule as §5). Arms:
`rules_history` (the shipped baseline: recent sessions and the load-progression rule),
`ai_nohistory` (the live model with recent sessions **and** load hints stripped, also from its
rules fallback) and `ai_history` (hybrid mode as shipped). Mock variants exist for CI only and are
never scored or reported as results.

### 6.1 Automated metrics (`history_experiment.py`, per arm, denominators always written)

| Metric | Definition | Target |
|---|---|---|
| Constraint compliance | independent-validator violations per returned plan; defined outcomes | 0 violations; 15/15 defined |
| History awareness: last-session overlap | plan exercises that were in the most recent session ÷ plan size, next to the number of feasible alternatives outside that session | lower is better when alternatives ≥ plan size |
| History awareness: window overlap | plan exercises in any of the last three sessions ÷ plan size | lower is better, same caveat |
| History awareness: repeated patterns | plan exercises whose pattern was trained in the last session | lower is better when other patterns are feasible |
| Progression: hinted exercises | plan exercises with a load hint; suggestions shown (kg, change, source) | reported |
| Progression: AI loads | AI loads kept (inside one step of the rule) ÷ loads proposed; direction agreement with the rule (same sign of change) | kept ÷ proposed reported; disagreements listed, not judged |
| Latency | per call `ai.latency_ms` (live arms), median / p95 | reported |
| Fallback rate | `actual_mode = rules_fallback` ÷ 12, with reasons; ids dropped by the rules | reported |

### 6.2 Human rubric (1–5 per plan; blind, three plans per scenario in a seeded random order)

The four criteria of §2 (relevance, variety, practicality, history awareness — `n/a` when the
scenario has no history) plus:

| Criterion | 1 | 3 | 5 |
|---|---|---|---|
| **Progression sensibleness** — the suggested loads (scored only when the plan shows loads; otherwise `n/a`) | a suggestion contradicts the last performance (jumps after a very hard session, drops after an easy one) or is missing where history exists | mostly sensible, one odd step | every shown load follows from the last performance and the step is small |

Overall score per plan = mean of the applicable criteria. Identical plans across arms are marked
on the sheet and scored once. Single rater; no significance test; n = 15 scenarios.

### 6.3 Procedure

1. `history_experiment.py --estimate` prints the planned call count and token/cost estimate from
   the real prompts; the owner approves before any live call.
2. `history_experiment.py --live` runs the two live arms (30 calls, retries 0) and records commit,
   model, prompt version, settings, raw rationale, dropped ids, loads, latency and failures.
3. `--review-sheet` writes `history_experiment/review/review_sheet.md` and the key; the rater
   fills `human_scores.csv` without opening the key; `--score` joins them.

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

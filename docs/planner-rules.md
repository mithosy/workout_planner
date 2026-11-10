# Planner rules, scoring and validation (issue #3)

The rules-only planner is a deterministic pipeline: **filter → order → select → prescribe →
estimate → validate**. Every number below is a *project rule* chosen to be conservative and
explainable; none is a medical or clinical limit (brief §4). A plan that passes the validator is
**rule-compliant**, nothing more.

Code: `backend/app/planner/` — `rules.py` (constants), `engine.py` (pipeline),
`validator.py` (shared post-validation), `models.py` (request/response).

## Inputs

| Field | Source | Notes |
|---|---|---|
| available equipment | the chosen location (+ bodyweight, always) | `dumbbells`, `bench`, `mat` |
| minutes | user; 10–90, presets 15 / 20 / 30 / 45 / 60 | |
| level | user: `beginner` or `intermediate` | catalog has `expert` entries that are never prescribed |
| excluded exercise ids | user | must be catalog ids (422 otherwise) |
| excluded tags | user | `overhead`, `jump`, `floor`, `spinal_flexion`, `rotation`, `single_leg`, `inverted`, `bent_over` |
| recent sessions | up to 3 most recent completed sessions, newest first | explicit `recent_sessions` in the request (evaluation, tests) win; otherwise, for a signed-in caller (or when the gate is off) the server loads them from the database (#5): the exercises with at least one logged set in each of the last 3 completed sessions. Anonymous callers get no history (`history_sessions_used = 0`); `use_history: false` makes the call stateless |
| seed | default 0 | only breaks ties; never changes validity |
| goal | `general_strength` (only option) | drives the pattern priority list |

## 1. Filter (hard constraints)

An exercise is **feasible** only if all hold; the first failing reason is counted in
`filter_summary`:

1. every required equipment item is available at the location;
2. its level is allowed: beginner → `beginner` only; intermediate → `beginner` + `intermediate`;
3. its id is not explicitly excluded;
4. none of its tags is excluded;
5. its pattern is not `mobility`/`conditioning` (those are reserved for the warm-up suggestion).

## 2. Order patterns (variety + recovery heuristic)

Priority for general strength: `squat, push_horizontal, pull_horizontal, hinge, core, lunge,
push_vertical, arms, shoulders, calves`. Patterns that appeared in the **most recent** session are
moved to the end of this list (stable order). This is the whole "recovery" rule: it prefers a
different pattern *when one is available*; it does not prevent repetition when nothing else fits.

## 3. Score and select

Each feasible exercise gets `score = 1.0`
`+ 0.5` if the source marks it *compound*
`+ 0.2` if its level equals the user's level
`− 1.0` if it was in the most recent session, or `− 0.5` if in the 2nd/3rd most recent
`− 0.3` if its pattern was trained in the most recent session.

Ties are broken by `sha256(seed:id)` then by id, so output is fully deterministic. Selection
takes the best exercise for each pattern in the ordered list until `n` are chosen; if fewer
patterns than `n` are feasible, the best remaining exercises are added (second exercise of a
pattern). The per-exercise `reason` string records which of these rules applied.

## 4. Prescription

| | beginner | intermediate |
|---|---|---|
| sets | 3 (2 when the budget is tight) | 3 (2 when tight) |
| reps (dynamic) | 10; core 12 | 12; core 15 |
| hold (static, `force == static`, e.g. plank) | 30 s | 45 s |
| rest between sets | 60 s | 75 s |

## 5. Time estimate (transparent)

`total = warm_up + Σ(work + rest + transition)` where, per exercise:

- `work = sets × reps × seconds_per_rep` (compound 4 s, isolation 3 s) or `sets × hold`;
- `rest = (sets − 1) × rest_seconds`;
- `transition = 60 s` (setup and moving on);
- `warm_up = 3 min` fixed allowance; if a feasible mobility/conditioning exercise exists it is
  named as the suggestion.

Search order for a plan that fits the budget: 5, 4, 3 exercises at 3 sets, then 5, 4, 3 at
2 sets. The first fit is returned; the planner never pads a plan to fill spare time.

## 6. `no_plan` outcomes (never a forced workout)

| `reason_code` | When |
|---|---|
| `no_feasible_exercises` | nothing survives the filter |
| `too_few_feasible_exercises` | fewer than 3 survive |
| `time_budget_too_small` | even 3 × 2 sets + warm-up exceed the budget; `minimum_minutes` is reported |
| `internal_validation_failed` | the generated plan failed the validator (a bug guard; returns no plan rather than an invalid one) |

## 7. Shared validator (`validator.py`)

Runs on every returned plan — rules-only now, AI-selected in #4 — and recomputes time from the
prescription rather than trusting the planner:

| Rule | Check |
|---|---|
| catalog | every id (incl. warm-up) exists in the pinned catalog |
| equipment | required items ⊆ location equipment |
| experience | exercise level allowed for the user level |
| restrictions | no excluded id, no excluded tag |
| volume | 3–5 exercises, no duplicates, 2–4 sets, 5–20 reps or 15–60 s holds, exactly one of reps/hold, ≤ 18 total sets |
| time | recomputed total ≤ budget |

`GenerateResponse.validator` carries the result; the API never returns `status: "plan"` with
`validator.passed == false`.

## Evaluation hooks (for #6)

`generate(catalog, PlannerInput)` is pure and database-free, `validate_plan` is callable on any
`Plan`, and `filter_summary` + `explanation` expose why a result happened. The 40-scenario suite
will call these directly with fixed inputs and seeds; the independent evaluation validator in #6
re-implements the checks separately from this module.

### Tight-budget fallback (added after the #6 evaluation)

The search above picks one exercise per pattern in priority order and only then checks the
time. Two frozen evaluation scenarios (TB-07, TB-09) showed that this can refuse a budget that
*cheaper* feasible exercises would fit (e.g. three isolation exercises × 2 sets). When the whole
search fails, the engine now tries the cheapest feasible combinations at 2 sets (5 → 3 exercises,
ordered by estimated seconds, then the seeded tie-break) and returns the first one that fits and
validates, with the explanation "Tight budget: …". Only when that also fails is
`time_budget_too_small` returned. This makes the planner's `no_plan` consistent with the
independent feasibility definition used by the evaluation (`evaluation/eval_validator.py`).

## 6. Hybrid variant: AI reranking with the same validation (#4)

`mode: "hybrid"` changes only **who orders the feasible candidates**; everything else is the
rules planner above.

1. The filter (§1) runs first. The model receives **only** the feasible candidate ids with name,
   pattern, level, mechanic and equipment, plus short non-sensitive context: goal, experience
   level, time budget, available equipment and the recent-session exercise ids. No excluded,
   infeasible or unknown id, no personal data, no health history.
2. The provider returns strict JSON (`selected_ids`, `rationale`) under a JSON schema
   (`app/ai/reranker.py`, prompt version `v1`). Parsing is strict: anything else is
   `malformed_output`.
3. Ids are validated against the candidate list: unknown, excluded or infeasible ids are
   **dropped** and counted (`ai.dropped_ids`); duplicates collapse. Fewer than 3 valid ids is
   `invalid_ids`.
4. The engine prescribes the AI-ordered exercises with the same §4 rules and runs the same
   search (5→3 exercises, 3 then 2 sets) and the same validator (§5). If nothing fits, the reason
   is `validation_failed`.
5. On any failure — `disabled` (provider `none`), `no_key`, `timeout`, `provider_error`,
   `refusal`, `malformed_output`, `invalid_ids`, `validation_failed` — the rules planner runs and
   the response reports `actual_mode: "rules_fallback"` with `ai.fallback_reason`. A successful
   AI plan reports `actual_mode: "hybrid"`; a plain request reports `"rules"`.

The response always records `ai.provider`, `ai.model`, `ai.prompt_version`, `ai.latency_ms` and
the model's truncated `rationale` for the evaluation (#6). The API key is read from
`AWP_AI_API_KEY` only, never logged or returned. There are no retries: one bounded call
(`AWP_AI_TIMEOUT_SECONDS`, default 15 s) per request. `AWP_AI_PROVIDER=mock` is a deterministic
stand-in (candidates in reverse order) for integration checks and demos; it proves the
plumbing, not AI quality.

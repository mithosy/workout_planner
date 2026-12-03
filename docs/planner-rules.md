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
| available equipment | the chosen location (+ bodyweight, always) | `dumbbells`, `bench`, `mat`, `kettlebells`, `barbell`, `bands` (since #44), `pull_up_bar`, `medicine_ball`, `exercise_ball`, `ez_curl_bar`, `foam_roller` (since #46), thirteen specific machines (since #50), and since #53 the implements, strongman kit, cable stations and further machines of `docs/catalog-audit.md` §9 — 67 selectable items in all, each unlocking only the exercises whose complete list it completes |
| minutes | user; 10–90, presets 15 / 20 / 30 / 45 / 60 | |
| level | user: `beginner` or `intermediate` | catalog has `expert` entries that are never prescribed |
| excluded exercise ids | user | must be catalog ids (422 otherwise) |
| excluded tags | user | `overhead`, `jump`, `floor`, `spinal_flexion`, `rotation`, `single_leg`, `inverted`, `bent_over` |
| excluded body areas | user (#87) | `neck`, `shoulders`, `chest`, `upper_back`, `lower_back`, `core`, `arms`, `hips`, `quads`, `hamstrings`, `glutes`, `calves`; each stands for the catalog's `primary_muscles` strings listed in §14. The signed-in user's **limits for every workout** (profile) are unioned into all three exclusion inputs server-side (§14) |
| recent sessions | up to 3 most recent completed sessions, newest first | explicit `recent_sessions` in the request (evaluation, tests) win; otherwise, for a signed-in caller (or when the gate is off) the server loads them from the database (#5): the exercises with at least one logged set in each of the last 3 completed sessions. Anonymous callers get no history (`history_sessions_used = 0`); `use_history: false` makes the call stateless |
| seed | default 0 | only breaks ties; never changes validity |
| goal | `general_strength` (default) or `cardio` (#54) | strength drives the pattern priority list; cardio is one steady-state block after the warm-up (§13) |
| cardio_block | default `true` (#54) | strength sessions only: allow a 5–10 min cardio finisher when the location has cardio kit, the budget is 30 min or more and time is left (§13) |

## 1. Filter (hard constraints)

An exercise is **feasible** only if all hold; the first failing reason is counted in
`filter_summary`:

1. every required equipment item is available at the location (a machine exercise requires its one
   specific machine plus any bench or mat its instructions demand; photo recognition (#50) only
   ever *suggests* equipment for the user to confirm into the location, so this rule is unchanged);
2. its level is allowed: beginner → `beginner` only; intermediate → `beginner` + `intermediate`;
3. its id is not explicitly excluded;
4. none of its tags is excluded;
5. none of its **primary** muscles belongs to an excluded body area (#87, §14; secondary muscles
   do not count — nearly everything works the core or the shoulders a little);
6. its pattern is not `mobility`/`conditioning` (those are reserved for the warm-up suggestion).

Every exercise the filter sees has a reviewed or rule-accepted annotation: the importer never
imports a source entry whose equipment, pattern or restriction tags are flagged as ambiguous
(`data/sample/annotations.v1.json`, `docs/catalog-audit.md` §5), so "no tags" always means "no
restriction applies", never "nobody checked". Restriction tags are assigned conservatively (when in
doubt a tag is added), so an exclusion may remove a few harmless exercises.

## 2. Order patterns (variety + recovery heuristic)

Priority for general strength: `squat, push_horizontal, pull_horizontal, pull_vertical, hinge,
core, lunge, push_vertical, arms, shoulders, calves, neck` (`pull_vertical` — pull-ups and
chin-ups, which need a pull-up bar — was added in #46; `neck` in #53, always last, see §12). Patterns that appeared in the **most recent** session are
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
| restrictions | no excluded id, no excluded tag, no primary muscle in an excluded body area (#87) |
| volume | 3–5 exercises, no duplicates, 2–4 sets, 5–20 reps or 15–60 s holds, exactly one of reps/hold, ≤ 18 total sets; at most one `neck` exercise, and it is the last exercise (#53, §12) |
| time | recomputed total ≤ budget |

`GenerateResponse.validator` carries the result; the API never returns `status: "plan"` with
`validator.passed == false`.

## Evaluation hooks (for #6)

`generate(catalog, PlannerInput)` is pure and database-free, `validate_plan` is callable on any
`Plan`, and `filter_summary` + `explanation` expose why a result happened. The 40-scenario suite
will call these directly with fixed inputs and seeds; the independent evaluation validator in #6
re-implements the checks separately from this module.

## 8. Tight-budget fallback (added after the #6 evaluation)

The search above picks one exercise per pattern in priority order and only then checks the
time. Two frozen evaluation scenarios (TB-07, TB-09) showed that this can refuse a budget that
*cheaper* feasible exercises would fit (e.g. three isolation exercises × 2 sets). When the whole
search fails, the engine now tries the cheapest feasible combinations at 2 sets (5 → 3 exercises,
ordered by estimated seconds, then the seeded tie-break) and returns the first one that fits and
validates, with the explanation "Tight budget: …". Only when that also fails is
`time_budget_too_small` returned. This makes the planner's `no_plan` consistent with the
independent feasibility definition used by the evaluation (`evaluation/eval_validator.py`).

## 9. Hybrid variant: AI reranking with the same validation (#4)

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
   search (5→3 exercises, 3 then 2 sets) and the same validator (§7). If nothing fits, the reason
   is `validation_failed`.
5. On any failure — `disabled` (provider `none`), `no_key`, `timeout`, `provider_error`,
   `refusal`, `malformed_output`, `invalid_ids`, `validation_failed` — the rules planner runs and
   the response reports `actual_mode: "rules_fallback"` with `ai.fallback_reason`. A successful
   AI plan reports `actual_mode: "hybrid"`; a plain request reports `"rules"`.

The response always records `ai.provider`, `ai.model`, `ai.prompt_version`, `ai.latency_ms` and
the model's truncated `rationale` for the evaluation (#6). `AWP_AI_PROVIDER` selects the live
provider, `claude` or `openai` (#66); both receive the same prompt and schema and share every
rule in this section. The API key is read from `AWP_AI_API_KEY` only (the selected provider's
key), never logged or returned. There are no retries: one bounded call
(`AWP_AI_TIMEOUT_SECONDS`, default 15 s) per request. `AWP_AI_PROVIDER=mock` is a deterministic
stand-in (candidates in reverse order) for integration checks and demos; it proves the
plumbing, not AI quality.

## 11. Suggested load: progression from the user's own sets (#39, #40)

Not a planner rule (it never changes which exercises are chosen) but shown next to each
exercise that uses a weight, in the plan, the exercise player and the review.

- **History used:** for each exercise, the most recent completed session (up to the last 20) in
  which at least one set logged a weight. Nothing else is read.
- **Rule (`app/planner/progression.py`):** working weight = the heaviest logged set. Step by gear
  (#90, `gear_for`): free weights (dumbbells, kettlebells, a plate, a dip belt or neck harness)
  1 kg below 10 kg and 2 kg from 10 kg; a bar (barbell, EZ bar, trap bar, axle, Smith machine)
  2.5 kg; a pin stack (every machine and cable station) 5 kg. Mean of the recorded 1–10 efforts,
  when any.
  - very hard (mean effort ≥ 9) **or** clearly short (a set under 80 % of the planned reps) →
    **one step down**, never below one step;
  - every logged set reached the planned reps **and** effort was ≤ 6 or not recorded →
    **one step up**;
  - otherwise → **hold**.
  - No weight in history: for an exercise on loaded gear, a first-time note in that gear's words
    ("pick one you can do N reps with two in reserve", "load the bar so…", "set the pin where…")
    and no number; for bodyweight, bands, balls, ropes and the strongman kit, nothing (`gear_for`
    is None). Before #90 only dumbbell exercises got the note.
  - Every suggestion carries its `gear`; the exercise player steps the weight by that gear's
    increment and offers quick picks around the suggestion (or a starting ladder of 4–12 steps).
- **Every suggestion carries its basis** ("Last time 12 kg × 10/10/10 reps, effort 6/10 · one
  step up") and its source. A change in suggested load is bookkeeping about what was lifted, not a
  measured change in strength.
- **Hybrid mode (#40):** candidates with a hint are sent to the model with `rule_kg`, `step` and
  the basis (prompt version `v2`; without hints the `v1` prompt is byte-identical to before). The
  model may return `loads`; a load is kept only for a selected exercise that has a hint, is a
  number, and lies within one step of `rule_kg`; everything else is dropped and counted in the
  explanation. Kept loads show `source: "ai"` with "· tuned by AI" appended to the basis. The
  mock provider proposes `rule_kg + step` for every selected hinted exercise, so the path is
  exercised in tests without a live call.
- **Persistence:** the suggestion shown when the plan was made is stored with the session
  exercise (`suggested_weight_kg`, `suggestion_change`, `suggestion_source`,
  `suggestion_basis`), so the player shows the same number later. The review prefills the
  weight field with it.
- **Anonymous callers** (gate on, not signed in) never see history, so their plans carry no
  suggestion.

## 12. Neck work: an accessory block (#53)

The catalog has five `neck` exercises since #53: two bodyweight isometric holds (beginner) and
three loaded flexion/extension movements on a bench with a plate or a head harness
(intermediate). They are main-pattern exercises with the ordinary prescription (holds for the
isometrics, reps for the loaded ones), with three extra rules, all project choices:

- `neck` is **last in the priority list** (§2), so it enters a plan only when fewer than five
  other patterns are feasible — it never displaces a squat, push, pull, hinge or core slot. A
  location with the usual equipment therefore never shows a neck exercise; a bare location with a
  few options left (the E-Z bar alone, two curls) may close with one.
- **At most one** neck exercise per session, in every search path (pattern pick, second pass,
  tight-budget fallback). The validator rejects a second one.
- A neck exercise is **always the last exercise** of the plan, whatever the recovery heuristic did
  to the pattern order; the validator rejects a neck exercise before the rest.

The independent evaluation validator mirrors the cap and the placement, and its "cheapest
rule-compliant workout" counts at most one neck isometric among the three cheapest exercises.

## 13. Cardio: a duration, never sets and reps (#54)

The catalog has 14 `cardio` entries since #54 (stationary bike, treadmill walk/jog/run, elliptical,
rower, stair climber and stepmill, jump rope, prowler sprint, and cycling, skating and trail
running/walking outdoors). None is bodyweight-only: each needs its machine or kit, and cycling,
skating and trail work need the `outdoors` item as well. They are never strength mains: the
filter keeps them in a pool of their own (`filter_summary.cardio_options`) and they obey the same
equipment, level and restriction-tag rules as everything else (running and jogging carry `jump`
as the impact tag, so "no jumping" leaves the treadmill walk; the rower carries `bent_over`;
skating `single_leg`).

**A cardio session** (`goal: "cardio"`) is the 3 min warm-up, one cardio exercise for the time
that is left minus one 60 s transition, capped at **60 min** and never shorter than **5 min**,
then nothing else. It is prescribed as `duration_seconds` with `sets: 1` and no reps, hold or
rest; the player runs a minutes timer and the user logs the minutes actually done. The option is
chosen like a strength exercise (level match, recently done ones score lower, seeded tie-break)
without the compound bonus. With no feasible cardio option the answer is `no_plan` with
`no_cardio_option` — never a strength plan in disguise. The 10 min request floor already covers
the cardio minimum (3 + 5 + 1 = 9), so a cardio session is never refused for time through the
API. Hybrid mode has nothing to rank in a one-block plan, so a cardio session is always rules-only
and the provider is not called.

**A cardio finisher** is appended to a strength plan when `cardio_block` is on, the location has
a feasible cardio option, the budget is **30 min or more** and, after the strength selection, at
least 5 min + one transition are left: the block is the spare time rounded down to whole minutes,
between **5 and 10 min**, always the last exercise (after a neck exercise, if any). It is added
only if the whole plan still passes the validator; it never displaces a strength exercise, and a
plan without it is exactly the plan the planner made before #54.

The validator (§7) checks all of it: a cardio exercise has a duration and nothing else, one set,
within the session or block bounds; a strength exercise never has a duration; a cardio session is
exactly one cardio block; a strength session has 3–5 strength exercises and at most one cardio
block, last; the recomputed time counts the duration as work. The independent evaluation
validator mirrors these rules and its feasibility ground truth for `goal: cardio` is "a cardio
option exists and the budget covers warm-up + 5 min + transition".

## 14. Body areas to rest, and limits for every workout (#87)

A user can rest a **body area** for the day or for every workout. The twelve areas map to the
catalog's `primary_muscles` strings in one module, `app/catalog/body_areas.py`, which
`GET /api/exercises` serves as `body_areas` so the frontend never writes a muscle name down:

| Area | Primary muscles |
|---|---|
| Neck | `neck` |
| Shoulders | `shoulders` |
| Chest | `chest` |
| Upper back | `middle back`, `lats`, `traps` |
| Lower back | `lower back` |
| Core | `abdominals` |
| Arms | `biceps`, `triceps`, `forearms` |
| Hips | `adductors`, `abductors` |
| Quads | `quadriceps` |
| Hamstrings | `hamstrings` |
| Glutes | `glutes` |
| Calves | `calves` |

Every primary-muscle string in the catalog belongs to exactly one area (tested). An exercise is
excluded when **any** of its primary muscles is in a rested area; secondary muscles are ignored
on purpose (they would empty most locations). The filter counts these in
`filter_summary.removed_excluded_body_area`, the explanation names the rested areas when there
are any (and is byte-identical to before when there are none), the shared validator rejects a
plan whose exercise or warm-up works a rested area, and the independent evaluation validator
transcribes the same table by hand (`evaluation/eval_validator.py`, cross-checked by a test).

**Limits for every workout** are the same three exclusion inputs (tags, body areas, exercise
ids) saved on the profile (`PUT /api/profile`: `always_excluded_tags`,
`always_excluded_body_areas`, `always_excluded_exercise_ids`). On `POST /api/workouts/generate`
the server reads the caller's profile and takes the **union** of each profile list with the
request's list, so a client can add limits for the day but never drop one. The response reports
what came from the profile in `from_profile`, and the plan form draws those as dashed, locked
chips. No request flag turns the merge off (`use_history: false` only skips the session history);
the evaluation calls the engine directly and never sees a profile. These are project rules about which exercises are offered, not
medical advice: an exercise that passes them may still be wrong for a given injury.

## 10. Where each rule comes from

The instructor asked how workout quality and safety are checked. The honest answer has two
parts: the checks are the validator rules in §7, and the numbers behind them are **project
rules**. No public dataset maps exercises to injuries or safe limits, so nothing here is learned
from data. Where published exercise guidance exists, the table says whether a rule follows it or
departs from it. Passing these rules means *rule-compliant*, not safe, and nothing here is
medical advice.

| Rule in this project | Published guidance | Relationship |
|---|---|---|
| Cover different movement patterns (priority list in §2, one exercise per pattern first) | WHO 2020: adults should do muscle-strengthening activities at moderate or greater intensity that involve all major muscle groups on 2 or more days a week [W] | Follows the intent (all major groups). Weekly frequency is the user's choice and is not enforced |
| 3 sets by default, 2 when time is tight; validator allows 2–4 | ACSM 2011: 2–4 sets for most adults; a single set can be effective for novices [A11] | Within the range |
| 10 or 12 repetitions (core 12 or 15); validator allows 5–20 | ACSM 2011: 8–12 repetitions for strength in most adults, 10–15 for beginners and middle-aged or older people, 15–20 for muscular endurance [A11]. ACSM 2009: novice loads in an 8–12 repetition-maximum range [A09] | Within the ranges. The app prescribes repetitions only; the load is chosen by the user |
| Rest between sets: 60 s beginner, 75 s intermediate | ACSM 2011: 2–3 minutes between sets in multiple-set training [A11] | **Departs from the guidance.** Shorter rests are a project choice so that short sessions fit; a limitation to state in the report |
| Recovery heuristic: patterns and exercises from the last sessions are ranked lower (§2–3) | ACSM 2011: about 48 hours of rest between sessions for the same muscle group [A11] | **Weaker than the guidance.** The app has no time-based rule: it demotes recent work but never forbids it, and does not know how long ago the last session was |
| Warm-up: fixed 3-minute allowance with a suggested movement | No source checked | Project choice, kept short on purpose |
| Level rule: beginners get only beginner-labelled exercises; expert-labelled exercises are never prescribed | None. Uses the `level` label in free-exercise-db | Project choice. The dataset's labels are themselves unvalidated |
| Restriction tags (`overhead`, `jump`, `floor`, `spinal_flexion`, `rotation`, `single_leg`, `inverted`, `bent_over`) | None | Assigned by the project from each exercise's description so a user can avoid movements (by hand for 95 exercises, by documented text rules for the rest, with a reviewed sample: `docs/catalog-audit.md` §6). Not a list of contraindications |
| Body areas to rest (§14): twelve areas over the source's primary-muscle labels, primary only | None | A grouping of the dataset's own `primaryMuscles` labels, unvalidated like the labels themselves. Resting an area removes exercises whose main work is there; it does not catch every exercise that loads the area |
| Volume caps: 3–5 exercises, at most 18 sets in total | None specific | Project choice to keep sessions modest |
| Holds: 30 s or 45 s; validator allows 15–60 s | No source checked | Project choice |
| Time model: 4 s per compound repetition, 3 s per isolation repetition, 60 s per transition | None | Project estimate, not measured on real workouts |
| Cardio: one steady block of 5–60 min as a session, 5–10 min as a finisher after strength (§13) | WHO 2020: 150–300 min of moderate aerobic activity a week [W] | Durations are project bounds that fit the app's time budgets; the weekly total is the user's to track (Progress shows cardio minutes) |

References (the ACSM figures above were taken from secondary summaries; check the primary papers
before citing them in the report):

- **[W]** Bull FC et al. *World Health Organization 2020 guidelines on physical activity and
  sedentary behaviour.* Br J Sports Med 2020;54:1451–1462.
  https://www.ncbi.nlm.nih.gov/books/NBK566048/
- **[A11]** Garber CE et al. *Quantity and quality of exercise for developing and maintaining
  cardiorespiratory, musculoskeletal, and neuromotor fitness in apparently healthy adults.*
  ACSM position stand. Med Sci Sports Exerc 2011;43(7):1334–1359.
  doi:10.1249/MSS.0b013e318213fefb. Summary table used here:
  https://www.unm.edu/~lkravitz/Article%20folder/ACSMGuidelinesUNM.pdf
- **[A09]** American College of Sports Medicine. *Progression models in resistance training for
  healthy adults.* Position stand. Med Sci Sports Exerc 2009;41(3):687–708.
  https://pubmed.ncbi.nlm.nih.gov/19204579/ — ACSM has since published an update to this stand;
  check it before relying on the 2009 figures.

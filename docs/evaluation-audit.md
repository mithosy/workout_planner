# Evaluation audit: what reaches the planner and the AI, and two bounded experiments (issue #85)

Audited at commit `6ef20ae` (main, 28 Nov 2026) by reading the code paths, not the documentation.
Part A is the trace and the list of personalisation claims that the code does not support. Part B
defines the two experiments — cases, scoring criteria, caps and cost — **before** any live run.
Part C is filled in only from recorded runs.

## A. Field trace

### A1. Profile settings → generate request → planner → prompt

| Profile field (`profiles` table, `/api/profile`) | Sent by the plan form (`frontend/app/plan/plan-form.tsx`) | In `GenerateRequest` → `PlannerInput` (`backend/app/routes/workouts.py`) | In the AI prompt (`backend/app/ai/reranker.py::build_request`) | Verdict |
|---|---|---|---|---|
| `level` (beginner / intermediate) | yes — `const level = profile.level` | `level` → `inp.level`; filters the catalog (`engine.filter_catalog`), prescription and time model | yes, `experience_level` | **used** |
| `ai` (toggle) | yes — `mode = profile.ai ? "hybrid" : "rules"` | `mode` selects the reranker | n/a | **used** |
| `goal` (fitness / strength / cardio) | **no** — the form has its own per-plan goal chip (`general_strength` / `cardio`, default `general_strength` on every visit) | the form's chip, not the profile value | **no** — the prompt hard-codes `"goal": "general strength"` whatever the request says; a `cardio` request never reaches the model (the cardio path is rules-only by design, `engine.py` "#54") | **not used**: the profile goal has no effect on any plan or prompt |
| `display_name` | no | no | no | not used (correct: no personal data in the prompt) |
| `avatar` | no | no | no | not used (correct) |

### A2. Historical workout fields → planner → prompt

Source: `sessions`, `session_exercises`, `set_logs` (`backend/app/routes/sessions.py`).

| Stored field | How it reaches the planner | In the prompt | Verdict |
|---|---|---|---|
| completed sessions' **exercise ids** (exercises with ≥ 1 logged set, last 3 completed sessions, newest first) | `recent_exercise_ids()` → `inp.recent_sessions`; used by `engine.recent_patterns` (patterns of the **most recent** session move to the end of the priority list) and `engine.score` (−1.0 if in the last session, −0.5 if in the 2nd/3rd, −0.3 if its pattern was trained last time) | yes, `recent_sessions_exercise_ids` (ids only, no dates, no patterns) | **used** (rules: last session's patterns + 3-session recency penalty; AI: raw id lists) |
| per-set **weight_kg**, **reps**, **planned_reps**, **effort** (1–10) of the most recent completed session that logged a weight for that exercise (up to 20 sessions back) | `load_hints_from_history()` → `progression.hint_from()` → `inp.load_hints[exercise_id]` = rule_kg, step, change, basis string | yes, when any candidate has a hint: `load_hints` = `{id, rule_kg, step, last: basis}` and prompt version `v2` with the `loads` output | **used** for the suggested load only; never changes which exercises are chosen |
| per-set **hold_seconds** (static exercises) | read by `hint_from` only as "sets"; no weight → no hint | no | **not used** for progression of static exercises |
| per-set **active_seconds / rest_seconds**, per-exercise finish time, session `total_minutes` | not read by the planner | no | not used (progress summary only) |
| per-exercise **note** ("how it felt", ≤ 280 chars) | not read by the planner | no | **not used** |
| session **dates / spacing** (when the last session was) | not read; "recent" means list order only | no | not used (no recovery-by-time rule) |
| cardio blocks in history | counted among exercise ids like any other | ids only | used only as ids |
| `use_history: false` | skips both the id lookup and the load hints | — | stateless call, as documented |

### A3. What the model receives, verbatim fields (`build_request`, prompt `v1` / `v2`)

`task`, `goal` (constant "general strength"), `experience_level`, `time_budget_minutes`,
`available_equipment`, `recent_sessions_exercise_ids`, `candidates` (id, name, pattern, level,
mechanic, equipment — **feasible ids only**), and `load_hints` when present. Nothing else: no
exclusions (already filtered), no name, no notes, no dates, no effort except inside the hint's
basis string ("Last time 12 kg × 10/10/10 reps, effort 6/10 · one step up").

### A4. Personalisation claims checked against the code

| Where the claim is made | Claim | Code | Verdict |
|---|---|---|---|
| Profile page (`profile-form.tsx`): "Main goal … Shown on your profile for now; suggestions will use it later." | honest: not used yet | not used (A1) | **supported wording**; but the field is still offered as a setting, and `routes/profile.py` says it exists "so #68 / #69 can read the goal" — #68 is open. Keep the sentence until #68 lands. |
| Profile page: level "Used whenever you plan a workout" | level drives the plan | `profile.level` → request | **supported** |
| Profile page / README: "Let AI order my exercises when available … rules planner always checks the result" | AI toggle + validation | `mode` + shared validator + fallback | **supported** |
| README → Usage: "Your level and whether the AI may order the exercises come from your profile" | | | **supported** |
| README → Usage: "Each exercise with a weight shows a suggested kg, progressed from your own last session" | every weighted exercise | `suggest()` returns a number only when a hint exists; with **no** weighted history it returns the "first time with a weight here" text only for **dumbbell** exercises (`Equipment.dumbbells in ex.equipment`) — a barbell, kettlebell or machine exercise with no history shows nothing | **partially supported**: true once a weight was logged; the first-time guidance exists for dumbbells only |
| README → Usage: "The planner automatically varies the next plan against your last three completed sessions" | three sessions | recency penalty uses 3 sessions; the pattern re-ordering uses only the **most recent** one | **supported with a nuance** (patterns: last session only) |
| README → Usage, hybrid: "the model may tune [the load] within one step either way" | | `parse_loads` + `within_band` | **supported** |
| Report draft / planner-rules §2 "recovery heuristic" | recovery | it is a pattern-ordering preference, not time-based recovery; `planner-rules.md` says so | **supported as written** ("heuristic"); do not call it recovery tracking |
| Today tab: "suggested next location (a simple rule…)" | | computed in the browser from completed workouts, not by the planner | supported, and outside the planner |
| Prompt `SYSTEM_PROMPT`: "Pick the best ordered subset for the user's context" | context | the context is A3; the model never sees the goal the user chose (constant string), notes or effort history | **overstated inside the prompt itself**: the "context" is thin, and the `goal` field is misleading when the user asked for cardio (that request never reaches the model, so harmless today) |

Unsupported or partially supported, in one list: (1) profile **goal** affects nothing (UI says so,
but the setting exists and the route comment promises future use); (2) the prompt's `goal` is a
constant, not the user's choice; (3) **first-time load guidance** covers dumbbells only; (4)
**static-exercise progression** (holds) does not exist; (5) **notes and effort** never reach the
planner or the model except as a folded basis string; (6) **time since the last session** is not
a factor. None of these contradicts the report draft's wording, which claims rule compliance and
"history varies the next plan and progresses the loads", but the README's "each exercise with a
weight" sentence should say "once you have logged a weight for it".

### A5. What the existing harnesses do and do not measure

- `evaluation/run_evaluation.py`: builds `PlannerInput` **without `load_hints`**, so the
  progression rule and the `v2` loads prompt have **never been exercised by the suite**; latency is
  deliberately stripped from per-scenario files; fallback rate is in `summary.json → ai_arm`;
  history awareness is left to the human rater (`history_awareness` column), with no automatic
  overlap metric. The live arm (`--live`) exists but was never run.
- `evaluation/equipment_recognition/`: `run_live.py` records both providers per photo with the
  detector asked at confidence 0.05 so thresholds are applied offline; `score.py` already reports
  per-item precision/recall, false suggestions on negatives, ambiguity questions, latency, token
  cost, and end-to-end "feasible with labelled / with TP / wrongly unlocked by FP". It does **not**
  report valid exercises lost (labelled-minus-TP as a count the user would miss), a correction
  burden (how many ticks, unticks and questions the user must handle), or the detector's
  performance **restricted to its own 13 classes** separately from the 76-id full coverage, which
  makes a Roboflow-vs-vision comparison unfair to the detector on items it cannot name.
- Retries: both AI providers and both vision clients are built with `max_retries=0`
  (`provider.py`, `vision.py`); the Roboflow client is one `httpx` POST without a retry transport.
  Confirmed in code; the runner records it.
- Data available on 29 Nov 2026: the live gallery holds **4** location photos, of which **3 are
  distinct** (photos 3 and 4 are the same bytes, sha `ad9614bf…`); their stored captions are the
  app's own recognition output, **not** ground truth, and photos 2–4 look like downloaded test
  images (554×554 and 800×500) whose source must be recorded in the manifest. No AI key and no
  photos exist in the development environment; the key is on the VPS.

## B. Protocols (fixed before any live run)

### B1. Experiment 1 — Roboflow detector vs GPT vision model on identical labelled photos

**Cases.** Five photos the owner labels in `evaluation/equipment_recognition/manifest.experiment1.json`
(every catalog item visible, `unsupported_present` for the rest, source/licence in `notes`), one
`group` per physical place, all `split: eval` (no threshold tuning on this set; the production
threshold 0.4 is applied offline, and a sweep is reported for information only). Identical bytes
are rejected by the runner (a duplicated photo counts once). Initial cap: **5 photos × 2 providers
= 10 requests**, `--max-requests 10`, retries 0 (asserted at start and written to `raw.json`).
No automatic expansion: a second run is a new, separately approved command.

**Scoring (offline, `score.py --mode all --coverage both`).** Per mode (`roboflow`, `vision`,
`both`) and per coverage view:
- *full*: the 76 catalog equipment ids (what the app can use);
- *shared*: only the equipment the detector's label map can name (13 classes → the ids of
  `label_map.v1.json`); labels and suggestions outside that set are ignored on both sides.

Metrics, each with its denominator: equipment precision and recall (image-level set matching,
micro and per class); **valid exercises lost** = catalog exercises feasible with the labelled
equipment but not with the confirmed TP set, per user level; **incorrectly unlocked exercises** =
feasible with TP ∪ FP but not with the labelled set; **correction burden** = unticks (FP + wrong
ambiguity questions) + ticks (FN the user must add by hand) + questions (ambiguity prompts),
reported as a total and per image; false suggestions on negatives; latency p50/p95 per provider;
recorded tokens and cost per photo (vision), credits per image (detector, from the dashboard).

**Reading rule.** The shared view compares the two recognisers on the same vocabulary; the full
view shows what the app gains from the larger vocabulary. A difference on 5 photos is a
qualitative finding, not a rate; no significance claim.

**Amendment of 29 Nov 2026, written before the run (labels and rules frozen here).** The owner
supplied six stock photos with one primary label each and confirmed the secondary labels; the
final manifest lists 6 photos, 15 labelled ids, one pure negative (`exp1_06_no_equipment.jpg`, a
living room). The owner approved **one run of all six photos: 6 × 2 providers = 12 requests**,
`--max-requests 12`, retries 0, within the printed estimate (vision ≤ 0.0032 USD on
`gpt-6-luna`; 6 detector images on the free tier); no purchase, no expansion. Mapping rules fixed
before the run:

| Photo | Owner's label | Frozen reference set | Rule |
|---|---|---|---|
| `exp1_01_air_bike.webp` | air bike | `stationary_bike`, `exercise_ball`, `weight_plate`, `gymnastic_rings` | the catalog has no air-bike id; `stationary_bike` is the only id that counts as a hit for the bike. `elliptical`, `rowing_machine` or any other id for it is a false positive. The rack has no bar in view: `barbell` is not labelled, so a `barbell` suggestion is a false positive |
| `exp1_02_bench_press.webp` | bench press | `barbell`, `bench`, `weight_plate`, `kettlebells`, `dumbbells` | `smith_machine` for the half rack is a false positive (free bar on J-hooks) |
| `exp1_03_pec_rear_delt_fly.jpg` | rear delt / pec fly machine | `chest_fly_machine`, `rear_delt_fly_machine` | a combination unit: **both ids are labelled present and each is scored as its own item** (suggesting one of the two gives one TP and one FN; no partial credit beyond that). A primary-label hit (either id suggested) is read off `raw.json` by hand and reported as exploratory |
| `exp1_04_utility_bench.jpg` | utility bench | `bench`, `dumbbells` | the machines at the back right were not confirmed and are **not** labelled; a `stationary_bike` (or other) suggestion for them counts as a false positive under the frozen labels and is disclosed as a known ambiguity |
| `exp1_05_leg_extension.jpg` | plate-loaded leg extension | `leg_extension_machine` | no plates are loaded, so `weight_plate` is a false positive |
| `exp1_06_no_equipment.jpg` | no equipment | (empty) | every suggestion is a false positive |

**Shared view on this set.** The detector's label map names 14 ids; of the 15 labelled ids only
`chest_fly_machine` (photo 03) and `leg_extension_machine` (photo 05) are in it. In the shared view
the other 13 labels are ignored and photos 01, 02, 04 and 06 act as negatives for the detector's
classes; the shared view therefore has **2 positives on 2 photos**, which is stated with every
shared-view number. `rear_delt_fly_machine` is outside the map (the map does not import the
reverse-fly use of a pec deck), so the combination machine contributes one shared-view positive.

**Reference labels never reach a provider.** The vision request is the system prompt, the
76-id vocabulary text and the prepared JPEG (`run_live.py` → `vision.describe(prepared.jpeg,
SYSTEM_PROMPT, user_prompt(), OUTPUT_SCHEMA)`); the detector request is the JPEG and the
confidence floor (`roboflow.detect(prepared.jpeg, confidence)`). The manifest is read only to
locate and hash the files, and by `score.py` offline.

### B2. Experiment 2 — rules-with-history vs AI-without-history vs AI-with-history

**Cases.** `evaluation/scenarios.history.v1.json` (frozen; version 1): 4 locations × up to 4 history
states = **15 scenarios**, each with `recent_sessions` (ids) and `load_history` (the last
performance per weighted exercise: planned reps, sets with weight/reps/effort, exactly the fields
`progression.hint_from` reads):

| location | level · minutes | history states |
|---|---|---|
| A dumbbells + bench + mat | intermediate · 45 | none · one session (5 lifts with loads) · three sessions, one lift easy (→ up), one hard (→ down), one held · the same three sessions plus loads logged 4+ sessions ago on ten other exercises |
| B pull-up bar + mat | beginner · 30 | none · one session · three sessions repeating the only pull-vertical options |
| C kettlebells + mat | intermediate · 30 | none · one session · three sessions with loads · plus older loads |
| D dumbbells, bench, barbell, cable station, lat pulldown, leg press, mat | intermediate · 60 | none · one session · three sessions with loads · plus older loads |

Expected feasibility is pre-labelled with the independent `eval_validator.feasibility` and
re-derived by a test. Arms:

| arm | provider | `recent_sessions` | `load_hints` | what it isolates |
|---|---|---|---|---|
| `rules_history` | none | as in the scenario | from `load_history` via the app's rule | the baseline the app ships |
| `ai_nohistory` | live model | **stripped** (also from the rules fallback) | **stripped** | what the model does from equipment, level and time alone |
| `ai_history` | live model | as in the scenario | from `load_history` | the hybrid mode as shipped |

Mock variants (`*_mock`) run in CI for determinism and are labelled synthetic; they are never
reported as results.

**Automatic metrics per arm.** Constraint compliance (independent validator violations per
returned plan; defined outcomes 12/12); **history awareness**: share of plan exercises that were in
the last session, share in any of the last three, number of plan exercises whose pattern was
trained last time, each next to the number of feasible alternatives so "no alternative" cases are
visible; **progression**: for plan exercises that have a hint — the suggestion shown, its source
(rules / ai), direction agreement with the rule, AI loads kept vs dropped (outside the one-step
band); **latency** (ms per call, median / p95, live arms only); **fallback rate** with reasons;
candidates sent and ids dropped by the rules.

**Human metrics.** A blind sheet with the three plans per scenario in a seeded random order
(A/B/C; the key in a separate file), scored 1–5 on relevance, variety, practicality, history
awareness (`n/a` without history) and **progression sensibleness** (`n/a` without loads). Single
rater (the owner); no significance test; identical plans are marked so they are not double-scored.

The fourth state exists because the first dry run (rules arm, mock arms) showed that with 170+
feasible alternatives the planner's recency penalty keeps every recent exercise out of the next
plan, so a hint on a *recent* exercise never surfaces; loads logged on exercises outside the
three-session window are the realistic case in which the progression rule shows (§C).

**Calls and cost.** 2 live arms × 15 scenarios = **30 requests**, one bounded call each, no
retries; the exact prompt size is computed by `history_experiment.py --estimate` from the real
prompts, and the output is bounded by the reranker's `max_output_tokens` (600) plus the OpenAI
reasoning headroom. No run before the owner approves the printed estimate.

### B3. Recording, for both experiments

Every run writes: git commit, provider and model ids, prompt versions, settings (timeouts,
threshold, retries = 0, effort), the raw provider output per case (`raw.json` / `per_scenario.json`
with `ai.rationale`, dropped ids, loads), failures with their kind, token usage where the API
returns it, and wall-clock latency. Scoring reads only these files. Human sheets contain no arm
labels.

## C. Results

### C1. Dry run of the harness (29 Nov 2026, no provider called)

`history_experiment.py` was run with the mock provider to check the harness. The **mock rows are
not results**. The `rules_history` arm, however, is the real shipped planner and its numbers
stand (`history_experiment/mock/rules_history/`, reproduced by `--check`):

| rules_history (15 scenarios) | value |
|---|---|
| plans / refusals / violations (independent validator) | 15 / 0 / 0 |
| scenarios with history and a plan | 11 |
| plan exercises that were in the last session | 0 of 55 (mean overlap 0.036 over the window: one repeat in HX-B, where the pull-up bar has four pull-vertical options) |
| plan exercises whose pattern was trained last time (mean) | 0.55 per plan |
| hinted exercises in plans / loads shown | 0 of 25 in the one- and three-session states; 9 / 9 in the three "older loads" scenarios |

Two findings before any live call, both about the baseline, not the model:

1. **The progression rule almost never surfaces on recent exercises.** With 170–330 feasible
   alternatives at these locations, the recency penalty (−1.0 / −0.5) keeps every exercise of the
   last three sessions out of the next plan, so a load hint on a recent exercise is never shown.
   Loads appear only for exercises logged four or more sessions ago (state 4), which is how the
   feature behaves for a user who rotates through the catalog. The README's "progressed from your
   own last session" is therefore true only when an exercise comes back; the harness now measures
   exactly that (`hinted_in_plan`, `loads_shown`).
2. **History avoidance is total where alternatives exist**, including in the 45- and 60-minute
   scenarios where repeating a main lift would be normal training practice (the rules plan for
   HX-A3 is five isolation-heavy dumbbell exercises at about 30 of 45 minutes). Whether that is
   better or worse than a model that repeats a squat is a human-rubric question; the sheet asks
   it (history awareness and relevance), and the live arms will show what the model does with
   the same history.

Neither finding changes the planner here (out of scope); both are inputs to issue #68/#69-style
follow-ups and to the report's limitations.

### C2. Experiment 1 (recognition) — not run

Blocked on: five verified labelled photos (three distinct files exist, labels for two of them
unverified; see `manifest.experiment1.json`), an OpenAI key in the environment that runs the
harness (the key lives on the VPS, not in the development environment), and the owner's approval
of the printed estimate against the OpenAI balance and the Roboflow credit balance.

### C3. Experiment 2 (history) — live run of 29 Nov 2026

Run: `history_experiment.py --live` at commit `4a21a21`, provider **openai**, model
**gpt-6-luna**, prompts `v1` (no hints) and `v2` (with load hints), effort low, timeout 15 s,
`max_retries 0`, `store: false`; 30 calls, **0 failures, 0 fallbacks, 0 ids dropped by the
rules**. Recorded usage 222,873 input + 6,728 output tokens = **$0.026** at the dated prices
(estimate was ≤ $0.045 at the output bound; the input estimate of 214 k was within 4 %).
Files: `evaluation/history_experiment/live/<arm>/` (per scenario: plan, validator verdict,
history and progression metrics, rationale, latency, tokens) and `live/comparison.md`.
The automated evaluation from these saved files, with denominators, exploratory analyses
labelled as such and the human evaluation marked *not conducted*, is
`evaluation/history_experiment/live/results.md` (`history_experiment.py --report --live`; no
provider call).

| metric (15 scenarios; 11 with history) | rules_history | ai_nohistory | ai_history |
|---|---|---|---|
| plans / refusals / independent-validator violations | 15 / 0 / 0 | 15 / 0 / 0 | 15 / 0 / 0 |
| expected outcome matched | 15/15 | 15/15 | 15/15 |
| AI used / fell back | — | 15 / 0 | 15 / 0 |
| share of plan exercises that were in the **last** session (mean) | 0.036 | **0.273** | **0.018** |
| share in any of the last three sessions (mean) | 0.055 | 0.459 | 0.036 |
| plan exercises whose **pattern** was trained last time (mean of ≤ 5) | 0.55 | 3.45 | 3.00 |
| hinted exercises in plans / loads shown | 9 / 9 | 0 / 0 | 7 / 7 |
| AI loads proposed and kept (within one step) / dropped | — | — | 5 / 0 |
| AI load direction agrees with the rule | — | — | 5 / 5 |
| mean budget utilisation (plan seconds ÷ budget) | 0.75 | 0.76 | 0.73 |
| distinct movement patterns per plan (mean) | 4.73 | 4.73 | 4.47 |
| provider latency p50 / p95 / max (ms) | — | 2,948 / 8,377 / 8,377 | 2,967 / 4,088 / 4,088 |
| input / output tokens | — | 108,104 / 3,072 | 114,769 / 3,656 |

Reading, before the human sheet is scored:

- **Compliance held for every arm**: the AI never produced an invalid plan, never named an id
  outside the candidate list, and never needed the fallback. Nothing here changes the report's
  compliance claim; it extends it to a real model on 30 calls.
- **History reaches the model and it uses it.** Without history the model repeats 27 % of the
  last session's exercises (46 % of the three-session window) — it cannot do otherwise. With
  history it repeats fewer *exercises* than the rules planner (0.018 vs 0.036) but far more
  *patterns* (3.0 vs 0.55 per plan): it keeps a squat, a hinge and a press every session and
  swaps the exercise, where the rules planner moves to isolation work (HX-A3: rules picked floor
  press, dumbbell clean, close-grip press, Cuban press and a calf raise; the model with history
  picked clean, squat, stiff-legged deadlift, one-arm press, one-arm row). Which is "better" is a
  training-quality judgement the blind sheet asks, not something the automatic metrics decide.
- **Progression worked within its band.** In the older-loads scenarios the model with history
  proposed five loads, all inside one step of the rule and all in the rule's direction; the user
  would have seen loads on 7 of its plan exercises versus 9 for the rules arm and 0 without
  history. The AI never pushed a load outside the band, so `dropped = 0` is a real result, not an
  absence.
- **Negative finding, all arms: long budgets are under-used.** Mean utilisation is 0.73–0.76 and
  the 60-minute location gets plans of 27–33 minutes from every arm, because the planner caps a
  session at five exercises of three sets and the cardio finisher only applies with cardio
  equipment. The model with history also returned two four-exercise plans (HX-B1, HX-D4). This
  is a planner limit (`rules.MAX_EXERCISES`), not an AI effect, and belongs in the report's
  limitations.
- **Latency**: about 3 s per call at p50; the no-history arm had one 8.4 s call. Acceptable for
  an interactive "Generate", and worth stating next to the rules planner's milliseconds.

Disclosure: while adding the report mode, one pytest run made **15 unintended live calls**
(the `ai_history` arm; 114,769 in / 3,485 out tokens, $0.013) because the developer
`backend/.env` now holds a key and the test fixture did not isolate it. Those outputs were written
to a temporary directory and are not used anywhere. Two fixes followed: the fixture runs from an
empty directory, and `run_arm` now refuses a live arm unless called through the CLI's `--live`
flag, so no test or notebook can start a paid call.

Exploratory additions in `results.md` (not predefined, descriptive only): movement-family
coverage per plan (the rules arm covers 3.0 of the five families on average, both AI arms about
4.0; 2/15, 0/15 and 2/15 plans cover all five), time utilisation by budget (0.89 at 30 min,
0.72 at 45, 0.53 at 60 for every arm), and the metrics by history state. None of these is
combined into an overall score, and lower repetition is not read as better training.

Limitations of this run: one model, one prompt version pair, 15 synthetic scenarios with
hand-written histories, a single run (no repeat to measure variance), and the human criteria
(relevance, variety, practicality, history awareness, progression) are **not conducted** —
`live/review/review_sheet.md` and `human_scores.csv` are ready for the single rater; `--score
--live` joins them. No significance claim is made at n = 15.

# AI Workout Planner — Workout Plan Anywhere

Lean MVP for the MBZUAI *Software Engineering and Programming* course (Fall 2026).
In a mobile or desktop browser: pick a location and its equipment, choose a time budget and
experience level, get a rule-compliant workout (optionally reranked by an AI model that can never
bypass the rules), log what you did, and see recent history.

> Status: P0 issues #1–#6 are merged — skeleton, pinned exercise catalog, locations/equipment,
> the single-user write gate, the explainable rules-only planner, optional AI reranking with
> rules fallback, session logging with history feeding the planner, and the reproducible
> 40-scenario evaluation. Two P1 items restore parts of the original plan: a progress summary
> (#15) and navigation, a home quick start, a "how it felt" note, YouTube guide links and
> 15/60-minute presets (#17). Online deployment (#7, #64): the whole app is live at
> **https://anywhere.nayef.cloud** on the owner's VPS, frontend and API on one origin, deployed by
> GitHub Actions on every push to `main` ([docs/deployment.md](docs/deployment.md)). No live AI
> call has been run yet: the owner has not authorised a provider key or cost, so the AI-quality
> metrics are `not evaluated`.

## Team members and contributions

| Team member | Contribution |
|---|---|
| Nayef Alblooshi (`mithosy`) | Sole team member and project owner: problem and proposal, requirements and scope decisions, review and approval of every pull request, hosting and cost decisions, human evaluation, final report |

**AI assistance disclosure.** Implementation, tests, CI and documentation drafts were produced
with Claude Code (an AI coding assistant) under the owner's direction. Every change went through
a pull request with a written handover that the owner reviewed before merging; the history is in
the repository's issues and pull requests ([docs/project-links.md](docs/project-links.md)).

## Project structure

```text
backend/     FastAPI app (app/), tests (tests/), uv-locked dependencies
frontend/    Next.js App Router app, end-to-end test (e2e/), npm-locked dependencies
data/sample/ pinned exercise catalog subset and its selection file (small sample inputs)
evaluation/  frozen 40-scenario suite, rubric, independent validator, runner, results, comparison
docs/        architecture, planner rules, dataset notes, deployment, report outline, tracking
deploy/vps/  the server: Dockerfiles, Caddy edge, compose files, bootstrap/deploy/backup scripts, runbook
.github/     CI and deploy workflows, PR and issue templates
```

## Prerequisites (tested versions)

| Tool | Tested with |
|---|---|
| OS | macOS 27.2 (Apple Silicon); CI runs on `ubuntu-latest` |
| Python | 3.12.14 via [uv](https://docs.astral.sh/uv/) 0.12.7 (`backend/.python-version`) |
| Node.js / npm | Node 26.5.0, npm 11.17.0 (CI uses Node 22; `engines.node >= 22`) |
| Git | 2.50.1 |

**Required hardware:** any laptop or desktop; no GPU, no special hardware. Everything runs on
CPU in a few seconds.

## Installation

Clone the repository, then install the locked dependencies of both parts:

```bash
cd backend && uv sync --locked
```

```bash
cd frontend && npm ci
```

Nothing else is needed except the first admin account (two variables, below): the exercise
catalog and its photos are in the repository, the SQLite database is created (and the catalog
and photos loaded into it) on first start, and no API key is required to run the app. The app
makes no request to any third party while running, except the optional, explicitly configured
ones below (AI reranking, photo recognition).

## Configuration

The defaults work for local development, so configuration is optional. All variables are
documented in [`.env.example`](.env.example) (backend, prefix `AWP_`) and
[`frontend/.env.example`](frontend/.env.example). To change them, copy the templates and edit
the copies; never commit real `.env` files:

```bash
cp .env.example backend/.env
```

```bash
cp frontend/.env.example frontend/.env.local
```

- **Accounts (#72).** Set `AWP_ADMIN_USERNAME` and `AWP_ADMIN_PASSWORD` (at least 10 characters)
  in `backend/.env` before the first start: the backend creates that admin while the users table
  is empty and ignores the variables afterwards. Every location, photo, workout and the progress
  summary belong to the signed-in user and are invisible to everyone else; there is no account
  without these variables and no self-signup. The sign-in cookie is HttpOnly and signed with a
  key the backend generates on first start; a password change signs that user out everywhere.
  Existing data from before #72 is handed to the admin with
  `cd backend && uv run python -m app.accounts backfill`.
- **AI reranking (optional, paid).** Set `AWP_AI_API_KEY` in `backend/.env` to the key of the
  provider chosen by `AWP_AI_PROVIDER`: `claude` (default; a key from https://platform.claude.com;
  `AWP_AI_MODEL` defaults to `claude-opus-5-5`, `claude-sonnet-5-5` is the cheaper option) or
  `openai` (a key from https://platform.openai.com; set `AWP_AI_MODEL` to a GPT model such as
  `gpt-6-luna`, the small option as of Nov 2026). Both providers get the same prompt, the same
  JSON schema, one bounded call with no retries and the same fallback path. Without a key, hybrid
  requests fall back to the rules planner and say so. `AWP_AI_PROVIDER=mock` exercises the
  hybrid code path deterministically without any provider (integration check only, not AI
  quality). Tests and CI never call a live provider.
- **Photo equipment recognition (optional, paid).** With the AI key above in place, the
  Locations sheet offers "Identify equipment from photo": the photo is downsized, stripped of
  metadata and shown to the same provider's **vision model** (`gpt-6-luna` for OpenAI, the
  Claude model for Claude) together with the app's own list of 76 equipment kinds; the model may
  only answer with ids from that list, and what it names comes back as suggestions you confirm
  or correct before saving (#77). The older Roboflow detector (#50, thirteen machine classes,
  `AWP_ROBOFLOW_API_KEY`) is still available: `AWP_RECOGNITION_PROVIDER=roboflow` uses it alone,
  `both` merges the two (vision first; a detector label under something the vision model named
  is dropped, a disagreement about one spot becomes a question). Unset, the vision model is used
  whenever an AI key exists, else the detector when its key exists, else the button is disabled
  and manual selection is unchanged. The photo is kept in that location's gallery unless you
  untick "Keep this photo" (#62). One vision call costs a fraction of a cent at `gpt-6-luna`
  prices; tests and CI call neither provider. Details, the prompt, privacy and limits:
  [docs/equipment-recognition.md](docs/equipment-recognition.md).

## Usage

Start the backend:

```bash
cd backend && uv run uvicorn app.main:app --reload --port 8000
```

Check it: `curl -s http://localhost:8000/api/health` →
`{"status":"ok","app":"AI Workout Planner","version":"0.1.0","environment":"development","database_ready":true}`

Start the frontend in a second terminal:

```bash
cd frontend && npm run dev
```

Open http://localhost:3000 and sign in as the admin from `backend/.env`. The layout is a
phone-width column with a bottom navigation bar (Today · Progress · Locations), following the
design in `docs/design/handoff`:

- **Today** (`/`) — the dashboard: your streak, active workout time today or this week with a
  day-by-day chart (hover, tap or focus a day), your last workout and a suggested next location
  (a simple rule: a saved location other than the last one used, preferring more equipment).
  Everything is computed in the browser from your completed workouts. **Start workout** opens
  the plan form.
- **Start workout / Generate** (`/plan`) — pick the location, slide the time (15–60 minutes),
  and under one collapsible "Anything to go easy on today?" section optionally tick movements to
  avoid (no jumping, no floor work, …), body areas to rest (shoulders, lower back, …: every
  exercise whose main muscle is there is skipped) and specific exercises from a sheet that only
  lists what is feasible at that location; the header counts "N today · M always", and limits
  from your profile show as dashed, locked chips that the day cannot remove. It builds a
  rule-compliant workout or says clearly why none is feasible. Your level and whether the AI may
  order the exercises come from your profile. Each exercise with a weight shows a suggested kg,
  progressed from your own last session by a transparent rule (one step up, hold, or one step
  down; see `docs/planner-rules.md` §11); with an AI provider configured the model may tune it
  within one step either way. Last choices are remembered in the browser. Each
  exercise shows its two photos (start and end position, served from the app's database) as a
  loop, its instructions and a "Guide on YouTube" link (a search, opened in a new tab).
- **Start this workout** opens the session (`/sessions/{id}`): an overview of the exercises with
  their status, in any order. Opening one shows its photo loop and a set timer: Start/Pause/Resume
  (paused time never counts), Next starts the planned rest, Back redoes the previous set, Finish
  reviews the timed sets (reps or seconds, optional weight and effort, "how it felt") and saves
  them with their active and rest time. Finish workout closes the session.
- **Progress** (`/history`) — a progress summary (totals including minutes and volume, workouts
  per week for the last eight weeks, sets per movement pattern, most-trained exercises) and the
  completed workouts of one month, chosen with a month selector that covers every month since
  your first workout.
- **Profile** (avatar, top right → Edit profile) — your name, photo, main goal, default level and
  the AI toggle, saved to your account (`/api/profile`) so they follow you between devices, plus
  **Limits for every workout** (for an injury or a long-term issue: movements, body areas and
  exercises chosen from the whole catalog that every plan leaves out, merged server-side with the
  day's choices, with a note on how many exercises stay available at your last location) and
  **Change password**. A profile this browser kept from before #72 is imported once on your
  first sign-in and then removed from the browser.
- **Manage users** (`/admin`, admins only; everyone else gets the not-found page and the API
  answers 404) — create an account (a temporary password is shown once; the person must replace
  it at their first sign-in), deactivate or reactivate, reset a password, make someone an admin
  or a member. An admin cannot deactivate or demote themselves, and managing users gives no
  access to anyone's workouts: every location, photo, session and the progress summary belong to
  the account that made them. No self-signup, no email, no sharing.
- **Locations** (`/locations`) — one card per place you train: the equipment there, how many catalog
  exercises the planner can pick at your level, workouts logged there and the last one, with
  "Plan a workout here". Add or edit in a sheet with a searchable equipment list (free weights and
  small kit, conditioning and strongman kit, then the machines) and a live count; a location with logged workouts cannot
  be deleted (the API refuses it). With an AI or Roboflow key configured, **Identify equipment from
  photo** shows your photo with numbered boxes around the equipment it recognised (where the
  recogniser placed it), pre-ticked
  suggestions with their confidence and the exercises each would unlock, a question where a label
  is ambiguous (lying or seated leg curl?), and a list of things seen that unlock nothing; untick,
  answer, add — nothing changes until you confirm and save, and anything the photo missed can
  still be ticked by hand. **Photos** (#62): every location can carry up to 20 photos; one is the
  cover shown on its card, on the plan form's location choice and on Today's suggested location.
  Add them from the sheet's Photos strip, or keep the ones you identify equipment from (ticked by
  default, captioned with what was recognised). Tap a thumbnail for the full-screen viewer with the
  saved detection boxes, "Set as cover" and "Delete"; deleting a photo never changes the
  equipment, and deleting a location removes its photos. Photos are stored downsized (long side
  1024 px) and without metadata, never the original, and are served only to the signed-in user.

The planner automatically varies the next plan against your last three completed sessions. On
the Generate page, **AI reranking (hybrid)** asks a hosted model (Claude or OpenAI, chosen by
the operator) to order the feasible exercises; the plan is still prescribed and checked by the
same rules, and the page shows whether the AI was used or the planner fell back to rules and
why.

To try History and Progress without logging real workouts, load synthetic demo data (12
back-dated workouts in a location named "Demo gym (synthetic data)"; deterministic; refuses to
run in production):

```bash
cd backend && uv run python -m app.seed
```

`--reset` regenerates it; `--sessions`, `--days` and `--seed` change the shape.

For a realistic *member* account to test the per-user features against, seed the synthetic test
user instead: `tester` (password `tester-password-1`, development only), four locations with
different equipment — "Home (test)", "Campus gym (test)", "Hotel room (test)", "Park (test)" —
and twelve completed workouts over the last two weeks, recorded the way the app records them
(warm-up block, a cardio session, suggested weights from the progression rule, logged sets with
effort, timing and notes):

```bash
cd backend && uv run python -m app.seed_test_user
```

`--reset` wipes that account's locations and workouts and seeds them again; `--seed` changes
the shape. Both seeds refuse to run in production.

The SQLite file is created at `backend/data/awp.db` on first start (git-ignored). On start,
`init_db()` creates missing tables and adds any new **nullable** column to existing tables, so
upgrades such as the #17 note column keep your data. There are no full migrations: a database
file created before issue #5 must still be deleted once.

## Testing

Backend lint and tests:

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest
```

```bash
cd backend && uv run python -m app.catalog.importer check   # committed catalog vs schema + selection
```

```bash
cd backend && uv run python ../evaluation/run_evaluation.py --check   # evaluation results reproduce byte-identically
```

```bash
cd frontend && npm run lint && npm run typecheck && npm run build
```

End-to-end journey smoke (Playwright, desktop and 375 px mobile viewport; starts its own backend
with a test-only admin account and a fresh `backend/data/e2e.db`, and serves the production build, so
run `npm run build` first and stop any server on ports 3000/8000):

```bash
cd frontend && npx playwright install chromium && npm run build && npm run test:e2e
```

The suite also covers the photo flow (`e2e/photo-recognition.spec.ts`) with the recognition
endpoints mocked in the browser, so it needs no AI or Roboflow key. The backend tests fake both
SDK clients and the detector transport (`backend/tests/test_recognition.py`,
`test_recognition_vision.py`); the harness that evaluates the real
model against labelled photos is separate; one capped live comparison (six stock photos, both
recognisers) was run on 29 Nov 2026 (`docs/evaluation-audit.md` §C2,
`evaluation/equipment_recognition/README.md`):

```bash
cd backend && uv run python ../evaluation/equipment_recognition/score.py --replay ../evaluation/equipment_recognition/fixtures/replay.json --manifest ../evaluation/equipment_recognition/fixtures/manifest.replay.json
cd backend && uv run python ../evaluation/equipment_recognition/score.py --replay ../evaluation/equipment_recognition/fixtures/replay.vision.json --manifest ../evaluation/equipment_recognition/fixtures/manifest.replay.vision.json --mode all
# live, needs AWP_AI_API_KEY (vision) and/or AWP_ROBOFLOW_API_KEY (detector); photos go in the git-ignored photos/ folder
cd backend && uv run python ../evaluation/equipment_recognition/run_live.py --provider both && uv run python ../evaluation/equipment_recognition/score.py --raw ../evaluation/equipment_recognition/runs/<stamp>/raw.json --mode all
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the same commands plus a health
smoke test, the end-to-end journey and a repo-hygiene check on every pull request.

## Evaluation

Reproducible 40-scenario suite (`evaluation/`): frozen `scenarios.json` and `rubric.md`
(committed before measurement), an independent validator (`eval_validator.py`, imports nothing
from the planner), the runner and the committed results. Reproduce the baseline and the
mock-provider hybrid arm, byte-identical, with:

```bash
cd backend && uv run python ../evaluation/run_evaluation.py --check
```

Individual arms: `--mode rules`, `--mode hybrid` (mock), `--mode hybrid --live` (real model;
needs `AWP_AI_API_KEY` and the owner's cost authorisation). Human review: `--review-sheet` then
`--score`. Metrics, the finding that led to a planner fix, and limitations are in
[evaluation/comparison.md](evaluation/comparison.md). The live-model arm and the human scores
are **not evaluated** yet and are reported as such. The audit of what personalisation the planner
and the AI prompt actually use, and the two bounded experiments prepared for them (detector vs
vision model on labelled photos; rules vs AI with and without history, `evaluation/history_experiment.py`),
are in [docs/evaluation-audit.md](docs/evaluation-audit.md).

## Data, models and external services

- **Data.** The exercise catalog (`data/sample/exercises.json`, 761 entries) is every suitable
  exercise of [`yuhonas/free-exercise-db`](https://github.com/yuhonas/free-exercise-db) pinned to
  commit `f00c92c` (Unlicense): bodyweight, dumbbell, bench, mat, kettlebell, barbell, band,
  pull-up-bar, medicine-ball, exercise-ball, E-Z-bar and foam-roller exercises, plus hand-reviewed
  exercises on thirteen specific gym machines (#50) and, since #53, on cable stations, fifteen more
  machines, weight plates, chains, a trap bar, suspension trainer, rings, ropes, sled, plyo box,
  cones and the strongman implements, neck work with its own pattern, and (#54) the 14 cardio
  entries — stationary bike, treadmill, elliptical, rower, stair climber, jump rope, sled sprint,
  cycling, skating and trail running — prescribed as a duration. Each carries its
  complete equipment list, a movement pattern and restriction tags from a versioned annotation
  layer (`data/sample/annotations.v1.json`: 345 hand-reviewed, 416 rule-proposed, 115 flagged and
  not imported — partner exercises, olympic lifts, incomplete entries, and 41 reviewed entries
  whose text is ambiguous). Its two photos per exercise (`data/sample/images/`, about 87 MB, hashes in
  `images.manifest.json`) come from the same commit. Everything is in the repository, so nothing
  has to be downloaded. The audit of the full dataset is [docs/catalog-audit.md](docs/catalog-audit.md);
  selection rules, licence notes and the regeneration commands are in
  [docs/dataset-and-scope.md](docs/dataset-and-scope.md).
- **Models.** No model is trained, downloaded or stored. The optional hybrid mode calls a hosted
  Claude or OpenAI model through the provider's API; the provider is set by `AWP_AI_PROVIDER`, the
  model id by `AWP_AI_MODEL`, and both are recorded in every hybrid response. The optional photo recognition sends the photo to the same AI provider's vision model with the app's closed equipment vocabulary (#77), or to the pretrained Roboflow Universe model
  **Gym Equipment** by Trainers Workspace (`gym-equipment-ersfc-ae34r/1`, RF-DETR, 13 machine
  classes, CC BY 4.0, https://universe.roboflow.com/trainers-workspace/gym-equipment-ersfc-ae34r)
  through Roboflow's hosted serverless API; its labels are mapped to the catalog's equipment by
  the versioned `backend/app/recognition/label_map.v1.json`, and the model id and map version are
  recorded in every response. Its advertised accuracy has **not** been verified by this project
  (on six stock photos it named 1 of 14 labelled items at the production threshold; `docs/evaluation-audit.md` §C2, [docs/equipment-recognition.md](docs/equipment-recognition.md)).
- **Paid services.** None is required to install, run, test or reproduce the evaluation. Two paid
  services are optional: the Claude API or the OpenAI API for hybrid mode (one of them, see
  Configuration), billed per call to the key's owner, and Roboflow hosted inference for photo recognition, billed per image in
  Roboflow credits to the key's owner. Hosting the backend online costs about $7.25 per month
  ([docs/deployment.md](docs/deployment.md)); running locally is free.
- **Other external services.** "Guide on YouTube" links open a YouTube search in a new tab; the
  app itself never contacts YouTube.

## API reference

| Method | Path | Gate |
|---|---|---|
| GET | `/api/health` | — |
| GET | `/api/auth/status` · POST `/api/auth/login` (`username`, `password`) · POST `/api/auth/logout` | — |
| POST | `/api/auth/change-password` (`current_password`, `new_password`) | signed-in cookie (re-issued) |
| GET / PUT | `/api/profile` (name, goal, level, AI toggle, avatar as a JPEG data URL) | signed-in cookie |
| GET / POST | `/api/admin/users` · PATCH `/api/admin/users/{id}` (`is_active`, `role`) · POST `/api/admin/users/{id}/reset-password` | admin role (404 for everyone else) |
| GET | `/api/exercises` | — |
| GET | `/api/locations` | signed-in cookie (the caller's own locations, #72) |
| POST | `/api/workouts/generate` (`mode: rules` or `hybrid`) | signed-in cookie (the caller's own location and history) |
| POST | `/api/locations` · PUT `/api/locations/{id}` · DELETE `/api/locations/{id}` | signed-in cookie |
| GET | `/api/equipment/recognition` (is photo recognition configured; mode, providers and models, map version, threshold, labels) | — |
| POST | `/api/equipment/recognize` (multipart `photo` → detections and equipment suggestions; never writes) | signed-in cookie; 20/min per client |
| GET / POST | `/api/locations/{id}/photos` (the gallery; multipart `photo` + `source`, `caption_items`, `detections` → stored downsized, 20 per location) | signed-in cookie |
| DELETE | `/api/locations/{id}/photos/{pid}` · PUT `/api/locations/{id}/cover` | signed-in cookie |
| GET | `/api/locations/{id}/photos/{pid}/image?size=full\|thumb` (the bytes; private cache) | signed-in cookie |
| GET | `/api/sessions?limit=` (history) · GET `/api/sessions/stats` (progress summary) · GET `/api/sessions/{id}` | signed-in cookie (personal data) |
| POST | `/api/sessions` · POST `/api/sessions/{id}/exercises/{session_exercise_id}/sets` · PUT `/api/sessions/{id}/exercises/{session_exercise_id}/note` · POST `/api/sessions/{id}/complete` · DELETE `/api/sessions/{id}` (started only) | signed-in cookie |

Interactive docs: http://localhost:8000/docs

## Deployment and grader access

The app runs on the owner's Hostinger VPS at **https://anywhere.nayef.cloud**: one Caddy edge
with automatic HTTPS, the FastAPI backend and the Next.js frontend as two non-root containers on
one origin (`/api/*` → backend), the SQLite file on the server disk with a nightly backup, Uptime
Kuma at https://status.nayef.cloud. Every push to `main` builds both images in GitHub Actions
and the server pulls them (`.github/workflows/deploy-vps.yml`). Decision, layout, procedures,
security checklist and the persistence evidence are in [docs/deployment.md](docs/deployment.md);
the hands-on runbook, also for adding the owner's next app as a subdomain, is
[deploy/vps/README.md](deploy/vps/README.md). The server has no AI or Roboflow key unless the
owner adds one. Running locally needs none of this.

Grader access: the repository is private; the owner invites graders as read-only collaborators
or makes it public at submission time, and creates a grader account on the admin page, handing
over its temporary password through the course channel. The submission checklist is in
[docs/final-report-outline.md](docs/final-report-outline.md).

## Documents

- [Implementation brief](docs/IMPLEMENTATION_BRIEF.md) — the executable engineering contract
- [Architecture](docs/architecture.md) — diagram and decisions
- [Dataset and scope](docs/dataset-and-scope.md) — catalog source, licence, curation rules
- [Catalog audit](docs/catalog-audit.md) — the full source dataset, the criteria for "suitable", the annotation rules and their measured quality
- [Evaluation (baseline v2)](docs/evaluation.md) — 57-exercise vs expanded catalog on the frozen scenarios: violations, coverage, completeness, variety, generation time
- [Photo equipment recognition](docs/equipment-recognition.md) — the vision model constrained to the equipment vocabulary (#77), the Roboflow detector and its versioned label map, merging, privacy and cost per photo, the evaluation harness (both recognisers measured on six labelled stock photos, `docs/evaluation-audit.md` §C2)
- [Planner rules](docs/planner-rules.md) — filter, scoring, prescription, time model, validator, no-plan cases, history source, hybrid AI variant and fallback, and where each rule comes from
- [Evaluation comparison](evaluation/comparison.md) — metrics with denominators, finding → fix, limitations; [rubric](evaluation/rubric.md)
- [Deployment](docs/deployment.md) — the VPS decision and layout, one-origin configuration, procedures, security checklist, persistence evidence; [server runbook](deploy/vps/README.md)
- [Final report outline](docs/final-report-outline.md) — the course's required five-section structure, page budget, formatting and submission checklists
- [GitHub tracking](docs/project-links.md) — repo, Project, issues, workflow
- [Environment check](docs/connection-check.md)

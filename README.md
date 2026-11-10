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
> 15/60-minute presets (#17). Issue #7 (online deployment): the frontend is live at
> https://awp-frontend-orcin.vercel.app; the backend is **not yet provisioned** (owner's Render
> step, see [docs/deployment.md](docs/deployment.md)). No live AI call has been run yet: the owner
> has not authorised a provider key or cost, so the AI-quality metrics are `not evaluated`.

## Authors and contributions

| Member | Contribution |
|---|---|
| Nayef Alblooshi (`mithosy`) | Project owner: requirements, scope decisions, reviews and merges every PR, human evaluation |
| Claude Code (AI assistant) | Implementation, tests, CI, documentation drafts under the owner's review |

## Project structure

```text
backend/     FastAPI app (app/), tests (tests/), uv-locked dependencies
frontend/    Next.js App Router app, npm-locked dependencies
data/sample/ synthetic data and the pinned exercise catalog subset (#2)
evaluation/  frozen 40-scenario suite, rubric, independent validator, runner, results, comparison
docs/        implementation brief, architecture, GitHub tracking, deployment (#7)
.github/     CI workflow, PR and issue templates
```

## Prerequisites (tested versions)

| Tool | Tested with |
|---|---|
| OS | macOS 27.2 (Apple Silicon); CI runs on `ubuntu-latest` |
| Python | 3.12.14 via [uv](https://docs.astral.sh/uv/) 0.12.7 (`backend/.python-version`) |
| Node.js / npm | Node 26.5.0, npm 11.17.0 (CI uses Node 22; `engines.node >= 22`) |
| Git | 2.50.1 |

No GPU or other hardware is required.

## Setup and run (local)

Backend:

```bash
cd backend
uv sync --locked
cp ../.env.example .env        # optional; defaults work for local development
uv run uvicorn app.main:app --reload --port 8000
```

Check it: `curl -s http://localhost:8000/api/health` →
`{"status":"ok","app":"AI Workout Planner","version":"0.1.0","environment":"development","database_ready":true}`

Frontend (second terminal):

```bash
cd frontend
npm ci
cp .env.example .env.local     # optional; defaults to http://localhost:8000
npm run dev
```

Open http://localhost:3000. A navigation bar links the four screens:

- **Home** — the quick start from the original plan: choose today's location, how much time you
  have (15, 20, 30, 45 or 60 minutes) and your level, then generate and start. Your last choices
  are remembered in the browser. A short progress glance appears once you have logged workouts.
- **Locations** (`/locations`) — create locations and tick their equipment.
- **Generate** (`/plan`) — the full form with planner mode, movements to avoid and exercises to
  exclude; it builds a rule-compliant workout or says clearly why none is feasible. Each exercise
  has instructions and a "Guide on YouTube" link (a search, opened in a new tab).
- **Start this workout** opens the logging page (`/sessions/{id}`): save reps/seconds, optional
  weight and effort per set, an optional "how it felt" note per exercise, then finish.
- **History** (`/history`) — a progress summary (totals including minutes and volume, workouts
  per week for the last eight weeks, sets per movement pattern, most-trained exercises) and the
  completed workouts.

The planner automatically varies the next plan against your last three completed sessions. On the Generate page, **AI
reranking (hybrid)** asks a Claude model to order the feasible exercises; the plan is still
prescribed and checked by the same rules, and the page shows whether the AI was used or the
planner fell back to rules and why.

To exercise the write gate locally, set `AWP_ACCESS_SECRET` in `backend/.env` (any string) and
restart the backend; the Locations page then asks for it before saving. Without it, writes are
open in development only — in production the backend refuses writes until the secret is set.

To try History and Progress without logging real workouts, load synthetic demo data (12
back-dated workouts in a location named "Demo gym (synthetic data)"; deterministic; refuses to
run in production):

```bash
cd backend && uv run python -m app.seed
```

`--reset` regenerates it; `--sessions`, `--days` and `--seed` change the shape.

The SQLite file is created at `backend/data/awp.db` on first start (git-ignored). On start,
`init_db()` creates missing tables and adds any new **nullable** column to existing tables, so
upgrades such as the #17 note column keep your data. There are no full migrations: a database
file created before issue #5 must still be deleted once.

## Configuration

All variables are documented in [`.env.example`](.env.example) (backend, prefix `AWP_`) and
[`frontend/.env.example`](frontend/.env.example). Never commit real `.env` files.

**AI reranking (optional, paid):** set `AWP_AI_API_KEY` in `backend/.env` (Claude API key from
https://platform.claude.com; `AWP_AI_MODEL` defaults to `claude-opus-5-5`, `claude-sonnet-5-5`
is the cheaper option). Without a key, hybrid requests fall back to the rules planner and say so.
`AWP_AI_PROVIDER=mock` exercises the hybrid code path deterministically without any provider
(integration check only, not AI quality). Tests and CI never call a live provider.

## Tests and checks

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
with a test-only secret and a fresh `backend/data/e2e.db`, and serves the production build, so
run `npm run build` first and stop any server on ports 3000/8000):

```bash
cd frontend && npx playwright install chromium && npm run build && npm run test:e2e
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the same commands plus a health
smoke test, the end-to-end journey and a repo-hygiene check on every pull request.

## Data

The exercise catalog (`data/sample/exercises.json`, 57 entries) is a curated subset of
[`yuhonas/free-exercise-db`](https://github.com/yuhonas/free-exercise-db) pinned to commit
`f00c92c` (Unlicense; metadata only, no images). Selection rules, licence notes and the
regeneration command are in [docs/dataset-and-scope.md](docs/dataset-and-scope.md).

## API (so far)

| Method | Path | Gate |
|---|---|---|
| GET | `/api/health` | — |
| GET | `/api/auth/status` · POST `/api/auth/login` · POST `/api/auth/logout` | — |
| GET | `/api/exercises` | — |
| GET | `/api/locations` | — |
| POST | `/api/workouts/generate` (`mode: rules` or `hybrid`) | — (reads the location; uses stored history only for a signed-in caller) |
| POST | `/api/locations` · PUT `/api/locations/{id}` · DELETE `/api/locations/{id}` | signed-in cookie |
| GET | `/api/sessions?limit=` (history) · GET `/api/sessions/stats` (progress summary) · GET `/api/sessions/{id}` | signed-in cookie (personal data) |
| POST | `/api/sessions` · POST `/api/sessions/{id}/exercises/{session_exercise_id}/sets` · PUT `/api/sessions/{id}/exercises/{session_exercise_id}/note` · POST `/api/sessions/{id}/complete` · DELETE `/api/sessions/{id}` (started only) | signed-in cookie |

Interactive docs: http://localhost:8000/docs

## Evaluation

Reproducible 40-scenario suite (`evaluation/`, brief §5): frozen `scenarios.json` and `rubric.md`
(committed before measurement), an independent validator (`eval_validator.py`, imports nothing
from the planner), the runner and the committed results. Reproduce the baseline and the
mock-provider hybrid arm, byte-identical, with:

```bash
cd backend && uv run python ../evaluation/run_evaluation.py --check
```

Individual arms: `--mode rules`, `--mode hybrid` (mock), `--mode hybrid --live` (real model;
needs `AWP_AI_API_KEY` and the owner's cost authorisation). Human review: `--review-sheet` then
`--score`. Metrics, the finding that led to a planner fix, and limitations are in
[evaluation/comparison.md](evaluation/comparison.md).

## Deployment, external services and grader access

Plan, configuration (`render.yaml`), costs, procedures and the security checklist are in
[docs/deployment.md](docs/deployment.md). **Status: not yet provisioned** — hosting needs the
owner's authorisation of the provider and cost (≈ $7.25/month for the backend on Render Starter
with a 1 GB durable disk; the frontend on Vercel Hobby is free for non-commercial use). No paid or
external service is required to run the app locally: the only optional paid service is the
Claude API for hybrid mode (see Configuration), and the app is fully functional without it.
Hardware: any laptop; no GPU.

Grader access: the repository is private; the owner invites graders as read-only collaborators
or makes it public at submission time, and shares the demo access secret through the course
channel. See [docs/final-report-outline.md](docs/final-report-outline.md) for the submission
checklist. The repository is private; grader access is arranged by the owner before
submission.

## Documents

- [Implementation brief](docs/IMPLEMENTATION_BRIEF.md) — the executable engineering contract
- [Architecture](docs/architecture.md) — diagram and decisions
- [Dataset and scope](docs/dataset-and-scope.md) — catalog source, licence, curation rules
- [Planner rules](docs/planner-rules.md) — filter, scoring, prescription, time model, validator, no-plan cases, history source, hybrid AI variant and fallback
- [Evaluation comparison](evaluation/comparison.md) — metrics with denominators, finding → fix, limitations; [rubric](evaluation/rubric.md)
- [Deployment](docs/deployment.md) — provider options and costs, blueprint, procedures, security checklist, evidence
- [Final report outline](docs/final-report-outline.md) — report structure from the evidence, submission checklist
- [GitHub tracking](docs/project-links.md) — repo, Project, issues, workflow
- [Environment check](docs/connection-check.md)

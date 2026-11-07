# AI Workout Planner — Workout Plan Anywhere

Lean MVP for the MBZUAI *Software Engineering and Programming* course (Fall 2026).
In a mobile or desktop browser: pick a location and its equipment, choose a time budget and
experience level, get a rule-compliant workout (optionally reranked by an AI model that can never
bypass the rules), log what you did, and see recent history.

> Status: issues #1–#3 — skeleton, pinned exercise catalog, locations/equipment, the
> single-user write gate and the explainable rules-only planner. AI reranking, logging/history,
> evaluation and deployment follow in issues #4–#7
> (see [docs/project-links.md](docs/project-links.md)).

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
evaluation/  40-scenario suite, rubric, runner, results (#6)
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

Open http://localhost:3000 — the home page shows the catalog summary and backend health;
**Locations** (`/locations`) lets you create locations and tick their equipment; **Generate**
(`/plan`) builds a rule-compliant workout for a location, time budget and level, or says
clearly why no workout is feasible.

To exercise the write gate locally, set `AWP_ACCESS_SECRET` in `backend/.env` (any string) and
restart the backend; the Locations page then asks for it before saving. Without it, writes are
open in development only — in production the backend refuses writes until the secret is set.

The SQLite file is created at `backend/data/awp.db` on first start (git-ignored).

## Configuration

All variables are documented in [`.env.example`](.env.example) (backend, prefix `AWP_`) and
[`frontend/.env.example`](frontend/.env.example). Never commit real `.env` files.

## Tests and checks

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest
```

```bash
cd backend && uv run python -m app.catalog.importer check   # committed catalog vs schema + selection
```

```bash
cd frontend && npm run lint && npm run typecheck && npm run build
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the same commands plus a health
smoke test and a repo-hygiene check on every pull request.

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
| POST | `/api/workouts/generate` | — (stateless; reads the location) |
| POST | `/api/locations` · PUT `/api/locations/{id}` · DELETE `/api/locations/{id}` | signed-in cookie |

Interactive docs: http://localhost:8000/docs

## Evaluation

Added by issue #6 (`evaluation/`).

## Deployment, external services and grader access

Added by issue #7 (`docs/deployment.md`). No paid or external service is required to run the
skeleton locally. The repository is private; grader access is arranged by the owner before
submission.

## Documents

- [Implementation brief](docs/IMPLEMENTATION_BRIEF.md) — the executable engineering contract
- [Architecture](docs/architecture.md) — diagram and decisions
- [Dataset and scope](docs/dataset-and-scope.md) — catalog source, licence, curation rules
- [Planner rules](docs/planner-rules.md) — filter, scoring, prescription, time model, validator, no-plan cases
- [GitHub tracking](docs/project-links.md) — repo, Project, issues, workflow
- [Environment check](docs/connection-check.md)

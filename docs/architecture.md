# Architecture (lean MVP)

Compact decision note for issue #1. Later issues append to the sections they touch rather than
adding ADRs (brief §9).

## System diagram

Figure source for the report (GitHub renders it; export it as an image for the PDF):

```mermaid
flowchart TB
    U["Browser<br/>laptop or phone"]

    subgraph FE["Frontend: Next.js 16, TypeScript (Docker on the VPS)"]
        P["Pages: Today dashboard, Generate, Log workout, Progress, Locations"]
        C["API client<br/>lib/api.ts"]
    end

    subgraph BE["Backend: FastAPI, Python 3.12 (Docker on the VPS)"]
        R["Routes: health, auth, profile, admin, locations,<br/>exercises, workouts, sessions, stats"]
        G["Accounts (#72)<br/>argon2id passwords, signed cookie,<br/>every row owned by a user"]
        PL["Rules planner<br/>filter, order, select, prescribe, estimate"]
        AI["AI adapter (optional)<br/>orders feasible ids only"]
        V["Shared validator<br/>equipment, level, restrictions, volume, time"]
        ST["Sessions and progress stats"]
    end

    DB[("SQLite file on a durable disk<br/>users, profiles, locations, location_photos,<br/>exercises, sessions, session_exercises, set_logs")]
    CAT["Pinned exercise catalog<br/>57 entries from free-exercise-db"]
    LLM["Claude or OpenAI API<br/>optional, paid, one selected"]
    EV["Evaluation suite<br/>40 scenarios, independent validator"]

    U -->|"HTTPS via Caddy, one origin"| P
    P --> C
    C -->|"JSON over HTTPS, exact-origin CORS"| R
    R --> G
    R --> PL
    PL --> AI
    AI -.->|"one bounded call, falls back to rules"| LLM
    PL --> V
    AI --> V
    R --> ST
    ST --> DB
    R --> DB
    CAT --> PL
    EV -.->|"calls planner directly"| PL
    EV -.->|"re-checks every plan"| V
```

Text version:

```text
 Mobile / desktop browser
            │  HTTPS
            ▼
 ┌─────────────────────────────┐
 │ Next.js 16 (App Router, TS) │  frontend/   static pages + client components
 │  lib/api.ts → fetch()       │              NEXT_PUBLIC_API_URL (public config; "" = same origin)
 └──────────────┬──────────────┘
                │  JSON over HTTPS, restrictive CORS (exact origins)
                ▼
 ┌─────────────────────────────┐
 │ FastAPI (Python 3.12)       │  backend/app/
 │  routes/health.py           │   /api/health (readiness incl. database)
 │  routes/… (#2 #3 #5)        │   locations, catalog, generate, sessions, history
 │  planner/ (#3)  ai/ (#4)    │   filter → (AI order | score → select) → prescribe → validate
 │  validator (#3, reused #4/#6)│  catalog · equipment · time · level · restrictions · volume
 └──────────────┬──────────────┘
                │  SQLAlchemy 2.x ORM
                ▼
 ┌─────────────────────────────┐
 │ SQLite file                 │  AWP_DATABASE_URL → bind mount on the VPS disk (#7, #64)
 │  users · profiles · app_meta (#72) · locations (user_id) · location_photos (#62)
 │  exercises · exercise_images · sessions · session_exercises · set_logs
 └─────────────────────────────┘
```

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Frontend | Next.js App Router + TypeScript, plain CSS, no UI/state library | Brief §3; keeps the surface small for a one-person MVP |
| Backend | FastAPI + Pydantic v2 + SQLAlchemy 2 | Brief §3; typed request/response models and simple testing with `TestClient` |
| Dependency locking | `uv` (`backend/uv.lock`, `.python-version` = 3.12) and `npm` (`package-lock.json`) | Reproducible clean-checkout setup (course requirement) |
| Schema management | Idempotent `init_db()` (`create_all(checkfirst=True)`) run at startup, covered by `tests/test_db.py`; since #17 it also runs `add_missing_columns()`, which adds new **nullable** columns to existing tables and raises for anything else (no renames, drops or NOT NULL) | Brief §3 allows a documented initializer with schema tests instead of migrations for this MVP |
| Database location | `AWP_DATABASE_URL` env var; tests always use a temporary file | Lets #7 point at a durable volume without code changes; developer DB never touched by tests |
| CORS | Exact origin allow-list from `AWP_CORS_ORIGINS` | Brief §3 "restrictive CORS" |
| Errors | Unhandled exceptions return a generic 500 JSON body | Safe error responses; no stack traces or config leaks |
| Entities | `Location`, `Exercise`, `WorkoutSession`, `SessionExercise`, `SetLog`; equipment as a validated comma-separated list of codes | Minimal entity set from brief §3; validation added in #2 |
| Access gate (#2, retired by #72) | One shared `AWP_ACCESS_SECRET`; login set an HttpOnly, SameSite=Lax (Secure in production) cookie holding an HMAC-SHA256-signed expiry token; writes depended on `require_access`; 5 failed logins/min/IP → 429 | Brief §3 "minimal single-user access gate … no full account system" — until the owner asked for several people with their own data (#72) |
| Accounts and ownership (#72) | `users` (username unique and lower-cased, display name, argon2id hash via `argon2-cffi`, role `admin \| member`, active flag, `must_change_password`, `session_version`); the first admin from `AWP_ADMIN_USERNAME` / `AWP_ADMIN_PASSWORD` while the table is empty, every later account created by an admin with a temporary password shown once; `POST /api/auth/login` with username + password, the cookie an HMAC-SHA256 token of user id + session version + expiry signed with a key generated on first start (`app_meta`), checked against the user row on every request so deactivation or a password change ends older sessions; unknown usernames verify a dummy hash; the rate limit stays; `locations.user_id` (nullable, added by `init_db`; names unique per owner) and photos, sessions, history, progression hints and stats follow through the location, each route taking the user explicitly and answering 404 for a foreign id; `profiles` (goal, level, AI toggle, 128 px JPEG avatar) behind `GET/PUT /api/profile`, imported once from the browser; `/api/admin/*` for the admin role only (404 otherwise; no self-deactivation or self-demotion); `python -m app.accounts backfill` hands pre-#72 rows to the admin and rebuilds `locations` without the global unique name | Owner decision of 24 Nov 2026 (several users, admin-managed, no self-signup, email, OAuth or sharing); isolation tests (`tests/test_isolation.py`) are the acceptance gate because a missed filter would leak another person's data |
| Catalog (#2) | Curated 57-exercise subset of free-exercise-db pinned by commit + SHA-256, validated by Pydantic, mirrored into `exercises` at startup (idempotent upsert) | Brief §3; reproducible inputs for the planner and evaluation |
| AI adapter (#4, #66) | `app/ai/`: `Provider` protocol with `ClaudeProvider` (official `anthropic` SDK, structured JSON output under a schema, `effort: low`, bounded timeout, no retries), `OpenAIProvider` (official `openai` SDK, Responses API, the same schema in strict mode, `reasoning.effort: low`, same timeout and error mapping) and `MockProvider`; `factory.py` selects by `AWP_AI_PROVIDER` (`claude | openai | mock | none`) with one key variable; `reranker.py` builds the prompt from feasible ids only, parses strictly and drops invalid ids; the engine prescribes and validates the AI order with the rules code and falls back with an explicit reason; `actual_mode` ∈ {rules, hybrid, rules_fallback}; `ai` block in every response (provider, model, prompt version, fallback reason, latency, dropped ids, rationale — never the key) | Brief §4B; the model can never add an exercise or bypass a rule; CI uses the mock only |
| Logging/history (#5) | `POST /api/sessions` copies the generated plan into `sessions` + `session_exercises` (one of `planned_reps`/`planned_hold_seconds`); sets are upserted by `(session_exercise_id, set_number)` with bounded reps/seconds/weight/effort; `started → completed` is the only transition and completed sessions are immutable; `GET /api/sessions` returns only the list fields; the whole router sits behind `require_access`; the generate endpoint loads the last 3 completed sessions only for a signed-in caller (`history_sessions_used` in the response) | Brief §2 step 4, §3 (minimal entities, personal data behind the gate); keeps the planner pure — history is an input, not a query inside it |
| Evaluation (#6) | `evaluation/`: frozen scenarios + rubric committed before results; `eval_validator.py` re-implements the documented rules on plain JSON without importing the planner; `run_evaluation.py` runs the engine directly (no HTTP) per arm (`rules`, `hybrid_mock`, `hybrid_live`), injects provider failures per scenario, writes deterministic per-scenario JSON/CSV + summary with numerators/denominators, and `--check` reruns and diffs against the committed files in CI | Brief §5; reproducible from a clean checkout; the live arm is the only paid, optional step |
| Presentation gaps (#17, P1) | `SiteNav` in the root layout; the home page reuses `PlanForm` in a `compact` variant (location cards, time, level, the rest under "More options", last choices in `localStorage`) plus a three-tile glance; `session_exercises.note` (≤ 280 chars) with `PUT …/note` while a session is started; `lib/links.ts` builds a YouTube **search** URL per exercise (no API key, no embed, new tab with `noopener noreferrer`); presets 15/20/30/45/60; `total_minutes` from elapsed time capped at 180 min per session | Original plan presentation (slides 3–4): one home flow, "how I felt", a video guide, total minutes — in the cheapest honest form |
| Progress summary (#15, P1) | `app/stats.py::compute_stats` is a pure aggregation over completed sessions (totals, 8 Monday-based UTC week buckets, sets per pattern, top 5 exercises, volume, mean effort) behind `GET /api/sessions/stats` (gated, declared before `/{session_id}`); the History page renders stat tiles, one single-series column chart with hover/focus tooltips and a table view, and two rankings; `python -m app.seed` writes deterministic synthetic workouts through the rules planner into one labelled location and refuses production; `python -m app.seed_test_user` (#88) creates the synthetic member account `tester` with four `(test)` locations and twelve completed workouts over the last two weeks, recorded as the app records them (warm-up and cardio blocks, suggested weights, timed sets), for trying the per-user features by hand | Proposal §4 "history, statistics and progress" and "load dummy records to verify the dashboard", kept to one card and no chart library |
| End-to-end smoke (#5) | Playwright, chromium only, desktop + 375 px mobile projects; `webServer` starts the backend with a test-only secret on a fresh SQLite file and serves the production build | Brief §9 CI; one small deterministic journey test instead of a large suite |
| Planner (#3) | Pure `generate(catalog, PlannerInput)`: filter → pattern order (recent patterns last) → score (compound, level match, recency penalties) → prescribe → estimate; shared `validate_plan` recomputes every hard rule; explicit `no_plan` codes | Brief §4; deterministic, explainable, testable without a database |
| Photo equipment recognition (#50, P1) | `app/recognition/`: `RoboflowClient` speaks the hosted serverless API directly over locked `httpx` (base64 body, key in the `Authorization` header, bounded timeout, strict response validation); `service.prepare_image` (Pillow) checks type/size/pixels, applies EXIF orientation, downsizes to 1024 px and re-encodes without metadata; `label_map.v1.json` maps every one of the model's 13 classes explicitly to `equipment` / `ambiguous` / `unsupported`; `POST /api/equipment/recognize` (gated, 20/min/IP, never persists the photo) returns detections and suggestions only — the sheet merges what the user confirms and saves through the ordinary location endpoints. Thirteen specific machine `Equipment` items with 41 hand-reviewed exercises replace the never-imported "cable"/"machine" buckets | Suggest → confirm → save keeps brief §4 intact (the planner only sees the saved location); credentials and photos never leave the backend except the one provider call; one specific machine unlocks only its exercises ([docs/equipment-recognition.md](equipment-recognition.md)) |
| Vision-model recognition (#77, P1) | `app/recognition/vocabulary.py` (the closed list of 76 equipment ids with labels and one-line descriptions), `vision.py` (Claude image block / OpenAI Responses `input_image`, JSON-schema output, strict parse, ids outside the vocabulary dropped and counted, normalised boxes → the prepared frame), `combine.py` (mode `both`: vision first, detector labels under a vision box dropped, conflicts → one ambiguity question), `service.run_providers` (one or two calls, a surviving provider's answer is returned when the other fails); `AWP_RECOGNITION_PROVIDER` resolves to `vision` whenever an AI key exists | The owner's gym test (25 Nov 2026) showed the 13-class detector mislabelling ordinary machines; a vision model constrained to the app's own vocabulary maps straight onto catalog items with no manual labelling, keeps every safeguard (suggest → confirm → save) and reuses the AI adapter's key and SDKs ([docs/equipment-recognition.md](equipment-recognition.md)) |
| Config | `pydantic-settings`, prefix `AWP_`, documented in `.env.example` | Secrets only via environment; never committed |
| Deployment (#7, #64) | One Hostinger VPS: Caddy in Docker (`/opt/edge`) is the only listener on 80/443 and imports one site file per app; the app (`/opt/anywhere`) is two non-root containers on one origin (`/api/*` → uvicorn, else Next.js standalone) with the SQLite file bind-mounted on the server disk and a nightly online backup; images are built by GitHub Actions on push to `main`, pushed to GHCR and pulled by the server with the workflow's short-lived token; `AWP_COOKIE_SAMESITE=lax` because frontend and API share the origin | Brief §3 (one instance owning the file on a durable disk, exact CORS, secrets in host config); the owner's server hosts later apps as subdomains ([deployment.md](deployment.md), [deploy/vps/README.md](../deploy/vps/README.md)) |
| CI | GitHub Actions: backend ruff + pytest, frontend lint + typecheck + build, health smoke, Playwright journey (desktop + mobile), hygiene (no env/db files, secret patterns) | Brief §9 |

## Out of scope for this skeleton

Access gate (#2), planner and validator (#3), AI adapter (#4), logging/history (#5), evaluation
runner (#6) — #2, #3, #4, #5 and the deployment (#7, #64) are described above once merged. See [`project-links.md`](project-links.md) for issue links and
[`IMPLEMENTATION_BRIEF.md`](IMPLEMENTATION_BRIEF.md) for the full contract.

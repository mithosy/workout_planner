# Final report outline and submission checklist

Built from the evidence in this repository only. Every claim points at a file; items that are
not measured are marked **not evaluated**. The owner writes the prose; this outline fixes the
structure and the numbers.

## 0. Submission checklist (fill from the real final commit)

- [ ] Repository URL: https://github.com/mithosy/workout_planner (private → grader access per `docs/deployment.md` §7)
- [ ] Final commit hash: `__________` (`git rev-parse HEAD` on `main` after the last merge)
- [ ] Hosted frontend URL: `__________` · hosted backend health: `__________/api/health`
- [ ] README complete (authors/contributions, structure, prerequisites, exact steps, tested OS/Python, hardware, data/model versions, external/paid services, grader access)
- [ ] `evaluation/results/` committed and `run_evaluation.py --check` green in CI at the final commit
- [ ] `docs/deployment.md` §6 evidence filled (restart + redeploy persistence, mobile smoke)
- [ ] Report PDF uploaded before **30 Nov 2026 23:59 AoE (1 Dec 2026 15:59 Dubai)**

## 1. Problem and scope (source: proposal PDF; `docs/IMPLEMENTATION_BRIEF.md` §1–2)
- Problem: reduce workout preparation effort — choose a workout from location, equipment, time and recent activity.
- **Scope changes from the proposal and the plan presentation, stated as changes:** equipment-photo recognition, exercise images, embedded YouTube videos with "another video", outdoor activities (cycling, running) and calorie estimates are **not built**. Restored in reduced form: the progress dashboard as one summary card (#15, verified with synthetic seed records as the proposal planned); the single home flow with navigation, a per-exercise "how it felt" note, a YouTube search link per exercise, 15/60-minute presets and total minutes (#17). Logging/history kept minimal. The main AI contribution is recommendation + rule checking, not image recognition.
- Source note: the file `Project Proposal.pptx` contains unrelated *Portable Meeting Transcriber* slides and was not used. The real plan presentation (`workout_planner_presentation.pptx`, provided by the owner on 2026-11-10, seven slides plus a UI mockup) matches the proposal PDF and was used for the gap review that led to #15 and #17.

## 2. System overview (source: `docs/architecture.md`, README)
- Next.js 16 frontend, FastAPI backend, SQLite on a durable volume; single-user HMAC-cookie access gate; exact-origin CORS; safe errors.
- Journey: locations/equipment → generate (rules or hybrid) → start → log sets → finish → history → next plan varied.
- Entities: Location, Exercise, WorkoutSession, SessionExercise, SetLog.

## 3. Data (source: `docs/dataset-and-scope.md`, `data/sample/exercises.json`)
- 57-exercise curated subset of free-exercise-db at commit `f00c92c7` (Unlicense; metadata only), validated schema, pinned by SHA-256; equipment enum {bodyweight, dumbbells, bench, mat}; 12 patterns; 8 restriction tags.

## 4. Rules-based planner (source: `docs/planner-rules.md`, `backend/app/planner/`)
- Filter → pattern order (recovery heuristic) → score → select → prescribe → estimate → validate; explicit `no_plan` reason codes; deterministic (seeded tie-breaks).
- Time model and volume bounds (table from `planner-rules.md` §4–5).
- Tight-budget fallback added after the evaluation (`planner-rules.md` "Tight-budget fallback").

## 5. Hybrid AI variant (source: `planner-rules.md` §6, `backend/app/ai/`)
- Model orders only already-feasible ids; strict JSON schema; invalid ids dropped; same validator; fallback reasons; `actual_mode` reported in API and UI; key only in host configuration.
- **Live model status:** not run as of this outline (no key/cost authorised) → say so.

## 6. Logging and history (source: `backend/app/routes/sessions.py`, `frontend/app/sessions`, `/history`)
- started → completed, immutable; bounded validation; history feeds the planner for signed-in users; Playwright journey on desktop and 375 px.

## 7. Evaluation (source: `evaluation/comparison.md`, `evaluation/results/*/summary.json`)
Report exactly these, with denominators:
| Metric | rules | hybrid_mock |
|---|---|---|
| Hard-rule compliance | 33/33 | 33/33 |
| Generator reliability | 40/40, 0 unhandled | 40/40, 0 unhandled |
| Feasible-case coverage | 33/33 | 33/33 |
| No-plan appropriateness | 6/6 | 6/6 |
| Injected failures that fell back | — | 5/5, 0 violations |
| Recommendation quality (human, 1–5) | **not yet scored** | **not yet scored** |
| AI value added (real model) | — | **not evaluated** (no live run) |
- Finding → fix → rerun (TB-07, TB-09): before 31/33 coverage, after 33/33; scenarios unchanged.
- Reproducibility: `run_evaluation.py --check` byte-identical, in CI.
- UI smoke: Playwright desktop + mobile pass; backend restart pass; redeploy → from `docs/deployment.md` §6.

## 8. Deployment and reproducibility (source: `docs/deployment.md`, README)
- Provider, cost (≈ $7.25/month), durable disk, security checklist results, persistence evidence.
- Fresh-clone verification: date, OS, commands, outcome.

## 9. Limitations and threats to validity (source: `comparison.md` §7, `rubric.md` §4)
- Synthetic scenarios; small catalog; single rater; no clinical validation; no significance claims; mock ≠ AI quality; hand-transcribed rules in the independent validator.

## 10. Contributions and process (source: README "Authors", `docs/project-links.md`)
- Owner: requirements, scope, reviews, every merge, human evaluation, hosting authorisation.
- AI assistant: implementation, tests, CI, docs under review. Seven P0 issues, one PR each, handover comments, Project board.

## 11. Appendix
- API table (README), scenario list (`evaluation/scenarios.json`), rubric (`evaluation/rubric.md`), per-scenario results CSV.

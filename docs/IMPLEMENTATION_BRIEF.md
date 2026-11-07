# AI Workout Planner — Lean MVP Implementation Contract for Claude Code

**Version:** 2.0 (reduced scope) — 5 November 2026  
**Project:** AI Workout Planner: Workout Plan Anywhere  
**Delivery deadline:** 30 November 2026, 23:59 Anywhere on Earth (AoE) = **1 December 2026, 15:59 Dubai (UTC+4)**  
**Repository:** Not created; suggested name `ai-workout-planner`  
**GitHub integration:** Unknown; Claude must verify actual write access  
**Owner:** One student/developer, assisted by Claude Code  
**Operating rule:** **Seven required GitHub implementation issues. No optional features before the MVP and evaluation are complete.**

> **Claude Code: treat this file as an executable engineering brief, not a request to write another plan.** You are responsible for establishing GitHub tracking, implementing the scoped application, testing it, maintaining reproducible academic evidence, and leaving a substantive handover comment on **every GitHub issue**. Work through branches and pull requests. **Never merge a pull request or enable auto-merge without the user's explicit approval.** Never claim that an issue, connection, deployment, experiment, or evaluation is complete when it is not.

---

## 1. Source basis and decisions

This revision intentionally replaces the broader v1 implementation brief. Its scope reflects the user's later decision to simplify the project before the course deadline.

**Sources provided by the user**

1. `AI Workout Planner - Nayef Alblooshi.pdf`: the relevant proposal. Its core problem is reducing preparation effort by choosing workouts based on location, equipment, time and recent activity. The original concept also mentioned photos, YouTube guides and progress dashboards.
2. `Instructor Feedback on Proposal.docx`: four concerns: equipment-photo recognition is nontrivial and needs specific evaluation; measurable metrics and test sets are absent; workout-generation quality and safety must be explained; and the project has too many features.
3. `Project Requirements.docx`: final deliverables, four-page main report, grading and reproducibility rules, including exact GitHub repository URL and submitted commit hash.
4. `Project Proposal.pptx`: describes a *Portable Meeting Transcriber*, not this workout application. **Do not use this presentation to define workout-app requirements.** Note the discrepancy in the report's source/requirements notes if relevant.

**User-confirmed implementation decisions**

- Next.js/React (TypeScript) frontend, FastAPI (Python) backend and SQLite database.
- Online deployment: accessible from a laptop and a mobile browser.
- Main AI contribution: **workout recommendation and constraint/safety checking**, not equipment-photo recognition.
- Hybrid planner: exercise catalog + deterministic constraints + optional AI reranking/personalization.
- GitHub Issues **and** GitHub Projects with priorities, status and dependencies.
- Claude implements features, writes tests, opens PRs and posts handover comments; **the user approves merges**.
- Repository does not exist yet, and the GitHub connection method is unknown.

**Scope changes from the original proposal** (record as changes, not as source requirements): photo recognition, YouTube guides and a sophisticated analytics dashboard are deferred. Workout logging/history remain, but deliberately minimal. The proposal did not specify the precise web stack, evaluation thresholds, hosting provider or authentication approach; these are engineering choices, not quotations from the instructor.

---

## 2. Product goal and one complete MVP user journey

**Goal:** In a mobile or desktop browser, configure available equipment, choose a workout time, receive a practical workout, record completion and see a brief history — while being able to compare rule-based and AI-assisted recommendations in a reproducible experiment.

**Only required user journey:**

1. Choose/create a location (e.g., Home / Gym) and tick available equipment (bodyweight, dumbbells, bench, mat; extend only if needed).
2. Choose time (e.g., 20 / 30 / 45 minutes), experience level (beginner or intermediate), and optional excluded movements. Use a simple goal such as general strength; do not build goal-management screens.
3. Generate a workout. Show exercises, sets/reps, estimated duration, minimal instructions and the reason for the choice. Clearly show **no feasible workout** when constraints cannot be met.
4. Record completion using simple sets/reps and optional weight or effort; see the last workouts in a basic history list.

**Hard MVP boundaries**

| Build now | Explicitly defer / do not build |
|---|---|
| Manual equipment selection by location | Equipment photo/video recognition |
| Small, version-pinned exercise catalog | Huge exercise library, commercial integrations |
| Rules-based planner + optional AI reranking | AI coaching chatbot, arbitrary AI-invented exercises |
| Server-side constraints and explanation | Clinical risk assessment or medical safety guarantees |
| Minimal session logging and recent history | Charts, analytics dashboard, gamification, wearable sync |
| Online responsive interface | Native mobile app, notifications, social features |
| Minimum security for public deployment | Full account system, social login, user roles, enterprise auth |
| 40 reproducible scenarios, test automation and report evidence | A large user study or extensive personalization engine |

**Non-negotiable:** Do not add these deferred features even if they seem quick. After all seven P0 issues are merged, evaluated and documented, ask the user whether to create a separately prioritized P2 backlog. The deadline and evaluation take precedence over polish.

---

## 3. Lean technical architecture

```text
Mobile / desktop browser
          |
   Next.js frontend (TypeScript)
          |
    FastAPI REST endpoints
          |
    Planner service
       |         \
       |          Optional LLM adapter (selected catalog IDs only)
       v                     |
Exercise catalog + deterministic filtering/validation
          |
 SQLite (locations, equipment, sessions, logs)
```

**Practical defaults, subject to verification:**

- Frontend: Next.js App Router, React, TypeScript, straightforward responsive styling. Avoid a heavy component framework or state-management system unless needed.
- Backend: Python FastAPI with Pydantic. Use minimal, readable modules for catalog, planner, logging, evaluation and database. SQLite + SQLAlchemy; migrations only if they materially help reproducibility, otherwise a documented idempotent initializer with schema tests is acceptable for this MVP.
- Exercise catalog: first assess [`yuhonas/free-exercise-db`](https://github.com/yuhonas/free-exercise-db) (exercise JSON with level/equipment/muscle/instruction fields). Import a small validated subset (suggest **30–60 usable entries**, not hundreds). Pin source revision; document metadata licensing and separately verify image rights. Images are **not required** for the MVP.
- AI: provider adapter and structured JSON response with only valid exercise IDs drawn from the safe candidate list. No user-provided API key should ever be committed. Use mocked responses in CI; evaluate a real provider only after credentials/cost authorization. No implication that mock output proves AI quality.
- Runtime: one reproducible local setup with locked frontend/Python dependencies; synthetic fixtures; `.env.example`; no Docker requirement unless it simplifies deployment.
- Hosting: HTTPS app with a reachable backend and **persistent SQLite storage**. SQLite must live on a genuinely durable mounted volume, not a deploy-time or ephemeral filesystem. One backend instance/write owner; test persistence across restart/redeploy. If paid hosting is necessary, explain pricing and obtain authorization *before* provisioning. Do not replace SQLite with another database without user approval.
- Security: because the app is online, protect all write operations and personal history. Prefer a **minimal single-user access gate** backed by server-side checks, secure HTTP-only cookies or an equivalently sound, documented mechanism. Avoid a full registration/account/permissions subsystem. Public grader/demo mode, if offered, must use **synthetic data** and have no unauthenticated persistent write access. Add baseline input validation, restrictive CORS, secret handling and safe error responses. Never expose personal workout data in public demos.

**Minimal entities** (combine tables where justified): `Location`, `Exercise`, `Session`, `SessionExercise`, `SetLog`; equipment can be a normalized list/association or a validated small enum. Keep the model small. Required API behavior: location/equipment read/write, catalog read, workout generation, session create/complete/log, recent history, readiness/health. Define exact routes while implementing Issue 1; avoid redundant endpoints.

---

## 4. Planner and measurable safety rules

### A. Deterministic baseline

1. Read selected location/equipment, time, experience level, explicit exclusions and a short recent-history window (e.g., previous 2–3 sessions).
2. Restrict to known catalog exercise IDs; normalize equipment requirements. Exclude entries requiring unavailable equipment, beyond the supported experience level, or tagged with user-excluded movements.
3. Construct a simple session: a small warm-up allowance, approximately **3–5 exercises**, bounded sets/reps/rest and a transparent time estimate including transitions. Avoid recently repeated muscle patterns where practical. Do not overcomplicate periodization.
4. If the constraints prevent a reasonable session, return a documented `no_plan` response with the limiting reason, **not invented exercises or a forced workout**.
5. Return stable, explainable outputs under a fixed seed/input so tests can be repeated.

### B. Optional hybrid AI variant

1. Provide the AI only the **already feasible candidate IDs** and short, non-sensitive context (equipment, time, goal, experience, recent exercise IDs); no diagnosis or identifiable health history.
2. Have the AI rank/select IDs and return strict structured output; the model may not invent an exercise, prescribe a medical intervention or override hard rules.
3. Run the **same deterministic post-validation** on the AI-selected plan, including duration and volume limits. On invalid IDs, parse errors, provider outage or missing credentials, use and identify the deterministic fallback.
4. Record `requested_mode`, `actual_mode`, validator result and (for evaluation only) model/prompt versions, without exposing secrets.

### C. Explicit, machine-testable constraints

- **Catalog:** every selected exercise has a known imported ID.
- **Equipment:** every required item is available at the selected location (bodyweight is always permitted if otherwise suitable).
- **Time:** estimated warm-up + work + rest + transition time does not exceed the requested budget.
- **Experience:** beginner users do not receive expert/advanced-tagged exercises.
- **Restrictions:** explicitly excluded exercise IDs or restricted movement tags never appear.
- **Volume:** bounded number of exercises, sets and reps according to a documented conservative rule; do not claim these limits are medically certified.
- **Recovery heuristic:** avoid immediately repeating recently trained patterns when an alternative exists; define how this is scored rather than claiming to prevent injury.
- **Failure handling:** return a valid plan, an explicit no-plan result, or a clearly identified safe fallback — never silently bypass constraints.

**Safety terminology:** a workout that passes software checks is **rule-compliant**, not clinically or universally safe. The app is not a medical device. If restrictions cannot be assessed reliably from the catalog tags, reject or ask the user to select an appropriate alternative rather than making confident medical claims.

---

## 5. Academic evaluation: small, real and reproducible

**Commit the rubric and 40 scenario inputs before measuring the final systems.** Use synthetic data only. Both planners must receive the same scenario, catalog version, rule checks and duration calculator.

**40-scenario suite, predeclared mix:**

- 10 equipment/location combinations (including bodyweight only and a no-equipment mismatch).
- 10 time-budget boundary cases (including short limits and infeasible cases).
- 10 restriction/experience cases (including explicit excluded movements, beginner and unsupported combinations).
- 10 recent-history and failure cases (including repeat patterns, no history, malformed AI response, timeout and missing API key).

The categories describe **primary test purposes**; vary other factors within each. Include both valid-plan and explicit `no_plan` expected outcomes. Avoid changing the holdout scenarios after seeing evaluation outcomes; if fixes require changes, version them and rerun/reveal the change.

| Metric | Precise method | Proposed target |
|---|---|---|
| **Hard-rule compliance** | For *every returned workout* run an independent validator across catalog, equipment, duration, level, restrictions and volume. Count violations. No-plan responses are separately inspected for correctness. | **100% of returned plans** pass known, predefined rules (0 violations in suite) |
| **Generator reliability** | For all 40 cases, verify the response is a valid plan, justified `no_plan`, or explicitly reported validated fallback; capture exceptions. | **40/40** return defined outcomes; 0 unhandled errors |
| **Feasible-case coverage** | Independently mark cases with at least one feasible catalog workout, then count when a valid workout is generated. | Report fraction; aim **>=90%**; distinguish incorrect no-plan responses |
| **Recommendation quality** | Predefine a 1–5 human rubric for relevance, variety, practicality and history awareness. Blind-review at least **20 paired feasible scenarios**, randomized A/B order, without seeing mode labels. | Aim for **mean >=4/5**; report actual mean/median, counts and disagreement/limitations |
| **AI value added** | Compare rules-only vs real AI-assisted outputs on the **same** 20 cases using the same rubric; compare means and per-scenario deltas; count fallback rate and violations. | Aim for a **positive quality difference**, but report zero/negative results honestly; do not claim significance with inadequate sample |
| **UI logging & persistence** | Automated smoke: configure → generate → log sets → save → refresh → recent history; test mobile viewport and restart/redeploy durability. | All defined smoke cases pass |

**Important measurement rules:**

- Never report a `100% safety` claim without qualifying it as *compliance with predefined rules on tested scenarios*.
- Do not count `no_plan` as a valid workout; record separately whether refusing a workout was appropriate.
- Evaluation outputs must include raw per-scenario inputs, actual modes, results and failures — not only a final score.
- Real AI comparison requires an actual configured model and recorded model/prompt/version/settings. Mocked calls test integration, **not AI recommendation quality**. If real access is unavailable, show `not evaluated` and explain the limitation; do not fabricate scores.
- Explain the single-rater bias if the student is the only human evaluator, and do not claim clinical validation or statistically significant superiority.
- Targets are **proposed project criteria** rather than instructor-specified thresholds or achieved results.

Minimum committed evidence:

```text
evaluation/
  scenarios.json           # 40 fixed, labeled test inputs
  rubric.md                # definitions, scoring, human-review procedure
  run_evaluation.py        # repeatable baseline/hybrid runner
  results/                 # sanitized per-case JSON/CSV and summary
  comparison.md            # actual metrics, failure analysis, limitations
```

Test exercise selection and safety rules with fast unit tests **in addition** to the 40-scenario end-to-end evaluation. The grader should be able to reproduce measured results locally with documented commands, excluding any optional paid-provider results that require their own key.

---

## 6. GitHub-first setup: verify capabilities; then create the records

**Do not assume that a ChatGPT GitHub connection is a Claude Code GitHub write connection.** On startup, inspect the actual environment:

1. Check repository filesystem; `git --version`, `gh --version`, `gh auth status`, `claude mcp list` where available. Never print tokens. Discover the authenticated owner and whether GitHub MCP or `gh` supports repo/issue/PR writes. For Projects, `gh` is a reliable option if authenticated with the required `project` scope.
2. First inspect whether a repo/project named `ai-workout-planner` already exists. Reuse matching resources safely and avoid duplicates. If absent, create **a private GitHub repository** under the authenticated account, then a linked **GitHub Project v2** named `AI Workout Planner — MVP`. If account/owner ambiguity cannot be resolved safely, ask the user before creation.
3. Create/inspect Project fields: **Status** (`Backlog`, `Ready`, `In Progress`, `In Review`, `Blocked`, `Done`) and **Priority** (`P0 Required`, `P1 Later`, `P2 Stretch`). Configure the board view, if supported, grouped by Status and ordered by explicit issue rank. If the CLI/API cannot create a board *view*, give the user the exact manual UI step; the underlying Project and issue tracking must still work.
4. Create labels `priority:P0`, `priority:P1`, `priority:P2`, `type:feature`, `type:chore`, `type:test`, `type:docs`, `blocked`, `needs-review`. Make issue labels agree with Project Priority. Add all seven **actual GitHub Issues** to the Project with priority, initial status, dependencies and ordering. Do not use Project draft notes instead of Issues.
5. Record verified repo URL, Project URL, authenticated owner, issue numbers and integration path in `docs/project-links.md`. **Do this before feature coding.** A bootstrap commit for governance files is allowed to establish `main`.
6. Ensure graders can access the repo **at submission**. Because it begins private, confirm with the user whether to invite graders or change visibility; **never change visibility unilaterally**.

**GitHub CLI reference commands — examples, not blind copy/paste:**

```bash
gh auth status
gh api user --jq .login
gh project list --owner @me
# If project scope is missing, prompt user to authorize:
gh auth refresh -s project

# After the repository owner and target Project have been verified:
gh project create --owner @me --title "AI Workout Planner — MVP"
gh project field-create <PROJECT_NUMBER> --owner @me \
  --name Priority --data-type SINGLE_SELECT \
  --single-select-options "P0 Required,P1 Later,P2 Stretch"
gh project link <PROJECT_NUMBER> --owner @me --repo OWNER/ai-workout-planner

gh issue create --repo OWNER/ai-workout-planner \
  --title "[P0-01] Setup, architecture and CI" \
  --label "priority:P0,type:chore" --body-file /path/to/issue.md

gh project item-add <PROJECT_NUMBER> --owner @me --url <ISSUE_URL>
gh project item-edit <PROJECT_NUMBER> --owner @me \
  --url <ISSUE_URL> --field Priority --value "P0 Required"
```

Look up the exact command syntax in the installed CLI/help and use returned real IDs/URLs. If authentication or Projects permissions fail, write a clear local connection-check note and **stop remote mutations and feature implementation** until the user fixes access. Do not invent GitHub issue IDs or treat a local list as live GitHub issues. Creating a project board is a required process step; if UI-specific configuration is blocked, report the precise limitation and track issues with available features while awaiting that setup.

References: [GitHub CLI](https://cli.github.com/manual/), [GitHub Projects](https://cli.github.com/manual/gh_project), [item edit](https://cli.github.com/manual/gh_project_item-edit), [official GitHub MCP](https://github.com/github/github-mcp-server).

---

## 7. Exactly seven required implementation issues

**Create these seven GitHub issues before coding.** All are P0 because they constitute the MVP; order them in Project rank `01` through `07` and use dependencies. Do not create a separate issue for authentication, history, photo recognition, YouTube or analytics unless an actual defect/blocker forces a linked sub-issue. Treat this as seven milestones with checkable subtasks, not unlimited work packages.

### P0-01 — Repo setup, compact architecture and CI

- **Depends on:** GitHub bootstrap.
- **Deliver:** repo baseline, Next.js/FastAPI development skeletons, SQLite schema initialization, `.env.example`, consistent local start instructions, minimal architecture diagram/decision note, PR template and GitHub Actions tests/lint/build.
- **Acceptance:** clean checkout runs frontend and backend; health endpoint works; example test passes in CI; no secrets or local database files committed.
- **Keep small:** do not build login/account management as its own component.

### P0-02 — Exercise catalog and manual equipment selection

- **Depends on:** 01 merged.
- **Deliver:** version-pinned curated 30–60 exercise dataset; importer/validation; locations and their manual equipment lists; minimal UI to choose/edit equipment; minimal online write gate if not provided elsewhere.
- **Acceptance:** equipment mappings are testable; source/license documented; backend rejects invalid values; location changes persist securely; usable on a mobile viewport.
- **Keep small:** no photo recognition, no exercise photos unless rights are verified and work is trivial.

### P0-03 — Explainable rules-only planner with validation

- **Depends on:** 02 merged.
- **Deliver:** deterministic filtered/selected workout; constraints listed in Section 4; transparent time estimate; documented scoring and `no_plan` behavior; small generation UI.
- **Acceptance:** tests cover equipment, duration, exclusions, experience, recovery heuristic and impossible inputs; returned workouts pass the shared validator; feasible cases generate sensible results.
- **Keep small:** no ML model or complex optimization engine here.

### P0-04 — Optional AI reranking, post-validation and fallback

- **Depends on:** 03 merged.
- **Deliver:** one provider adapter, schema-constrained selection from safe IDs, strict post-validation, deterministic fallback, displayed actual generation mode; mocked tests for invalid/timeout/no-key cases.
- **Acceptance:** AI cannot introduce unknown/excluded exercises; provider failures don't break the flow; real API credentials are only requested with authorization; if live calls are not run, mark the limitation honestly.
- **Keep small:** no chatbot, fine-tuning, prompt marketplace or multiple providers.

### P0-05 — Minimal workout completion and recent history

- **Depends on:** 03 merged (04 may proceed independently after 03).
- **Deliver:** start/finish session, record sets/reps (optional weight/effort), persist to SQLite, show last completed workouts in a simple list, protect public write endpoints.
- **Acceptance:** end-to-end generate → record → refresh → history passes; bad values rejected; user history is not publicly exposed; mobile interaction is functional.
- **Keep small:** no charting or long-term analytics dashboard.

### P0-06 — Evaluation suite and baseline-vs-hybrid results

- **Depends on:** 03, 04, 05 merged.
- **Deliver:** 40 fixed scenarios, scoring rubric (written before final measurement), independent validator, script to run baseline/hybrid, sanitized raw/results table, honest comparison/limitations.
- **Acceptance:** measurable metrics from Section 5 reported with counts and denominators; actual failures retained; tests reproducible; no fabricated AI improvements; include a few adversarial cases and mobile workflow test outcomes.
- **Keep small:** no large-scale study or additional ML training.

### P0-07 — Online deployment, grader docs and submission evidence

- **Depends on:** 05, 06 merged (hosting evaluation can be researched in advance).
- **Deliver:** stable HTTPS URL; mobile smoke; durable SQLite volume verified after restart; basic security check; comprehensive README, setup/evaluation commands, exact tested versions, source traceability, report outline and handover checklist.
- **Acceptance:** browser workflow actually works online; persisted record survives a deployment/restart; grader can set up locally and reproduce baseline evaluation; hosted cost/limits disclosed; README has tested OS, Python version and all team member contributions.
- **Keep small:** no production-grade scaling, observability platform or complex deployment pipeline.

**Dependency note:** Issue 04 and Issue 05 are independent *after Issue 03 is merged*; work on the highest-ranked unblocked issue. **Never** build dependent features on an unapproved, unmerged PR and imply that they are integrated.

**P1/P2 candidate ideas — not implementation issues now:** better charts, equipment-photo recognition, YouTube guides, richer profile, wider catalog, more robust authentication, export and multi-user support. The initial Project should contain only the seven required implementation issues, plus any genuinely necessary bug/blocker issues discovered during delivery.

---

## 8. Required GitHub issue template and professional implementation procedure

### Each issue body

```markdown
## Goal and requirement trace
Why this issue matters; source/brief section.

## Priority, order, dependencies
P0 Required; delivery rank; linked GitHub issues / merge prerequisites.

## In scope / out of scope
Clear scope boundary to prevent expansion.

## Implementation notes
Expected modules/APIs/decisions, assumptions and risks.

## Acceptance criteria
- [ ] Observable functional result
- [ ] Negative/edge-case behavior
- [ ] Unit/integration/E2E test evidence as relevant
- [ ] Updated documentation
- [ ] GitHub handover comment and PR exist

## Verification
Exact reproducible commands and relevant expected outputs.
```

### For every issue, without exception

1. **Select:** choose highest-ranked `Ready` issue whose predecessors are merged; read issue and prior comments. Confirm that acceptance criteria are still valid.
2. **Assign / track:** assign issue to the authenticated owner if possible; set Status `In Progress`; add a short plan comment if implementation differs from the initial issue.
3. **Branch:** update local `main`; create `feat/<number>-short-name`, `test/<number>-short-name`, or `docs/<number>-short-name`; no feature commits directly to `main`.
4. **Implement:** complete only the scoped functionality. Add focused tests, type checks, input validation, clean error handling and docs. Keep the change reviewable; split only if genuinely necessary and link any new sub-issue.
5. **Verify:** actually run relevant tests, lint/build and acceptance checks; keep exact commands/results. If tools or credentials are absent, mark **not run** rather than claiming success. Never mark an issue complete to bypass CI.
6. **Commit/push:** meaningful commit messages that reference `#<issue-number>`; push only to the feature branch. Open a PR referencing the issue (e.g., `Refs #23`), include a summary, test evidence, limitations and reviewer checklist. **Avoid auto-closing** language before the manual merge is approved.
7. **Post handover as an actual GitHub *issue comment*:** use the template below immediately after implementing/opening the PR, even if work remains blocked. PR description alone is not a substitute.
8. **Review gate:** change Project Status to `In Review`, add label `needs-review`, and give the user the issue URL and PR URL. **Do not merge**, even if CI is green. Await explicit approval.
9. **After user merges:** verify merge commit and final deployed/default-branch state; post a short follow-up issue comment if needed; close the issue and mark Project Status `Done`. If changes are requested, keep issue open and return it to `In Progress`.
10. **Resume responsibly:** after a new Claude session, inspect live GitHub Issues, Project fields, PRs and `main` before taking action. No duplicate issues, duplicate PRs or falsely closed work.

**Required issue handover comment, every time:**

```markdown
## Implementation handover — YYYY-MM-DD
- **Issue:** #N — title
- **Branch / PR:** real branch and PR URL (or `not created` + reason)
- **Commit:** actual short SHA(s)
- **Implemented:** exact changes and user-visible behavior
- **Verification:** commands, pass/fail counts, links to CI logs or checked-in evidence
- **Acceptance criteria:** which passed / failed / not tested, with reasons
- **Design decisions:** short explanation of important trade-offs
- **Risks / limitations:** defects, missing credentials, security or evaluation gaps
- **Feedback / next steps:** recommended corrections or next eligible issue
- **Reviewer action:** review PR + tests; user to approve/merge manually
```

**Status rules:** `Backlog` → `Ready` → `In Progress` → `In Review` → `Done`; use `Blocked` when authentication, permissions, provider access, hosting cost or an unmerged prerequisite prevents completion. A PR waiting for approval is **In Review**, not Done. Add follow-up comments for fixes rather than rewriting a past handover.

**Security/governance:** no force push to shared branches, no secrets in commit/issues/logs, no hidden paid charges, no unapproved repo-visibility change, no production data used in synthetic evaluation, no unsupported completion claims.

---

## 9. Minimal repository layout and CI

```text
ai-workout-planner/
  .github/
    workflows/ci.yml
    ISSUE_TEMPLATE/
    pull_request_template.md
  frontend/                 # Next.js, types, components, tests
  backend/                  # FastAPI, planner, catalog, DB, tests
  data/sample/              # synthetic data + pinned catalog subset/provenance
  evaluation/
    scenarios.json
    rubric.md
    run_evaluation.py
    results/
    comparison.md
  docs/
    IMPLEMENTATION_BRIEF.md
    architecture.md
    dataset-and-scope.md
    deployment.md
    project-links.md
    final-report-outline.md
  .env.example
  .gitignore
  README.md
```

**CI:** on every PR, run backend tests (especially safety/constraint tests), frontend type/lint/build, and simple integration smoke tests. Keep AI tests deterministic by mocking provider responses. Include a security sanity check for secrets and ignore generated DBs, `.env`, virtual environments and caches. Add the full evaluation runner to documented local commands; CI can run a small deterministic subset to stay fast.

**Developer experience:** README must give exact setup/run/test/evaluation commands, package versions and env variables; use fixed/locked dependency versions. Verify all commands on a clean checkout before calling setup reproducible. Use concise architecture documentation rather than many ADRs.

---

## 10. Course submission requirements — cannot be deferred

The course requires one **final PDF report** (maximum upload **100 MB**) with clickable repository URL and **exact commit hash**; source/tests/config templates/small sample data must be available to graders and match that commit.

**Report structure** (main content **no more than four pages**; appendices allowed): title and all team members on page 1, unnumbered abstract, then:

1. Motivation and objectives.
2. Architecture and implementation (including architecture diagram and changes from original proposal).
3. Testing, evaluation and results (real metrics, quality comparison, failures and limitations).
4. Deliverables, setup and use (repo URL, exact commit hash, tested workflow).
5. Conclusion.

**Formatting:** A4, single column, margins 2.5 cm; Times New Roman 12 pt justified body/abstract, line spacing 1.15, paragraph spacing 0 before/6 pt after; 16 pt centered bold title, 12 pt centered team names; 14 pt bold section headings, 12 pt bold subsections; 12 pt before/6 pt after headings; tables/captions at least 10 pt; page numbers bottom right; no separate cover page.

**Grading weights:** architecture 20%; implementation/code/documentation 30%; testing/evaluation 30%; reproducibility/setup/use 10%; clarity/formatting 10%.

**README requirements:** authors and contributions, project structure, prerequisites, exact install/config/start/test/evaluate steps, tested OS/Python versions, hardware, data/model versions/access instructions, required external/paid services and grader accessibility. Keep test/evaluation scripts, configs and real results in the repo. Do not commit secrets, caches, downloaded bulky models or Python environments.

**Submission gate:** no invented results; all seven issues actually merged with user approval; submitted code passes clean-checkout tests; live URL and DB persistence checked; repo accessible to graders; PDF meets formatting; hash in report matches the final code snapshot. Make the report *from actual evidence* — never from aspirational issue descriptions.

---

## 11. Milestones and deadline protections

Use the seven issues as delivery checkpoints, **not rigid time promises**. Since the course deadline is near, perform evaluation-design tasks early during Issues 01–03, even though the complete results are finalized in Issue 06.

| Order | First priority | Completion gate |
|---|---|---|
| 01 | Reproducible skeleton + CI | Local clean start works |
| 02 | Curated exercise data + equipment | Valid catalog and equipment CRUD |
| 03 | Deterministic safe planner | Known hard constraints covered by tests |
| 04 | AI adapter + fallback | Invalid model output can never bypass rules |
| 05 | Workout logging/history | Usable end-to-end core flow |
| 06 | 40-case evaluation + honest comparison | Measured, repeatable results saved |
| 07 | Hosted demo + docs/report evidence | Grader-ready hosted and local experience |

If time gets short, **do not cut evaluation, safety tests, reproducibility, repo traceability or honest disclosure**. Simplify visual design, history fields or catalog breadth first. If a required milestone remains incomplete, record it transparently; do not silently label it done.

---

## 12. First instruction to Claude Code — execute now

1. Read this entire file. It replaces any older, wider implementation brief. Use the workout proposal and feedback as context; **ignore the unrelated meeting-transcriber slides for requirements**.
2. Inspect the current project directory; verify actual GitHub authentication and available MCP/`gh` write actions, repository ownership and Projects permissions. Show no tokens.
3. Reuse or create the **private** repo `ai-workout-planner` and linked GitHub Project `AI Workout Planner — MVP` under the correct owner. Create priority/status fields and view if supported; disclose exact manual UI steps if not.
4. Create **exactly seven P0 implementation issues** from Section 7 with full acceptance criteria, rank/dependencies and correct GitHub Project fields. Link all real URLs; do **not** start feature development until GitHub tracking exists.
5. Commit this brief into the repo at `docs/IMPLEMENTATION_BRIEF.md` and implement Issue 01 on a feature branch. Run checks, open a PR, post the required **handover comment on Issue 01**, set it to `In Review`, and request the user's approval. **Do not merge yourself.**
6. After a user-approved merge, continue with the highest-ranked unblocked issue. For **every** issue repeat branch → code → tests → PR → issue handover comment → user review → approved merge → Done.
7. Flag only genuine blockers (GitHub login, Project scope, required provider credentials, paid hosting authorization, repo visibility/grader access). Present exact next actions. No fictitious implementation progress or evaluation statistics.

**Success means:** a small, real, online workout planner with an explainable baseline, validated optional AI enhancement, persistent workout logging, reproducible evaluation and a professional GitHub history — not a wide feature showcase.

---

## Technical reference links (external; verify in the live environment)

- GitHub CLI reference: https://cli.github.com/manual/
- GitHub Projects: https://cli.github.com/manual/gh_project
- GitHub Project item-edit: https://cli.github.com/manual/gh_project_item-edit
- GitHub MCP server: https://github.com/github/github-mcp-server
- Exercise dataset (candidate): https://github.com/yuhonas/free-exercise-db
- Example of persistent-disk constraints (not a provider commitment): https://render.com/docs/disks
- Next.js deployment guidance: https://nextjs.org/docs/app/getting-started/deploying
- FastAPI CORS documentation: https://fastapi.tiangolo.com/tutorial/cors/

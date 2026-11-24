# Project links and GitHub tracking

Verified on 2026-11-07 via the GitHub CLI (`gh` 2.102.1), authenticated as **`mithosy`**
(scopes: `gist`, `project`, `read:org`, `repo`, `workflow`). No GitHub MCP server is configured;
`gh` is the integration path for repository, issue, PR and Project writes.

| Item | Value |
|---|---|
| Repository | https://github.com/mithosy/workout_planner (private; owner `mithosy`) |
| Default branch | `main` |
| GitHub Project v2 | **AI Workout Planner — MVP** — https://github.com/users/mithosy/projects/1 (linked to the repository) |
| Project fields | `Status`: Backlog, Ready, In Progress, In Review, Blocked, Done · `Priority`: P0 Required, P1 Later, P2 Stretch · `Rank`: number (delivery order 1–7) |
| Labels | `priority:P0`, `priority:P1`, `priority:P2`, `type:feature`, `type:chore`, `type:test`, `type:docs`, `blocked`, `needs-review` |
| Note | The brief suggested the repository name `ai-workout-planner`; the owner supplied the existing empty private repository `workout_planner`, which is reused instead. |
| Live app | https://anywhere.nayef.cloud (frontend + `/api`, owner's VPS; #64) · health: https://anywhere.nayef.cloud/api/health |
| Monitoring | https://status.nayef.cloud (Uptime Kuma) · landing page https://nayef.cloud |
| Deploy workflow | https://github.com/mithosy/workout_planner/actions/workflows/deploy-vps.yml (push to `main`; manual run with a commit SHA = rollback) |
| Container images | `ghcr.io/mithosy/awp-backend`, `ghcr.io/mithosy/awp-frontend` (private packages of this repository) |
| Retired | https://awp-frontend-orcin.vercel.app (Vercel, 2026-11-07; owner to delete) · Render blueprint removed in #64 |

## The seven P0 implementation issues

| Rank | Issue | Depends on (GitHub "blocked by") | Initial status |
|---|---|---|---|
| 1 | [#1 Repo setup, compact architecture and CI](https://github.com/mithosy/workout_planner/issues/1) | — | Done |
| 2 | [#2 Exercise catalog and manual equipment selection](https://github.com/mithosy/workout_planner/issues/2) | #1 | Done |
| 3 | [#3 Explainable rules-only planner with validation](https://github.com/mithosy/workout_planner/issues/3) | #2 | Done |
| 4 | [#4 Optional AI reranking, post-validation and fallback](https://github.com/mithosy/workout_planner/issues/4) | #3 | Done |
| 5 | [#5 Minimal workout completion and recent history](https://github.com/mithosy/workout_planner/issues/5) | #3 | Done |
| 6 | [#6 Evaluation suite and baseline-vs-hybrid results](https://github.com/mithosy/workout_planner/issues/6) | #3, #4, #5 | Done |
| 7 | [#7 Online deployment, grader docs and submission evidence](https://github.com/mithosy/workout_planner/issues/7) | #5, #6 | In Progress (hosting delivered by [#64](https://github.com/mithosy/workout_planner/issues/64)) |
| 8 | [#15 Progress summary on History and synthetic seed data](https://github.com/mithosy/workout_planner/issues/15) (P1 Later) | #5, #6 | Done |
| 9 | [#17 Presentation gaps: navigation and home quick start, feeling note, YouTube link, presets, total minutes](https://github.com/mithosy/workout_planner/issues/17) (P1 Later) | #5, #15 | In Progress |

All seven are real GitHub Issues, labelled `priority:P0`, assigned to `mithosy`, added to the Project
with `Priority = P0 Required` and `Rank` = delivery order, and linked with native issue dependencies.

## Board view — one manual step

The GitHub CLI/API cannot create Project *views*. To get the board grouped by Status and ordered by rank:

1. Open https://github.com/users/mithosy/projects/1.
2. Click **+ New view** (next to the view tabs) → choose **Board**.
3. In the view menu (▾ on the tab): **Column by → Status**, **Sort by → Rank, ascending**, then **Save changes**.
4. Optionally rename the view to `MVP board`.

Issue tracking, fields and dependencies work without this view.

## Workflow (brief §8)

Branch `feat|test|docs/<issue>-<name>` from `main` → implement + tests → PR `Refs #N` → handover comment
on the issue → label `needs-review`, Status `In Review` → **owner reviews and merges manually** →
issue closed, Status `Done`. Claude never merges or enables auto-merge.

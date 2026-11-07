# GitHub connection check — 2026-11-05

Local note required by the implementation brief (Section 6). No tokens are recorded here.

## Verified

| Check | Result |
|---|---|
| GitHub CLI | `gh` 2.102.1 installed |
| Authenticated account | `mithosy` (github.com, keyring, HTTPS git protocol) |
| Token scopes | `gist`, `read:org`, `repo`, `workflow` |
| Repository | `mithosy/workout_planner` exists, **private**, **empty** (no default branch, no issues, default labels only) — https://github.com/mithosy/workout_planner |
| `mithosy/ai-workout-planner` | does not exist (the brief's suggested name; the user supplied `workout_planner` instead, so that repo is reused) |
| Repo / issue / PR / Actions writes | covered by `repo` + `workflow` scopes (not yet exercised) |
| GitHub MCP server | not configured; `gh` is the integration path |
| Local tools | Node 26.5.0, npm 11.17.0, pnpm, uv (CPython 3.11–3.14) |

## GitHub Projects scope — resolved 2026-11-07

The owner ran `gh auth refresh -s project`; the token now includes `project`. The Project, fields, labels and seven issues were created afterwards (see `project-links.md`).

### Original finding (2026-11-05)

`gh project list --owner @me` fails with:

```text
error: your authentication token is missing required scopes [read:project]
```

The Project `AI Workout Planner — MVP`, its Status/Priority fields and the issue-to-Project
links cannot be created or even inspected until the token has the `project` scope.

**Fix (run by the repository owner, interactive browser approval):**

```bash
gh auth refresh -s project
```

Per Section 6 of the brief, remote mutations (labels, issues, Project, pushes) and feature
implementation are paused until this is done.

## Non-blocking note — local git

`/usr/bin/git` refuses to run because the Xcode licence has not been accepted
(`xcode-select -p` → `/Applications/Xcode.app/Contents/Developer`). The separately installed
Command Line Tools git works and is used for this project instead:

```bash
DEVELOPER_DIR=/Library/Developer/CommandLineTools git --version   # git 2.50.1
```

Optional permanent fix by the owner (needs an administrator password): `sudo xcodebuild -license`.

# Dataset and scope — exercise catalog (issue #2)

## Source

| | |
|---|---|
| Dataset | [`yuhonas/free-exercise-db`](https://github.com/yuhonas/free-exercise-db) (`dist/exercises.json`, 876 exercises) |
| Pinned revision | commit `f00c92c7dcf1216a928a52c3706c7ce8e2f71ed5` (default branch `main`, fetched 2026-11-07) |
| Source checksum | SHA-256 of the pinned `dist/exercises.json` is recorded in `data/sample/exercises.json → provenance.source_sha256` |
| Licence (metadata) | **Unlicense** — public domain (`LICENSE.md` in the source repo). Exercise names, levels, muscles and instructions are therefore reused freely. |
| Images | **Imported at the pinned commit** (issue #35, superseding the hotlinking of #34): `python -m app.catalog.importer images` fetches `exercises/<id>/0.jpg` and `1.jpg` (start and end position) for every catalog exercise from commit `f00c92c` into `data/sample/images/`, with `data/sample/images.manifest.json` recording size and SHA-256 per file; `importer check` verifies them offline and CI runs it. At start-up the photos are loaded into the `exercise_images` table and served by `GET /api/exercises/{id}/images/{0,1}`, so the running app makes no request to GitHub. Licence: the repository publishes everything under the Unlicense; its README says the data was restructured from `wrkout/exercises.json` and the photos' original authorship is not documented, so their status rests on the repository's claim. The owner decided on 20 Nov 2026 to ship them with the app on that basis, with attribution in the UI. |
| Upstream caveat | The source README notes `force`, `mechanic` and `equipment` are incomplete (`null`) for some entries; the selection avoids such entries. |

## What was imported

`data/sample/exercises.json` holds **57 exercises** (brief target: 30–60), produced by
`backend/app/catalog/importer.py` from the hand-curated selection in
`data/sample/catalog_selection.json`.

Selection criteria:

1. Source `equipment` is `body only` or `dumbbell` — the only source values that map onto the MVP equipment set.
2. Category `strength`, plus a few `stretching`/`plyometrics` entries for warm-up/conditioning variety.
3. At least one instruction step (one candidate, `Side_Bridge`, has none and was dropped).
4. Coverage: every equipment combination, every movement pattern, mostly beginner with some intermediate and **one expert** entry (`Handstand_Push-Ups`) so the "beginner never receives expert" rule is testable.
5. Exercises needing a pull-up bar, parallel bars or machines are excluded — those items are not in the equipment set.

| Level | Count |
|---|---|
| beginner | 42 |
| intermediate | 14 |
| expert | 1 |

| Required equipment | Count |
|---|---|
| none (bodyweight only) | 11 |
| mat | 10 |
| bench | 5 |
| dumbbells | 20 |
| dumbbells + bench | 11 |

Movement patterns: squat 5, lunge 5, hinge 7, push_horizontal 8, push_vertical 5, pull_horizontal 6, core 8, arms 6, shoulders 2, calves 1, conditioning 2, mobility 2.

## Fields added by curation (not in the source)

| Field | Meaning | Who uses it |
|---|---|---|
| `equipment` | items that **must** be available at the location; `bodyweight` is implicit and never listed | equipment constraint (#3) |
| `pattern` | one primary movement pattern from a 12-value enum | variety/recovery heuristic (#3) |
| `tags` | restriction tags: `overhead`, `jump`, `floor`, `spinal_flexion`, `rotation`, `single_leg`, `inverted`, `bent_over` | user exclusions (#3) |

Rules applied when assigning them:

- **Mat rule:** exercises performed lying on the floor (back or prone) require `mat`. Hands-and-feet exercises (push-ups, planks, inchworm) do not.
- **Bench rule:** exercises that use a bench for support, incline or elevation require `bench` even when the source labels them `body only` (e.g. `Bench_Dips`, `Incline_Push-Up`).
- Source `level` values are copied verbatim; no re-grading was done.
- Tags describe what the movement involves, not medical suitability. A user excluding `overhead` removes all overhead-tagged exercises; the app makes no claim about why that is appropriate for them (brief §4 safety terminology).

## Equipment model

`Equipment` enum: `bodyweight`, `dumbbells`, `bench`, `mat`. A location stores the subset of
`dumbbells | bench | mat` it has; `bodyweight` is always available and is dropped if submitted.
Any other value is rejected with HTTP 422.

## Reproducing / updating the catalog

```bash
cd backend
uv run python -m app.catalog.importer check              # offline: committed file vs schema + selection (CI runs this)
uv run python -m app.catalog.importer build              # re-download the pinned revision and regenerate
uv run python -m app.catalog.importer build --source /path/to/exercises.json   # from a local copy
```

Changing the selection file or the pinned commit is a reviewed change: rerun `build`, commit the
regenerated `exercises.json`, and note the change here. After #6, any catalog change also
requires rerunning the evaluation suite (brief §5).

## Scope confirmation

Not built, by decision (brief §2): equipment photo/video recognition, exercise images, large
catalog, commercial integrations, multi-user accounts.

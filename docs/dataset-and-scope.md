# Dataset and scope — exercise catalog (issue #2; widened in #44)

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

`data/sample/exercises.json` holds **95 exercises**: the 57 imported for #2 (brief suggestion:
30–60) plus 38 kettlebell, barbell and resistance-band exercises imported in #44, when the schema's
cap (`CATALOG_MAX`) was raised from 60 to 100. All are produced by
`backend/app/catalog/importer.py` from the hand-curated selection in
`data/sample/catalog_selection.json`; the #44 import changed no field of any earlier exercise, so
the frozen evaluation fixtures (`run_evaluation.py --check`) reproduce byte-identically.

Selection criteria:

1. Source `equipment` is `body only`, `dumbbell`, `kettlebells`, `barbell` or `bands` — the source values that map onto the equipment set (`SOURCE_EQUIPMENT` in the importer). Still not mapped, by decision in #44: `cable` and `machine` (gym stations; "machine" is many different machines), `medicine ball` (mostly partner or wall throws), `exercise ball`, `e-z curl bar` and `foam roll` (few entries, little the planner's patterns need). The Locations sheet lists them as "Not imported yet".
2. Category `strength`, plus a few `stretching`/`plyometrics` entries for warm-up/conditioning variety.
3. At least one instruction step (one candidate, `Side_Bridge`, has none and was dropped).
4. Coverage: every equipment combination, every movement pattern, mostly beginner with some intermediate and **one expert** entry (`Handstand_Push-Ups`) so the "beginner never receives expert" rule is testable.
5. Exercises needing a pull-up bar, parallel bars or machines are excluded — those items are not in the equipment set.
6. (#44) For kettlebells, barbell and bands: about a dozen each, beginner entries first where the source has them (the source grades almost every kettlebell exercise intermediate), covering squat, hinge, push and pull plus arms, shoulders or calves, and at most one support item (bench or mat) next to the weighted one. Two source entries that would have qualified cannot be imported: `One-Arm_Kettlebell_Swings` has no instructions and `Kettlebell_Halo` has no photos.

| Level | Count |
|---|---|
| beginner | 68 |
| intermediate | 26 |
| expert | 1 |

| Required equipment | Count |
|---|---|
| none (bodyweight only) | 11 |
| mat | 10 |
| bench | 5 |
| dumbbells | 20 |
| dumbbells + bench | 11 |
| kettlebells | 11 |
| kettlebells + mat | 2 |
| barbell | 10 |
| barbell + bench | 2 |
| barbell + mat | 1 |
| bands | 10 |
| bands + bench | 2 |

Movement patterns: squat 10, lunge 7, hinge 13, push_horizontal 14, push_vertical 8, pull_horizontal 12, core 9, arms 9, shoulders 6, calves 2, conditioning 2, mobility 3.

## Fields added by curation (not in the source)

| Field | Meaning | Who uses it |
|---|---|---|
| `equipment` | items that **must** be available at the location; `bodyweight` is implicit and never listed | equipment constraint (#3) |
| `pattern` | one primary movement pattern from a 12-value enum | variety/recovery heuristic (#3) |
| `tags` | restriction tags: `overhead`, `jump`, `floor`, `spinal_flexion`, `rotation`, `single_leg`, `inverted`, `bent_over` | user exclusions (#3) |

Rules applied when assigning them:

- **Mat rule:** exercises performed lying on the floor (back or prone) require `mat`. Hands-and-feet exercises (push-ups, planks, inchworm) do not.
- **Bench rule:** exercises that use a bench for support, incline or elevation require `bench` even when the source labels them `body only` (e.g. `Bench_Dips`, `Incline_Push-Up`).
- **Weighted rule (#44):** source `dumbbell`, `kettlebells`, `barbell` and `bands` map to the item of the same name, which the selection must list; the importer refuses a selection that names a weighted item its source does not (and a body-only source that requires one). `barbell` means a bar with plates; where the source starts the bar at shoulder height (`Barbell_Squat`, `Standing_Military_Press`, the bench presses) a rack is assumed, as in any gym with a barbell. A few band entries anchor the band to a post or under a bench, as their source instructions say.
- Source `level` values are copied verbatim; no re-grading was done.
- Tags describe what the movement involves, not medical suitability. A user excluding `overhead` removes all overhead-tagged exercises; the app makes no claim about why that is appropriate for them (brief §4 safety terminology).

## Equipment model

`Equipment` enum: `bodyweight`, `dumbbells`, `bench`, `mat`, `kettlebells`, `barbell`, `bands`
(the last three since #44). A location stores the subset of the non-bodyweight items it has, in
enum order; `bodyweight` is always available and is dropped if submitted. Any other value is
rejected with HTTP 422.

## Reproducing / updating the catalog

```bash
cd backend
uv run python -m app.catalog.importer check              # offline: committed file vs schema + selection (CI runs this)
uv run python -m app.catalog.importer build              # re-download the pinned revision and regenerate
uv run python -m app.catalog.importer build --source /path/to/exercises.json   # from a local copy
uv run python -m app.catalog.importer images             # fetch both photos of every catalog exercise at the pinned commit
```

Changing the selection file or the pinned commit is a reviewed change: rerun `build` and
`images`, commit the regenerated `exercises.json`, the new photos and the manifest, and note the
change here. After #6, any catalog change also requires rerunning the evaluation suite (brief §5);
an additive change whose new exercises need equipment no scenario has (as in #44) must leave
`run_evaluation.py --check` byte-identical.

## Scope confirmation

Not built, by decision (brief §2): equipment photo/video recognition, exercise images, large
catalog, commercial integrations, multi-user accounts.

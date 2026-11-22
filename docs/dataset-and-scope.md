# Dataset and scope — exercise catalog (issue #2; widened in #44 and #46)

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

`data/sample/exercises.json` holds **761 exercises** (511 after #46, 552 after #50, 747 after #53): every source exercise that the annotation
layer (`data/sample/annotations.v1.json`, see below) marks `reviewed` (95: the 57 hand-picked for
#2 and the 38 kettlebell, barbell and band entries of #44) or `auto` (416, proposed by the rules
of `backend/app/catalog/annotate.py`). The brief's 30–60 figure was a suggestion and #44 raised
the cap to 100; #46 removed the upper bound (`CATALOG_MIN` stays as a truncation guard) and imported
every suitable exercise. The full audit — counts by equipment, level, category, instruction
completeness and photos, the criteria for "suitable", every exclusion with its reason and the
quality of the rules — is `docs/catalog-audit.md`.

Selection criteria (the audit's §3): data complete (instructions and both photos at the pinned
commit); every required item can be stated in the equipment model; no partner; category
`strength`, `powerlifting`, `plyometrics`, `stretching`, since #53 `strongman` and since #54
`cardio` (olympic weightlifting is out); and an unambiguous pattern and tag annotation — or a
hand-reviewed one (#50, #53, #54). 115 source entries stay `flagged` with their reasons (the
audit's §5 and §9); there is no open review queue.

| Level | Count |
|---|---|
| beginner | 478 |
| intermediate | 235 |
| expert | 34 (never prescribed) |

Required items with at least five exercises (the full table is the audit's §7):

| Required item | Exercises needing it |
|---|---|
| bench | 186 |
| barbell | 128 |
| dumbbells | 125 |
| mat | 107 |
| none (bodyweight only) | 79 |
| kettlebells | 52 |
| cable_station | 46 |
| bands | 43 |
| pull_up_bar | 18 |
| smith_machine | 18 |
| cable_crossover_station | 15 |
| exercise_ball | 14 |
| foam_roller | 11 |
| ez_curl_bar | 11 |
| plyo_box | 11 |
| weight_plate | 10 |
| sled | 9 |
| medicine_ball | 7 |
| lat_pulldown_machine | 7 |
| cones | 7 |
| chains | 6 |
| suspension_trainer | 6 |
| seated_row_machine | 5 |

Movement patterns: arms 118, mobility 106, push_horizontal 78, core 75, hinge 69, conditioning 57, pull_horizontal 56, squat 43, shoulders 42, push_vertical 41, pull_vertical 26, lunge 20, calves 11, neck 5.

The 95 earlier exercises keep their ids and every curated field (`test_pre_44_exercises_are_unchanged`
checks the 57 of #2 against the frozen copy in `evaluation/fixtures/catalog-v1.json`).

## Fields added by curation (not in the source)

| Field | Meaning | Who uses it |
|---|---|---|
| `equipment` | every item that **must** be available at the location; `bodyweight` is implicit and never listed | equipment constraint (#3) |
| `pattern` | one primary movement pattern from a 13-value enum (`pull_vertical` added in #46) | variety/recovery heuristic (#3) |
| `tags` | restriction tags: `overhead`, `jump`, `floor`, `spinal_flexion`, `rotation`, `single_leg`, `inverted`, `bent_over` | user exclusions (#3) |

Rules applied when assigning them (hand-applied in #2 and #44; automated for the rest in #46,
see `docs/catalog-audit.md` §4–5 for every rule):

- **Mat rule:** exercises performed lying on the floor (back or prone) require `mat`. Hands-and-feet exercises (push-ups, planks, inchworm) do not.
- **Bench rule:** exercises that use a bench for support, incline or elevation require `bench` even when the source labels them `body only` (e.g. `Bench_Dips`, `Incline_Push-Up`).
- **Weighted rule (#44):** source `dumbbell`, `kettlebells`, `barbell` and `bands` map to the item of the same name, which the selection must list; the importer refuses a selection that names a weighted item its source does not (and a body-only source that requires one). `barbell` means a bar with plates; where the source starts the bar at shoulder height (`Barbell_Squat`, `Standing_Military_Press`, the bench presses) a rack is assumed, as in any gym with a barbell. A few band entries anchor the band to a post or under a bench, as their source instructions say.
- **Annotation layer (#46):** `data/sample/annotations.v1.json` (version 1) has one entry per source
  exercise with `equipment`, `pattern`, `tags`, the `source` of the values (rule names, or
  `reviewed`) and a `status`. `reviewed` entries are never overwritten by the rules; `auto` entries
  are imported as proposed; `flagged` entries carry their reasons and are **never imported** — a
  missing or unreviewed annotation is never read as "no restrictions". Regenerate with
  `python -m app.catalog.annotate propose --source <exercises.json>`; accept a flagged entry by
  setting its status to `reviewed` with the chosen values.
- Source `level` values are copied verbatim; no re-grading was done. A blank instruction step
  (two source entries) is dropped at import; every other field is verbatim.
- Tags describe what the movement involves, not medical suitability. A user excluding `overhead` removes all overhead-tagged exercises; the app makes no claim about why that is appropriate for them (brief §4 safety terminology).

## Equipment model

`Equipment` enum: `bodyweight`, `dumbbells`, `bench`, `mat`, `kettlebells`, `barbell`, `bands`
(since #44), `pull_up_bar`, `medicine_ball`, `exercise_ball`, `ez_curl_bar`, `foam_roller` (since
#46), and since #50 thirteen **specific machines** — `lat_pulldown_machine`, `seated_row_machine`,
`leg_press_machine`, `leg_extension_machine`, `leg_curl_machine` (lying), `seated_leg_curl_machine`,
`chest_press_machine`, `chest_fly_machine`, `shoulder_press_machine`, `arm_curl_machine`,
`seated_dip_machine`, `dip_station`, `smith_machine` — one per class the photo recognition can
detect, each unlocking only the hand-reviewed exercises performed on exactly that machine
([equipment-recognition.md](equipment-recognition.md) §3). A location stores the subset of the
non-bodyweight items it has, in enum order; `bodyweight` is always available and is dropped if
submitted. Any other value is rejected with HTTP 422. Not modelled, by decision: the generic
"cable station" and "machine" buckets of the source (a station is many different machines; the 107
cable/machine entries not performed on one of the thirteen machines stay flagged), plyo boxes,
suspension trainers and strongman implements.

## Reproducing / updating the catalog

```bash
cd backend
uv run python -m app.catalog.importer check              # offline: committed file vs schema + annotations + photo manifest (CI runs this)
uv run python -m app.catalog.annotate propose --source /path/to/exercises.json  # re-propose auto/flagged entries; reviewed ones are kept
uv run python -m app.catalog.importer build --source /path/to/exercises.json    # regenerate from the annotation file (reviewed + auto)
uv run python -m app.catalog.importer build              # same, downloading the pinned revision first
uv run python -m app.catalog.importer images             # fetch the photos that are not on disk yet; rewrite the manifest
```

Changing the annotation file, the rules or the pinned commit is a reviewed change: rerun `build`
and `images`, commit the regenerated `exercises.json`, the new photos and the manifest, and note
the change here. The frozen v1 evaluation always runs against `evaluation/fixtures/catalog-v1.json`
(the 57 exercises of #2), so `run_evaluation.py --check` stays byte-identical whatever the catalog
does; a catalog change must instead regenerate baseline v2 (`run_evaluation.py --v2`) and update
`docs/evaluation.md` (brief §5).

## Scope confirmation

Not built, by decision (brief §2): equipment photo/video recognition, commercial integrations,
multi-user accounts. The "small catalog" and "no exercise images" limits of the brief were lifted
by the owner in #35 (photos) and #46 (every suitable source exercise).

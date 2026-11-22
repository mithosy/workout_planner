# Equipment recognition — live evaluation harness (issue #50)

**Live evaluation: NOT RUN.** No Roboflow API key and no labelled photos were available on
2026-11-21. The harness was exercised only on the synthetic replay fixture
(`fixtures/replay.json`, hand-written stand-ins, not provider output). Every number this
directory can print today is about the harness, not about the model.

This is a separate evaluation from the planner evaluation (`evaluation/results`,
`evaluation/baseline-v2`, `docs/evaluation.md`); it shares the conventions (deterministic outputs,
metrics reported with their denominators, "not evaluated" said out loud) and nothing else.

## Purpose

The photo feature sends one downsized JPEG to Roboflow's hosted model
`gym-equipment-ersfc-ae34r/1` (RF-DETR, 13 classes, CC BY 4.0) and maps the returned labels to the
catalog's equipment identifiers through the versioned `backend/app/recognition/label_map.v1.json`.
The model page advertises mAP@50 97.6 %, precision 96.5 %, recall 93.6 %. **Those are the author's
claims on the author's own validation split.** They say nothing about photos taken in our gyms with
our phones, and they never substitute for measurement. This harness measures what the user
experiences: for a real photo, which equipment ids would have been suggested, which were right,
which were missed, which were invented, and what that does to the planner.

Two steps, deliberately separate:

| step | script | network | cost | output |
|---|---|---|---|---|
| live inference | `run_live.py` | yes, one POST per photo | Roboflow credits | `runs/<UTC stamp>/raw.json` (git-ignored) |
| scoring | `score.py` | none | none | `report.json` next to the raw.json + a Markdown summary |

One paid run is scored as often as needed: the provider is asked at a deliberately low confidence
(0.05) and the production threshold (`AWP_RECOGNITION_CONFIDENCE`, default 0.4, marked
PROVISIONAL in `backend/app/config.py`) is applied offline.

## Collecting photos

- Take the photos yourself or use photos whose licence allows this use; record the source in
  `notes`. Vary angle, distance, lighting (daylight, dim evening light), and background (other
  machines behind, mirrors, people cropped out).
- Include the **supported** machines (the 13 model classes → the `*_machine`, `dip_station`,
  `pull_up_bar`, `smith_machine` ids) **and negatives**: cable crossover stations, treadmills,
  ellipticals, dumbbell racks, benches with nobody on them. A good model says nothing on them;
  every suggestion on a negative is a false suggestion.
- Put every photo of the **same physical machine in one `group`**, whatever the angle. The
  manifest is rejected if a group has photos in both splits, so a machine that tunes the threshold
  can never also be evaluated.
- `split`: `tune` photos are used for `--threshold-sweep` and for choosing the threshold; `eval`
  photos give the reported numbers. Aim for a few photos per supported class on each side; a
  class with no labelled photo is reported as *not evaluated*, never as 0.
- Store the files under `photos/` (git-ignored) and label them in `manifest.json` (copy
  `manifest.example.json`).

### Manifest format (`manifest.example.json`)

```json
{
  "version": 1,
  "images": [
    {
      "file": "photos/lat_pulldown_01_front.jpg",
      "sha256": null,
      "group": "lat-pulldown-gymA-1",
      "split": "tune",
      "equipment": ["lat_pulldown_machine"],
      "unsupported_present": [],
      "notes": "Front view, 2 m, daylight from the left."
    }
  ]
}
```

| field | meaning |
|---|---|
| `file` | path relative to the manifest; also the image's key in every output |
| `sha256` | of the **original** file. Leave `null`: `run_live.py` fills it in before the run, and refuses to run when a filled value no longer matches the file (the labels would describe a different picture). `score.py` checks it again against the run |
| `group` | one id per physical machine |
| `split` | `tune` or `eval` |
| `equipment` | canonical ids (`app.catalog.schema.Equipment` values) of the supported equipment visible; `[]` for a negative; `bodyweight` is never listed |
| `unsupported_present` | free text for equipment the catalog does not model; used to count false suggestions on such photos |
| `notes` | anything a reviewer should know |

## Running

```bash
cd backend
# live (needs AWP_ROBOFLOW_API_KEY or ROBOFLOW_API_KEY in the environment or backend/.env)
uv run python ../evaluation/equipment_recognition/run_live.py \
    --manifest ../evaluation/equipment_recognition/manifest.json [--confidence 0.05] [--limit 5]
# scoring, offline, repeatable
uv run python ../evaluation/equipment_recognition/score.py \
    --raw ../evaluation/equipment_recognition/runs/<stamp>/raw.json \
    --manifest ../evaluation/equipment_recognition/manifest.json \
    --split tune --threshold-sweep          # choose the threshold on the tune split…
uv run python ../evaluation/equipment_recognition/score.py \
    --raw ../evaluation/equipment_recognition/runs/<stamp>/raw.json \
    --manifest ../evaluation/equipment_recognition/manifest.json \
    --split eval --threshold 0.4            # …then report on the eval split once
# the harness itself, on the synthetic fixture
uv run python ../evaluation/equipment_recognition/score.py \
    --replay ../evaluation/equipment_recognition/fixtures/replay.json \
    --manifest ../evaluation/equipment_recognition/fixtures/manifest.replay.json
uv run --locked pytest -q tests/test_recognition_eval.py
```

`run_live.py` exits with code 2 and prints `NOT RUN: …` when no key is configured or when any
listed photo is missing or changed; nothing is sent in that case. It continues past a
`ProviderError` on one photo (kind and HTTP status are recorded; that photo is *not evaluated*).

`raw.json` records: run timestamps, `model_id`, `api_url` (never the key), label-map version,
the confidence requested from the provider, the settings at the time (production threshold,
timeout, prepared image long side), per image the sha256 of the original, the prepared size, the
wall-clock latency around the call, the provider's `inference_id` and `time`, and the provider's
actual JSON body. `report.json` has sorted keys and no timestamps of its own (the run's are
copied), so the same raw.json always gives the same bytes.

## What is measured, and how

Scoring is **image-level set matching per equipment class**. The recorded predictions go through
the same `map_detections` the API uses, with the chosen threshold and the versioned label map, so
what is scored is exactly what the user would have been shown.

- The suggested set of an image is the equipment of `suggestions`. Duplicate detections of one
  class collapse to one presence (the mapper merges them). **Unsupported** labels (e.g.
  `lateral raises machine`) and **unknown** labels never become suggestions; they are counted.
- **Ambiguous** labels (`reg curl machine` → lying or seated leg curl) are counted as *needs
  clarification*. They are scored as **correct if any candidate is labelled present**: every present
  candidate joins the suggested set as a TP (the user would pick it). If no candidate is present it
  is one false suggestion in the micro totals (`fp_unattributed_ambiguous`) and cannot be
  attributed to a per-class row, so per-class FP sums can be lower than micro FP by that count.
- Per image: **TP** = id suggested and labelled present; **FP** = suggested, not labelled;
  **FN** = labelled present, not suggested.
- **Per-class precision / recall** = TP/(TP+FP) and TP/(TP+FN) with the counts shown; `n/a` when
  the denominator is 0, never `0.0`. **Micro** = the same over all images.
- **Class coverage**: labelled images per equipment id, and the supported ids with no labelled
  photo (*not evaluated*).
- **Negatives**: false suggestions on *pure negatives* (no supported equipment labelled) and on
  images listing `unsupported_present`.
- **Missed** (the FN list), ambiguous / unsupported / unknown counts, detections below threshold.
- **Latency**: median (nearest-rank p50) and nearest-rank p95 of the recorded `latency_ms` of
  successful calls, plus min and max.
- **End-to-end compatibility**: per image and per user level (beginner, intermediate), the number of
  catalog exercises feasible — every required item in the set, bodyweight implicit, level allowed —
  with (a) the labelled equipment, (b) the equipment a user ends up with after confirming all
  **correct** suggestions (TP), and (c) the number **wrongly unlocked**: feasible with TP∪FP but not
  with the labelled set. Sums, means and (b)/(a) are reported.
- **Threshold sweep** (`--threshold-sweep`): micro precision/recall at 0.1 … 0.9 on the **tune
  split only**. Thresholds below the confidence the provider was asked for are flagged *not
  evaluated* (those detections were never recorded).
- *Not evaluated* images are listed with the reason (error in the run, missing from the run, hash
  mismatch, in the run but not in the manifest); they are never silently dropped or counted as 0.

**This is not mAP.** No box overlap (IoU), no ranking and no per-class average precision is
computed, so none of these numbers is comparable with the model page's mAP@50. "Classification
agreement / per-class precision and recall at the image level" is the honest name for what is
measured: does the photo lead to the right equipment being offered?

## Cost, privacy, hygiene

- **Cost.** Roboflow bills hosted inference per image in credits. One `run_live.py` call sends one
  request per manifest entry (`--limit` caps it); scoring is free and offline, which is why the
  threshold is tuned on recorded predictions.
- **Privacy.** Photos stay on the machine that runs the harness. During a live run only the
  prepared image is sent — EXIF orientation applied, long side 1024 px, re-encoded JPEG without
  metadata (`app.recognition.service.prepare_image`, the same preparation as the API). `photos/` and
  `runs/` are git-ignored (root `.gitignore`, "#50"). The API key is read from the environment and
  never printed or written; `raw.json` carries the `api_url`, not the key.
- **Fixtures.** `fixtures/replay.json` is marked `"status": "replay-synthetic"` and its
  `$comment` says the predictions are hand-written; `score.py` prints a banner for it. A real run
  is marked `"status": "live"`.

## Files

| file | role |
|---|---|
| `README.md` | this document |
| `manifest.example.json` | the labelled-manifest schema with four example entries |
| `common.py` | manifest schema (pydantic), hashing, JSON encoding, sys.path setup |
| `run_live.py` | live inference → `runs/<stamp>/raw.json` |
| `score.py` | offline scoring → `report.json` + Markdown |
| `fixtures/replay.json`, `fixtures/manifest.replay.json` | synthetic raw.json and labels for tests |
| `backend/tests/test_recognition_eval.py` | pytest coverage of both scripts (mock transport, no network) |

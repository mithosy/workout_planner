# Equipment recognition — live evaluation harness (issues #50, #77)

**Status on 25 Nov 2026.** Harness v2 scores the three recognition modes (`roboflow`, `vision`,
`both`) from one recorded run. **Detector arm: run live** on the owner's one kept gym photo
(`photos/owner/gym_photo_01.jpg`, a biceps curl machine): 0 TP / 0 FP / 1 FN — the detector's top
answer is "lateral raises machine" at 0.401 (unsupported, so nothing is suggested) and "arm curl
machine" only at 0.095, which is the failure #77 fixes. **Vision arm: run on 29 Nov 2026** in the capped comparison of issue #85 (six labelled stock
photos, both providers, results under `experiment1/live/` and `docs/evaluation-audit.md` §C2); the
owner's own gym photo above is not part of that set. The synthetic replay (`fixtures/replay.vision.json`) exercises every path of the harness;
numbers printed from it say nothing about any model.

This is a separate evaluation from the planner evaluation (`evaluation/results`,
`evaluation/baseline-v2`, `docs/evaluation.md`); it shares the conventions (deterministic outputs,
metrics reported with their denominators, "not evaluated" said out loud) and nothing else.

## Purpose

The photo feature sends one downsized JPEG to a recogniser and maps the answer to the catalog's
equipment identifiers:

- **vision** (#77): the configured AI provider's vision model (OpenAI `gpt-6-luna` on the live
  server, or a Claude model) with the app's closed vocabulary of 76 equipment ids
  (`backend/app/recognition/vocabulary.py`); strict JSON back, ids outside the list dropped.
- **roboflow** (#50): Roboflow's hosted detector `gym-equipment-ersfc-ae34r/1` (RF-DETR, 13
  machine classes, CC BY 4.0) through the versioned `label_map.v1.json`. Its page advertises
  mAP@50 97.6 % — **the author's claims on the author's own validation split**, no substitute for
  measurement.
- **both**: the two merged as the API merges them (`backend/app/recognition/combine.py`).

This harness measures what the user experiences: for a real photo, which equipment ids would have
been suggested, which were right, which were missed, which were invented, how long it took, what
it cost, and what that does to the planner.

Two steps, deliberately separate:

| step | script | network | cost | output |
|---|---|---|---|---|
| live inference | `run_live.py --provider both` | yes, one call per provider per photo | vision tokens + Roboflow credits | `runs/<UTC stamp>/raw.json` (git-ignored) |
| scoring | `score.py --mode all` | none | none | `report.<mode>.json` + `comparison.md` next to the raw.json, Markdown on stdout |

One paid run is scored as often as needed: the detector is asked at a deliberately low confidence
(0.05), the vision model's whole answer is recorded, and the production threshold
(`AWP_RECOGNITION_CONFIDENCE`, default 0.4, marked PROVISIONAL in `backend/app/config.py`) is
applied offline. A run recorded with `--provider both` scores all three modes from the same bytes.

## Collecting photos

- Take the photos yourself or use photos whose licence allows this use; record the source in
  `notes`. Vary angle, distance, lighting (daylight, dim evening light), and background (other
  machines behind, mirrors, people cropped out).
- Label **every catalog item** visible (`app.catalog.schema.Equipment` values): machines, free
  weights, benches, cardio. Since #77 the vision model can name all of them, so a labelled bench
  next to a press is a true positive for it and a miss for the detector, which is the point of
  the comparison. Include **negatives**: an empty corner, a lateral raise machine (no catalog
  exercise), a water fountain. A good recogniser says nothing on them; every suggestion on a
  negative is a false suggestion.
- Put every photo of the **same physical machine in one `group`**, whatever the angle. The
  manifest is rejected if a group has photos in both splits, so a machine that tunes the threshold
  can never also be evaluated.
- `split`: `tune` photos are used for `--threshold-sweep` and for choosing the threshold; `eval`
  photos give the reported numbers. Aim for a few photos per item on each side; an item with no
  labelled photo is reported as *not evaluated*, never as 0.
- Store the files under `photos/` (git-ignored) and label them in `manifest.json`. The owner's
  photos go in `photos/owner/`: copy them from a phone, or from the live gallery (the server's
  `location_photos` table holds the 1024 px metadata-free JPEG the app sent to the recogniser;
  `gym_photo_01.jpg` is photo id 1 there). Never commit a photo; only labels and hashes are
  committed.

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
| `equipment` | canonical ids of the catalog equipment visible; `[]` for a negative; `bodyweight` is never listed |
| `unsupported_present` | free text for equipment the catalog does not model; used to count false suggestions on such photos |
| `notes` | anything a reviewer should know |

## Running

```bash
cd backend
# live. vision needs AWP_AI_PROVIDER=claude|openai + AWP_AI_API_KEY (+ AWP_RECOGNITION_VISION_MODEL
# to override AWP_AI_MODEL); the detector needs AWP_ROBOFLOW_API_KEY. Put them in the environment
# or backend/.env; never on the command line of a shared shell history.
uv run python ../evaluation/equipment_recognition/run_live.py \
    --manifest ../evaluation/equipment_recognition/manifest.json --provider both [--limit 5]
# scoring, offline, repeatable: one report per mode plus comparison.md
uv run python ../evaluation/equipment_recognition/score.py \
    --raw ../evaluation/equipment_recognition/runs/<stamp>/raw.json \
    --manifest ../evaluation/equipment_recognition/manifest.json --mode all
# choose the threshold on the tune split…
uv run python ../evaluation/equipment_recognition/score.py --raw … --mode vision \
    --split tune --threshold-sweep
# …then report on the eval split once
uv run python ../evaluation/equipment_recognition/score.py --raw … --mode vision \
    --split eval --threshold 0.4
# the harness itself, on the synthetic fixtures
uv run python ../evaluation/equipment_recognition/score.py \
    --replay ../evaluation/equipment_recognition/fixtures/replay.vision.json \
    --manifest ../evaluation/equipment_recognition/fixtures/manifest.replay.vision.json --mode all
uv run --locked pytest -q tests/test_recognition_eval.py
```

`run_live.py` exits with code 2 and prints `NOT RUN: …` when the chosen provider's key is
missing (`--provider vision` or `both` without an AI key, `roboflow` or `both` without a Roboflow
key) or when any listed photo is missing or changed; nothing is sent in that case. It continues
past a `ProviderError` on one provider for one photo (kind and HTTP status are recorded; in mode
`both` the other provider's answer still counts, as in the API).

`raw.json` (harness v2) records: run timestamps, `mode`, a `roboflow` block (model id, API URL,
timeout, the confidence requested) and a `vision` block (provider, model, prompt version,
timeout) — never a key; the label-map version; the settings at the time; and per image the sha256
of the original, the prepared size, and under `providers` the detector's actual JSON body with
its latency and inference id, and the vision model's raw JSON text with its latency, response id
and input/output token counts, or the error. The v1 keys (`provider`, `latency_ms`, …) are kept
as a mirror of the detector's record so older readers still work. `report.json` has sorted keys
and no timestamps of its own (the run's are copied), so the same raw.json always gives the same
bytes.

## Experiment 1 (issue #85): detector vs vision model on identical photos, capped

`manifest.experiment1.json` lists the six labelled stock photos of the first bounded comparison
(labels frozen 29 Nov 2026; mapping rules in `docs/evaluation-audit.md` §B1). The run of
29 Nov 2026 (12 requests, retries 0, commit `64b2d37`) is committed under `experiment1/live/`:
`raw.json` with every response, one `report.<mode>[.shared].json` per mode and view, and
`comparison.md`; the reading is in the audit §C2. The photos themselves stay in the git-ignored
`photos/owner/`. To rescore without any provider call:

```bash
cd backend
uv run python ../evaluation/equipment_recognition/score.py --raw ../evaluation/equipment_recognition/experiment1/live/raw.json --manifest ../evaluation/equipment_recognition/manifest.experiment1.json --mode all --coverage both --out /tmp/exp1-rescore
```

A new run is a separately approved command (the owner's cap was 12 requests):

```bash
cd backend
# 1. plan: request count and cost, nothing sent
uv run python ../evaluation/equipment_recognition/run_live.py --manifest ../evaluation/equipment_recognition/manifest.experiment1.json --provider both --max-requests 12 --estimate
# 2. the one paid run (after the owner approved the estimate against their balances)
uv run python ../evaluation/equipment_recognition/run_live.py --manifest ../evaluation/equipment_recognition/manifest.experiment1.json --provider both --max-requests 12
# 3. offline scoring, both coverage views, as often as needed
uv run python ../evaluation/equipment_recognition/score.py --raw ../evaluation/equipment_recognition/runs/<stamp>/raw.json --manifest ../evaluation/equipment_recognition/manifest.experiment1.json --mode all --coverage both
```

`--max-requests` refuses the run when photos × providers exceeds it; the SDK retry count is
asserted to be 0 and written to `raw.json` with the cap and the git commit. `score.py --coverage
shared` scores both recognisers only on the equipment the detector's 13 classes can name, so the
comparison is on one vocabulary; `full` is what the app can use (76 ids). New per-image metrics:
**valid exercises lost** (feasible with the labels but not with the confirmed TP), **wrongly
unlocked** (by FP), and the **correction burden** (unticks + ticks + questions). The protocol and
the reading rules are in `docs/evaluation-audit.md` §B1; the raw run is git-ignored, the reports
and `comparison.md` next to it are what gets copied into the repository.

## What is measured, and how

Scoring is **image-level set matching per equipment class**. The recorded answers go through the
same code the API uses — `map_detections` for the detector, `vision.map_text` for the vision model,
`combine` for `both` — with the chosen threshold, so what is scored is exactly what the user would
have been shown.

- The suggested set of an image is the equipment of `suggestions`. Duplicate answers for one
  class collapse to one presence. **Unsupported** and **unknown** detector labels, and vision ids
  **outside the vocabulary**, never become suggestions; they are counted.
- **Ambiguous** questions (the detector's `reg curl machine`; in mode `both` a vision/detector
  conflict about one box) are counted as *needs clarification* and scored as **correct if any
  candidate is labelled present**: every present candidate joins the suggested set as a TP (the
  user would pick it). If no candidate is present it is one false suggestion in the micro totals
  (`fp_unattributed_ambiguous`) that cannot be attributed to a per-class row.
- Per image: **TP** = id suggested and labelled present; **FP** = suggested, not labelled;
  **FN** = labelled present, not suggested.
- **Per-class precision / recall** = TP/(TP+FP) and TP/(TP+FN) with the counts shown; `n/a` when
  the denominator is 0, never `0.0`. **Micro** = the same over all images.
- **Class coverage**: labelled images per equipment id, and the supported ids of the mode (14 for
  the detector, the 76-id vocabulary for vision and both) with no labelled photo (*not evaluated*).
- **Negatives**: false suggestions on *pure negatives* (nothing labelled) and on images listing
  `unsupported_present`.
- **Missed** (the FN list); ambiguous / unsupported / unknown counts; answers below threshold;
  vision ids dropped; detector labels superseded by the vision model; suggestions by source.
- **Latency**: nearest-rank p50 and p95 of the recorded `latency_ms` **per provider** and
  **end to end** (their sum per image, since the API calls them one after the other), plus min
  and max.
- **Usage and cost** (vision and both): input/output tokens per photo from the recorded usage,
  priced from `pricing.json` (USD per 1M tokens, dated, copied from the vendors' price pages;
  `n/a` when a model has no recorded price — never guessed). The detector is billed per image in
  Roboflow credits and carries no token price.
- **End-to-end compatibility**: per image and per user level (beginner, intermediate), the number
  of catalog exercises feasible with (a) the labelled equipment, (b) the equipment a user ends up
  with after confirming all **correct** suggestions (TP), and (c) the number **wrongly unlocked**:
  feasible with TP∪FP but not with the labelled set.
- **Threshold sweep** (`--threshold-sweep`): micro precision/recall at 0.1 … 0.9 on the **tune
  split only**. For the detector, thresholds below the confidence it was asked for are flagged
  *not evaluated*; the vision model was asked not to list anything below 0.2, so its sweep below
  that is equally meaningless.
- *Not evaluated* images are listed with the reason (image error, every provider the mode needs
  failed, missing from the run, hash mismatch, unlabelled); they are never silently dropped or
  counted as 0. In mode `both` one surviving provider is enough, and the failure is counted under
  `provider_failures_on_scored_images`.

**This is not mAP.** No box overlap (except the IoU ≥ 0.5 rule inside `combine`, which is part of
the product, not of the scoring), no ranking and no per-class average precision is computed, so
none of these numbers is comparable with the detector page's mAP@50. "Per-class precision and
recall at the image level" is the honest name for what is measured: does the photo lead to the
right equipment being offered?

## Cost, privacy, hygiene

- **Cost.** One `run_live.py --provider both` call sends one vision request and one detector
  request per manifest entry (`--limit` caps it). At `gpt-6-luna` list prices a photo is a
  fraction of a cent (≈2,500 input + 100 output tokens); scoring is free and offline.
- **Privacy.** Photos stay on the machine that runs the harness. During a live run only the
  prepared image is sent — EXIF orientation applied, long side 1024 px, re-encoded JPEG without
  metadata (`app.recognition.service.prepare_image`, the same preparation as the API); OpenAI is
  called with `store: false`. `photos/` and `runs/` are git-ignored (root `.gitignore`, "#50").
  Keys are read from the environment and never printed or written; `raw.json` carries model ids
  and the detector's API URL, not keys.
- **Fixtures.** `fixtures/replay.json` (v1, detector only) and `fixtures/replay.vision.json` (v2,
  both providers) are marked `"status": "replay-synthetic"` and their `$comment` says the answers
  are hand-written; `score.py` prints a banner for them. A real run is marked `"status": "live"`.

## Files

| file | role |
|---|---|
| `README.md` | this document |
| `manifest.example.json` | the labelled-manifest schema with four example entries |
| `manifest.json` | the owner's labelled photos (files in the git-ignored `photos/owner/`) |
| `pricing.json` | USD per 1M tokens per vision model, dated, for the cost per photo |
| `common.py` | manifest schema (pydantic), hashing, JSON encoding, pricing, sys.path setup |
| `run_live.py` | live inference, one or both providers → `runs/<stamp>/raw.json` (v2) |
| `score.py` | offline scoring per mode → `report[.<mode>].json`, `comparison.md`, Markdown |
| `fixtures/replay.json`, `fixtures/manifest.replay.json` | synthetic v1 raw.json (detector only) and labels |
| `fixtures/replay.vision.json`, `fixtures/manifest.replay.vision.json` | synthetic v2 raw.json (both providers, eight designed cases incl. the owner's) and labels |
| `backend/tests/test_recognition_eval.py` | pytest coverage of both scripts (mock transport and a mock vision client, no network) |

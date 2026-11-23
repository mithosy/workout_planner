# Photo-based equipment recognition (issue #50)

A user photographs a machine at a location; the app asks a hosted object-detection model what it
sees, maps the labels to the catalog's equipment identifiers and shows the result as **suggestions
the user confirms, corrects or discards**. Nothing changes on the location until the user confirms
in the sheet and then saves. Manual selection is unchanged and always available; the planner only
ever reads the saved location, so its rules (planner-rules §1) are untouched.

Status (21 Nov 2026): implemented and tested with the provider mocked. **No live call has been made**
(the owner has not provided a Roboflow key) and the live evaluation harness is marked **NOT RUN**
(`evaluation/equipment_recognition/README.md`).

## 1. The model

| | |
|---|---|
| Model | **Gym Equipment** by Trainers Workspace, Roboflow Universe — `gym-equipment-ersfc-ae34r/1` |
| Page | https://universe.roboflow.com/trainers-workspace/gym-equipment-ersfc-ae34r |
| Task / architecture | object detection, RF-DETR large (as shown on the page on 2026-11-21) |
| Licence | CC BY 4.0 (attribution: *Gym Equipment Dataset, Trainers Workspace, Roboflow Universe, 2026*) |
| Training data | 5,158 images, one dataset version, no published description |
| Advertised metrics | mAP@50 97.6 %, precision 96.5 %, recall 93.6 % — **the author's numbers on the author's split; not measured by this project** |
| Classes (13) | `arm curl machine`, `chest fly machine`, `Chest Press machine`, `chinning dipping`, `Lat Pull Down`, `lateral raises machine`, `leg extension`, `leg press`, `reg curl machine` (sic), `Seated Cable Rows`, `seated dip machine`, `shoulder press machine`, `smith machine` |
| Hosting | Roboflow serverless API, `https://serverless.roboflow.com` — hosted inference only; nothing is trained, downloaded or served by this project |

The classes are all gym **machines**. The model has no class for dumbbells, benches, mats, bands,
balls or bars, so a photo can never confirm or deny those: *not detected* never means *not there*.

## 2. Flow

```text
Locations sheet ─ "Identify equipment from photo"
   │  file input (camera on phones); consent line: photo goes to Roboflow; kept in the
   │  location's gallery unless "Keep this photo" is unticked (#62)
   ▼
POST /api/equipment/recognize  (multipart photo; signed-in cookie; ≤ 20/min per client)
   │  validate type/size/pixels → EXIF orientation → downsize to 1024 px → JPEG without metadata
   │  POST https://serverless.roboflow.com/<model>?confidence=0.4   Authorization: Bearer <key>
   │  validate the provider JSON → label_map.v1.json → suggestions / ambiguous / unsupported / unknown
   ▼
Sheet: photo + numbered boxes; pre-ticked suggestions with confidence and "+N exercises";
       one question per ambiguous label; "seen but unlocks nothing" list; notes
   │  user unticks, answers, or cancels   →   "Add N to location" merges into the picked chips
   ▼
Save (ordinary PUT/POST /api/locations) → the planner and the plan form see the saved equipment
```

Boxes are returned in the frame of the image that was sent (oriented and downsized); the sheet
draws them as an SVG overlay scaled to the displayed photo.

## 3. From labels to equipment: the versioned map

`backend/app/recognition/label_map.v1.json` lists **every** model class explicitly. Resolution is a
table lookup (exact, then case-insensitive); nothing is inferred from label text, and a label that
is not in the file is reported as *unknown* and suggests nothing.

| Model label | Kind | Catalog equipment | Why |
|---|---|---|---|
| `Lat Pull Down` | equipment | `lat_pulldown_machine` | seated pulldown station with knee pad |
| `Seated Cable Rows` | equipment | `seated_row_machine` | low-pulley seated row with foot platform |
| `leg press` | equipment | `leg_press_machine` | also the calf press on its platform |
| `leg extension` | equipment | `leg_extension_machine` | |
| `reg curl machine` | **ambiguous** | `leg_curl_machine` *or* `seated_leg_curl_machine` | the model does not separate lying and seated units, which take different exercises; the user is asked |
| `Chest Press machine` | equipment | `chest_press_machine` | flat seated press; incline/decline units stay out |
| `chest fly machine` | equipment | `chest_fly_machine` | pec deck |
| `shoulder press machine` | equipment | `shoulder_press_machine` | |
| `arm curl machine` | equipment | `arm_curl_machine` | incl. the preacher type |
| `seated dip machine` | equipment | `seated_dip_machine` | |
| `chinning dipping` | equipment | `dip_station` **and** `pull_up_bar` | a chin/dip tower or assisted machine gives both |
| `smith machine` | equipment | `smith_machine` | a bar on rails, **not** a barbell |
| `lateral raises machine` | **unsupported** | — | the exercise dataset has no such exercise; it would unlock nothing |

### Why specific machines, and not "cable station" / "machine"

The source dataset labels 148 exercises `cable` or `machine`. Those buckets were deliberately never
imported (#46): a "cable" exercise may need a crossover station, a low pulley, a high pulley with a
rope, or a lat pulldown seat, and a location that has one of them does not have the others. Mapping
*Lat Pull Down* → "cable" would have unlocked all 81 cable exercises for a gym that has one
pulldown seat. Instead #50 adds **13 specific machine identifiers** to the `Equipment` enum, one
per thing the detector can actually see, and imports only the source exercises that are performed
on exactly that machine — **41 exercises, each reviewed by hand** against its instructions
(`data/sample/annotations.v1.json`, status `reviewed`), **49 since #53** added the eight marked †:

| Equipment | Imported exercises |
|---|---|
| `lat_pulldown_machine` | Wide-Grip Lat Pulldown, Close-Grip Front Lat Pulldown, Underhand Cable Pulldowns, V-Bar Pulldown, One Arm Lat Pulldown, Straight-Arm Pulldown †, Wide-Grip Pulldown Behind The Neck † |
| `seated_row_machine` | Seated Cable Rows, Seated One-arm Cable Pulley Rows, Cable Rope Rear-Delt Rows †, Low Cable Triceps Extension †, Low Pulley Row To Neck † |
| `leg_press_machine` | Leg Press, Narrow Stance Leg Press, Calf Press On The Leg Press Machine |
| `leg_extension_machine` | Leg Extensions, Single-Leg Leg Extension |
| `leg_curl_machine` | Lying Leg Curls |
| `seated_leg_curl_machine` | Seated Leg Curl |
| `chest_press_machine` | Leverage Chest Press, Machine Bench Press |
| `chest_fly_machine` | Butterfly |
| `shoulder_press_machine` | Leverage Shoulder Press, Machine Shoulder (Military) Press |
| `arm_curl_machine` | Machine Bicep Curl, Machine Preacher Curls |
| `seated_dip_machine` | Dip Machine |
| `dip_station` | Dips – Triceps Version, Dips – Chest Version, Parallel Bar Dip, Knee/Hip Raise On Parallel Bars † |
| `smith_machine` (+ `bench` where the text places a bench under the bar) | Smith Machine Squat, Bench Press, Incline Bench Press, Close-Grip Bench Press, Decline Press, Decline Smith Press, Upright Row, One-Arm Upright Row, Bent Over Row, Stiff-Legged Deadlift, Behind the Back Shrug, Overhead Shoulder Press, Hip Raise, Pistol Squat, Smith Single-Leg Split Squat, Smith Incline Shoulder Raise, Lunge Sprint †, Smith Machine Calf Raise † (+ `weight_plate` under the toes) |

**#53 (22 Nov 2026)** reviewed the rest of the `cable`/`machine` bucket by hand and gave the model
two cable items and fifteen more machines, none of which the photo model has a class for (so the
label map is unchanged): `cable_station` — one adjustable pulley column with its handles, rope and
straight bar (46 exercises: pushdowns, curls, crunches, face pull, pull-through, wood chops …) —
and `cable_crossover_station` — two facing columns (15: crossovers, cable presses and deadlifts,
high curls, the two-pulley pulldown; the Locations sheet asks to tick the cable station too, since
a crossover is also one); `hack_squat_machine`, `standing_calf_raise_machine`,
`seated_calf_raise_machine`, `ab_crunch_machine`, `triceps_extension_machine`,
`incline_chest_press_machine`, `decline_chest_press_machine`, `high_row_machine`,
`lever_row_machine`, `t_bar_row_machine`, `rear_delt_fly_machine`, `standing_leg_curl_machine`,
`leverage_shrug_machine`, `glute_ham_developer`, `back_extension_bench` (one or two exercises each;
the list is `docs/catalog-audit.md` §9). Behind-the-neck pulldowns, rope attachments on the row
station and the standing leg curl, incline/decline press and reverse pec deck — left out in #50 as
"different machines" — are in now as *their own* machines or with the attachment counted as part
of the station.

Still flagged after #53 (17 `cable`/`machine` entries): three seated cable press machines whose
text never names the machine (Cable Chest Press, Incline Cable Chest Press, Seated Cable Shoulder
Press), the Chair Squat (a Smith squat that never says Smith), the Calf Press (an unnamed seated
press), three ankle-cuff exercises (Cable Reverse Crunch, One-Legged Cable Kickback, Cable Hip
Adduction), the Bosu-ball crunch, the elevated row (a platform on the seat), the hip abductor and
adductor machines (no movement pattern in the model), the lying squat machine and the reverse
hyperextension (rare), and the three Smith entries #50 left out (leg press, hang power clean,
reverse calf raises on a platform). Each carries its reason in `annotations.v1.json`.

The importer enforces the rule mechanically: a `cable`/`machine` source entry is imported only when
its annotation is `reviewed`, requires **exactly one** machine identifier, and the entry's title or
instructions name that machine (`MACHINE_ITEMS` in `backend/app/catalog/annotate.py`). Support items
(`bench`, `mat`) are added as the text demands, so "Smith Machine Bench Press" requires both a Smith
machine and a bench; since #53 a reviewed-only implement the text names (a plate under the toes, a
stability ball under the back) may join the one machine. The planner filter, the shared validator, `/api/exercises`, the Locations
sheet's live counts (`frontend/lib/equipment.ts`) and the independent evaluation validator all read
the same requirement lists, so confirming one machine unlocks exactly its exercises
(`backend/tests/test_recognition.py::test_confirming_one_machine_unlocks_only_its_reviewed_exercises`).

## 4. Confidence threshold (provisional)

`AWP_RECOGNITION_CONFIDENCE` (default **0.4**) is passed to the provider and applied again locally.
It is the provider's default, **not tuned on this app's photos**: the live harness records
predictions at 0.05 so the threshold can be swept offline on a `tune` split before the `eval`
split is scored. High confidence never skips confirmation; the user always ticks.

## 5. Privacy, cost, limits

- The key lives only in the backend environment (`AWP_ROBOFLOW_API_KEY` or `ROBOFLOW_API_KEY`); it
  is sent in the `Authorization` header, never in a URL, never logged, never returned.
- The photo is re-encoded before upload: orientation applied, long side ≤ 1024 px, JPEG quality 85,
  **no EXIF** (no GPS, device or timestamp metadata leaves the server). The recognition endpoint
  itself writes nothing to disk or the database and never logs image bytes. Since #62 the sheet
  keeps the photo in the location's gallery by default: when the user saves the location the
  frontend uploads the same file to `POST /api/locations/{id}/photos`, which stores the
  re-encoded 1024 px JPEG and a 256 px thumbnail (never the original) with the recognised items
  as caption and the detection boxes for the viewer. Unticking "Keep this photo", or cancelling,
  stores nothing.
- The endpoint needs the signed-in cookie, allows 20 photos per minute per client address, refuses
  files over `AWP_RECOGNITION_MAX_UPLOAD_MB` (default 10) or over 50 million pixels, and accepts
  JPEG, PNG and WebP (HEIC is not decoded; phones convert when picking from the camera roll).
- Timeout `AWP_ROBOFLOW_TIMEOUT_SECONDS` (default 20); no retries. Provider errors become plain
  messages (502/503/504) that always end with "you can still pick the equipment by hand".
- **Cost.** Roboflow bills hosted inference per image in credits (0.125–0.3125 credits per 1,000
  images for object-detection sizes listed on its pricing page; the exact rate for this model's
  architecture is not shown). Failed requests with status 402/408/409/423/429/5xx are not billed;
  401/403/404 are. Every live call spends the owner's credits; CI and tests make none.
- The UI states before upload that the photo is sent to Roboflow and, with the tick on, kept in
  this location's gallery on this server (deletable from the viewer at any time).

## 6. Configuration

```bash
# backend/.env
AWP_ROBOFLOW_API_KEY=            # from app.roboflow.com → settings → API keys (private key)
AWP_ROBOFLOW_MODEL_ID=gym-equipment-ersfc-ae34r/1
AWP_ROBOFLOW_API_URL=https://serverless.roboflow.com
AWP_ROBOFLOW_TIMEOUT_SECONDS=20
AWP_RECOGNITION_CONFIDENCE=0.4   # provisional
AWP_RECOGNITION_MAX_UPLOAD_MB=10
AWP_RECOGNITION_RATE_LIMIT_PER_MINUTE=20
```

Without a key, `GET /api/equipment/recognition` reports `configured: false`, the sheet's button is
disabled with a note, and `POST /api/equipment/recognize` answers 503.

### Dependency choice

The Universe page's snippet uses the official `inference-sdk`. Its wire format (checked against the
endpoint's OpenAPI description) is one `POST {api_url}/{project}/{version}?confidence=…` with the
image as a base64 body and `Authorization: Bearer`. The project speaks that format directly with
`httpx` (locked) rather than adding `inference-sdk`, which pulls OpenCV, NumPy and `supervision`
(hundreds of megabytes) for a single HTTP call on a small Render instance. The request shape is
pinned by `backend/tests/test_recognition.py::test_client_sends_the_documented_request_and_parses_the_response`,
so a wire-format change would fail the suite.

## 7. Tests

- `backend/tests/test_recognition.py` (44 tests, provider mocked): the label map covers every
  class; duplicates merge; low-confidence, unknown, ambiguous and unsupported labels; the request
  wire format; provider 401/403/429/5xx, malformed bodies, timeouts and network errors; image
  type/size/pixel/decodability checks before any provider call; auth (401), own rate limit (429),
  no key (503); the API happy path; confirmation merges without duplicates or removals and the
  planner uses the result; the **regression**: confirming a lat pulldown unlocks exactly the five
  pulldowns, a Smith machine unlocks no barbell lift, the two leg curl machines unlock different
  exercises.
- `backend/tests/test_recognition_eval.py` (9 tests): the live harness on its synthetic replay.
- `frontend/e2e/photo-recognition.spec.ts` (Playwright, desktop and mobile): upload → mocked
  recognition → uncheck a wrong suggestion, answer the leg-curl question → add → save → the plan
  form's exercise list contains the pulldowns and the seated leg curl and no lying leg curl, Smith
  or cable-row exercise; cancellation leaves the picks unchanged; a provider timeout is explained
  and manual entry still works; without a key the button is disabled.

## 8. Live evaluation

`evaluation/equipment_recognition/` holds the harness (manifest format, `run_live.py`,
`score.py`, a synthetic replay fixture) and its README defines the matching rule (image-level
presence per equipment class; duplicates collapse; **not mAP**), the metrics (per-class precision
and recall with denominators, false suggestions on unsupported-only photos, misses, latency median
and p95, end-to-end exercises unlocked after confirmation) and the tune/eval split by physical
machine. **NOT RUN**: no key and no labelled photos were available. Numbers printed from the replay
fixture describe the harness only.

## 9. Known limitations

- Thirteen machine classes; everything else at a gym is invisible to the model — including the
  cable stations and the fifteen machines #53 added, which the user ticks by hand.
- The label `reg curl machine` is the dataset's own spelling; the ambiguity it carries is real.
- One photo, one request: a panorama of a whole gym may miss machines; the UI suggests closer shots.
- The threshold is untuned; the advertised metrics are unverified for real-world phone photos.
- A detection is a suggestion about *presence*; it says nothing about whether the machine works or
  is free, and a confirmed machine only unlocks the reviewed exercises listed above.
- Baseline-v2 evaluation files for the expanded catalog were regenerated in #50 (only
  `catalog_size` 511 → 552 and the `eligible_share` ratios changed) and again in #53 (747; the
  version-3 scenario set reaches the cable stations and the new machines, `docs/evaluation.md`).

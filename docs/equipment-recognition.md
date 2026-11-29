# Photo-based equipment recognition (issues #50, #77)

A user photographs the equipment at a location; the app asks a recogniser what it sees, maps the
answer to the catalog's equipment identifiers and shows the result as **suggestions the user
confirms, corrects or discards**. Nothing changes on the location until the user confirms in the
sheet and then saves. Manual selection is unchanged and always available; the planner only ever
reads the saved location, so its rules (planner-rules §1) are untouched.

Two recognisers exist behind the same endpoint, chosen by `AWP_RECOGNITION_PROVIDER`:

| mode | what answers | vocabulary | since |
|---|---|---|---|
| `vision` (default when an AI key exists) | the configured AI provider's vision model (OpenAI `gpt-6-luna` on the live server; Claude works the same way) looking at the photo with the app's own list of equipment | all **76** catalog equipment ids | #77 |
| `roboflow` | the Roboflow Universe detector `gym-equipment-ersfc-ae34r/1` through its versioned label map | 13 machine classes → 14 ids | #50 |
| `both` | the vision model first, the detector merged in (§4) | union | #77 |

Status (25 Nov 2026): #77 is implemented and tested with both SDKs faked. **The vision arm has
not been called live from this repository** (no AI key was available in the development
environment; the live server has one). The detector arm was run live on the owner's one kept
gym photo and reproduces the failure that motivated #77 (§8).

## 1. Why a vision model (the owner's gym test)

On 25 Nov 2026 the owner photographed a plate-loaded chest press and a seated biceps curl machine
at their gym. The detector labelled both **"lateral raises machine"** at 41–56 %, a label the map
lists as *unsupported*, so the sheet suggested nothing, although both machines are catalog items
(`chest_press_machine`, `arm_curl_machine`). The detector knows thirteen classes from one training
set and is confidently wrong on machines that look different from its examples. Re-run on the
kept photo (`evaluation/equipment_recognition/runs/`, §8) the detector's top answer is again
"lateral raises machine" at 40 %, with "arm curl machine" at 9 %.

Three fixes were offered: a manual correction UI, corrections as labelled data for retraining,
or a vision-capable language model constrained to the app's vocabulary. The owner chose the
third and explicitly does not want to correct or label by hand. A vision model has seen every
kind of gym machine, answers in words, and can be told the exact list of words it may use.

## 2. The vision recogniser

`backend/app/recognition/vision.py`, vocabulary in `vocabulary.py`.

**Vocabulary.** Every `Equipment` id except the implicit `bodyweight`: the label the app shows
and a one-line description where the name alone could be read two ways, e.g.
`cable_station: Cable station (one adjustable pulley) — ONE adjustable pulley column…` versus
`cable_crossover_station: … — TWO pulley columns facing each other`, `leg_curl_machine` (lying)
versus `seated_leg_curl_machine`, `barbell` (a free bar, "not a Smith bar") versus
`smith_machine`. The list is enforced to match the enum at import time; the frontend labels
(`frontend/lib/equipment.ts`) are the same words.

**Prompt** (`PROMPT_VERSION = v1`). System: identify gym equipment in one photo for a
workout-planning app; answer only with ids from the closed vocabulary; never invent an id, never
brand or model names; one entry per kind of equipment that is clearly visible and usable
(several items per photo are expected: a bench next to a press, dumbbells in a rack, an
identifiable machine in the background); prefer the most specific id, list two ids with their
probabilities when both could fit; confidence is the model's own probability, nothing below 0.2;
an optional box as fractions of the image (top-left origin) or null; a note of at most twelve
words with the visual cue; empty list and `none_visible: true` when nothing applies; do not
describe people. User turn: the image, then the vocabulary (76 lines) and "Return JSON matching
the schema". About 1,500 prompt tokens plus the image.

**Output schema** (strict JSON, the same for both SDKs):

```json
{"items": [{"equipment_id": "arm_curl_machine", "confidence": 0.92,
            "box": {"x": 0.25, "y": 0.1, "width": 0.55, "height": 0.8} | null,
            "note": "seated curl pad, weight stack"}],
 "none_visible": false}
```

**SDK calls.** Claude: `messages.create` with an `image` content block (base64 JPEG) and
`output_config.format = json_schema`, effort low. OpenAI: `responses.create` with an
`input_image` data URL and `text.format = json_schema` in strict mode (the schema passed through
the same `strict_schema` helper the reranker uses), reasoning effort low, `store: false`. The key
is handed to the SDK client once (`max_retries=0`, timeout
`AWP_RECOGNITION_VISION_TIMEOUT_SECONDS`, default 30 s) and never logged, stored or echoed; the
image bytes are never logged either.

**Parsing is strict.** The answer must validate against the shape above or the request fails
with the same `malformed` error the detector path uses (502, "You can still pick the equipment
by hand"). Then, in `map_output`:

- an `equipment_id` that is not in the vocabulary is **dropped and counted**
  (`dropped_unknown_ids`; the response notes "N answer(s) outside the app's equipment list were
  ignored"). Nothing is matched by text;
- confidence is clamped to 0..1 and filtered by `AWP_RECOGNITION_CONFIDENCE` (0.4, the same
  threshold as the detector; `below_threshold` counts what was hidden);
- a box is converted from fractions to the centre-based pixel frame of the prepared image (the
  frame the Roboflow path and the sheet already use) and clamped; a degenerate box becomes null,
  and an item without a box is still a suggestion (the sheet draws boxes only where they exist);
- the same id twice (two benches) is one suggestion with the best confidence and both boxes;
- the model's note travels with the suggestion (≤ 120 characters) so the user sees the cue.

Timeouts, HTTP errors, connection errors and refusals map to the existing error kinds
(`timeout` → 504, `rate_limited` → 503, everything else → 502), one call, no retries.

## 3. Flow

```text
Locations sheet ─ "Identify equipment from photo"
   │  file input (camera on phones); consent line names the parties the photo goes to
   ▼
POST /api/equipment/recognize  (multipart photo; signed-in cookie; ≤ 20/min per client)
   │  validate type/size/pixels → EXIF orientation → downsize to 1024 px → JPEG without metadata
   │  mode = resolve_recognition_mode(AWP_RECOGNITION_PROVIDER, AI key?, Roboflow key?)
   │  vision: image + vocabulary → strict JSON → map_output
   │  roboflow: POST serverless.roboflow.com/<model>?confidence=0.4 → label_map.v1.json
   │  both: combine(vision, roboflow)           (§4)
   ▼
Sheet: photo + numbered boxes where present; pre-ticked suggestions with confidence, note,
       source ("detector only" in mode both) and "+N exercises"; one question per ambiguity;
       "seen but unlocks nothing" list; notes naming the provider(s) and model(s)
   │  user unticks, answers, or cancels   →   "Add N to location" merges into the picked chips
   ▼
Save (ordinary PUT/POST /api/locations) → the planner and the plan form see the saved equipment
```

`GET /api/equipment/recognition` reports `configured`, `mode`, the primary `provider` and
`model_id`, and a `vision` / `roboflow` block for each provider that has a key (vendor, model,
prompt version, vocabulary size; detector model, licence, map version, classes), plus the
`privacy_note` the sheet shows, which names exactly the parties of the mode: "The photo is sent
to OpenAI (vision model gpt-6-luna) and Roboflow (hosted inference, model …) to recognise gym
equipment. …". The response of `POST …/recognize` carries `mode`, the primary `provider`, and
`providers`: one entry per call with latency, response id, the vision model's input and output
tokens, and `failed` when that provider did not answer.

## 4. Mode `both`: merging the two answers

`backend/app/recognition/combine.py`, pure, boxes compared in the prepared image's pixel frame.

1. Vision suggestions come first and keep their detection ids.
2. A detector label that maps to an item the vision model also named merges into that suggestion
   (source `both`, every box referenced, best confidence).
3. A detector label that maps to an item the vision model did **not** name:
   - when its box covers a vision box (IoU ≥ 0.5) of a *different* item, the two disagree about
     the same spot: one **ambiguity question** with both candidates ("The vision model sees a
     chest fly (pec deck) machine here and the detector a chest press machine. Which is it?"), and
     the vision suggestion for that box is withdrawn until the user answers;
   - otherwise it is appended after the vision suggestions as a **detector-only** suggestion,
     marked as such in the sheet.
4. A detector ambiguity (`reg curl machine` → lying or seated leg curl) is resolved when the
   vision model named one of its candidates; otherwise the question stays.
5. Detector **unsupported** or **unknown** labels whose box lies under a vision box are dropped
   and counted (`superseded`): the vision model explained that spot. This is exactly the owner's
   case — "lateral raises machine" over a biceps curl machine disappears. Elsewhere they are
   listed as before under "seen, but unlocks nothing".

When one of the two providers fails the other's answer is returned with a note ("The vision model
did not answer (…); only the detector's results are shown"); only when both fail does the request
fail. In every mode the safeguards of #50 hold: suggestions are pre-ticked but confirmed by the
user, nothing changes until Save, and a missing suggestion never means the item is absent.

## 5. From detector labels to equipment: the versioned map (#50, unchanged)

`backend/app/recognition/label_map.v1.json` lists **every** detector class explicitly. Resolution
is a table lookup (exact, then case-insensitive); nothing is inferred from label text, and a
label that is not in the file is reported as *unknown* and suggests nothing.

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

The detector itself: **Gym Equipment** by Trainers Workspace, Roboflow Universe
(`gym-equipment-ersfc-ae34r/1`, RF-DETR large, CC BY 4.0, 5,158 training images, advertised
mAP@50 97.6 % on the author's own split — not measured by this project), hosted inference only
at `https://serverless.roboflow.com`, one `POST` per photo over locked `httpx` (the official
`inference-sdk` pulls OpenCV, NumPy and supervision for one HTTP call); the wire format is pinned
by `backend/tests/test_recognition.py::test_client_sends_the_documented_request_and_parses_the_response`.

### Why specific machines, and not "cable station" / "machine"

The source dataset labels 148 exercises `cable` or `machine`. Those buckets were deliberately never
imported (#46): a "cable" exercise may need a crossover station, a low pulley, a high pulley with a
rope, or a lat pulldown seat, and a location that has one of them does not have the others.
Instead #50 added thirteen specific machine identifiers with 41 hand-reviewed exercises, #53 two
cable items and fifteen more machines, #54 the cardio machines (`docs/catalog-audit.md` §9). The
importer enforces the rule mechanically (`MACHINE_ITEMS` in `backend/app/catalog/annotate.py`),
and the planner filter, the shared validator, `/api/exercises`, the Locations sheet's live counts
and the evaluation validator read the same requirement lists, so confirming one machine unlocks
exactly its exercises. The vision vocabulary is that same enum, which is why its answers map
straight onto catalog items without a second table: `chest_press_machine` unlocks Leverage Chest
Press and Machine Bench Press, `arm_curl_machine` unlocks Machine Bicep Curl and Machine Preacher
Curls, and nothing else
(`backend/tests/test_recognition_vision.py::test_recognised_chest_press_and_arm_curl_unlock_only_their_exercises`).

## 6. Confidence threshold, privacy, cost, limits

**Threshold.** `AWP_RECOGNITION_CONFIDENCE` (default **0.4**) applies to both recognisers; for
the detector it is also passed to the provider. It is the detector's default, **not tuned on this
app's photos**: the live harness records the detector at 0.05 and the vision model's full answer,
so the threshold can be swept offline on a `tune` split. High confidence never skips confirmation.

**Privacy.**
- Keys live only in the backend environment (`AWP_AI_API_KEY` for the vision model,
  `AWP_ROBOFLOW_API_KEY` for the detector); they are handed to the SDK / sent in a header, never
  in a URL, never logged, never returned.
- The photo is re-encoded before upload: orientation applied, long side ≤ 1024 px, JPEG quality
  85, **no EXIF** (no GPS, device or timestamp metadata leaves the server). OpenAI is called with
  `store: false`. The endpoint writes nothing to disk or the database and never logs image bytes.
  Since #62 the sheet keeps the photo in the location's gallery by default (the re-encoded 1024 px
  JPEG, a 256 px thumbnail, the recognised items as caption and the boxes that exist); unticking
  "Keep this photo", or cancelling, stores nothing.
- The UI states before upload exactly who receives the photo ("sent to OpenAI (vision model
  gpt-6-luna) and, if configured, Roboflow"), from the server's `privacy_note`.
- The endpoint needs the signed-in cookie, allows 20 photos per minute per client address,
  refuses files over `AWP_RECOGNITION_MAX_UPLOAD_MB` (default 10) or 50 million pixels, accepts
  JPEG, PNG and WebP.

**Cost per photo.** The vision call is billed by tokens: the prompt (~1,500 tokens of
vocabulary and instructions) plus the image (a 1024 px JPEG is roughly 800–1,100 input tokens
on both vendors' published image-token rules) plus a short answer (50–150 output tokens). The
evaluation harness records the actual usage per photo and prices it from
`evaluation/equipment_recognition/pricing.json` (USD per 1M tokens, dated: `gpt-6-luna` $0.10 in /
$0.50 out as mirrored by price aggregators on 2026-11-25, `claude-sonnet-5-5` $2 / $10,
`claude-opus-5-5` $4 / $20, `claude-haiku-5-5` $0.10 / $0.50). At those prices one photo costs
about **$0.0003 with `gpt-6-luna`** (≈2,500 input + 100 output tokens), about $0.006 with Claude
Sonnet 5.5 and about $0.011 with Claude Opus 5.5 — the measured figure replaces these estimates
once a live run exists (§8). The detector is billed per image in Roboflow credits as before.
Failed calls are not retried; tests and CI call neither provider.

**Timeouts.** Vision `AWP_RECOGNITION_VISION_TIMEOUT_SECONDS` (default 30; a vision answer took
about 2–4 s in the vendors' documented ranges, more under load), detector
`AWP_ROBOFLOW_TIMEOUT_SECONDS` (default 20); in mode `both` the calls run one after the other.

## 7. Configuration

```bash
# backend/.env
AWP_AI_PROVIDER=openai                    # or claude; the same provider powers hybrid reranking
AWP_AI_API_KEY=                           # the vision model's key (never committed)
AWP_AI_MODEL=gpt-6-luna                   # the vision model unless AWP_RECOGNITION_VISION_MODEL is set
# AWP_RECOGNITION_PROVIDER=               # vision | roboflow | both; unset = vision when an AI key exists
# AWP_RECOGNITION_VISION_MODEL=
# AWP_RECOGNITION_VISION_TIMEOUT_SECONDS=30
AWP_ROBOFLOW_API_KEY=                     # only for roboflow / both
AWP_ROBOFLOW_MODEL_ID=gym-equipment-ersfc-ae34r/1
# AWP_RECOGNITION_CONFIDENCE=0.4          # provisional
# AWP_RECOGNITION_MAX_UPLOAD_MB=10
# AWP_RECOGNITION_RATE_LIMIT_PER_MINUTE=20
```

Resolution (`app.config.resolve_recognition_mode`): a chosen provider without its key is skipped,
so `both` with one key behaves like that one, `vision` without an AI key means recognition is
off, and with no setting the vision model wins whenever an AI key exists. Without any key
`GET /api/equipment/recognition` reports `configured: false`, the sheet's button is disabled with
a note, and `POST /api/equipment/recognize` answers 503 ("no AI or Roboflow key").

**Live server.** `/opt/anywhere/.env` already holds the OpenAI key for hybrid reranking, so the
first deploy after #77 switches "Identify equipment from photo" to the vision model with no
change to the file. To keep the detector alongside, add `AWP_RECOGNITION_PROVIDER=both`; to keep
the old behaviour, `roboflow`; then `docker compose up -d backend` (`docs/deployment.md` §3).

## 8. Evaluation

`evaluation/equipment_recognition/` (its README has the rules): one labelled manifest, one paid
`run_live.py --provider both` that records the detector's JSON body and the vision model's JSON
text, tokens and latency per photo, and an offline `score.py --mode all` that scores **roboflow,
vision and both from the same bytes** through the exact API code paths (`map_detections`,
`vision.map_text`, `combine`). Reported per mode: per-item precision and recall with
denominators, false suggestions on negatives, misses, latency p50/p95 per provider and end to
end, token usage and cost per photo, and the end-to-end exercises unlocked after confirmation.

| arm | status (25 and 29 Nov 2026) |
|---|---|
| harness on the synthetic v2 replay (`fixtures/replay.vision.json`, 8 designed cases) | detector 3 TP / 1 FP / 5 FN, vision 7 / 1 / 0 (one image timed out), both 8 / 1 / 0 — harness check only, says nothing about any model |
| **detector, live**, the owner's kept photo (`photos/owner/gym_photo_01.jpg`, a biceps curl machine) | 0 TP / 0 FP / **1 FN**; top prediction "lateral raises machine" 0.401 (unsupported → nothing suggested), "arm curl machine" at 0.095; 6.2 s |
| **vision, live**, six labelled stock photos (issue #85, 29 Nov 2026) | full vocabulary 11 TP / 2 FP / 3 FN (precision 0.846, recall 0.786 over 14 labelled ids); on the detector's 14 classes 2 / 0 / 0; 0 false suggestions on the living-room negative; 0.00031 USD per photo with `gpt-6-luna`; `docs/evaluation-audit.md` §C2 |
| **detector, live**, the same six photos | full 1 / 2 / 13; shared 1 / 2 / 1 (missed the leg extension at 0.11, two false machine labels above 0.4 on photos without its classes) |
| **both, live** (the app's merge), the same six photos | 11 / 3 / 3; the detector adds one correct and one wrong ambiguity question to the vision result |

The second gym photo (the plate-loaded chest press) was not kept in the gallery and is therefore
not in the manifest; the README says how to add photos.

## 9. Tests

- `backend/tests/test_recognition_vision.py` (46 tests, both SDK clients faked, the detector
  transport mocked): the vocabulary covers every item with unique labels; the prompt and schema;
  mapping of several items per photo, unknown ids dropped and counted, confidence clamped and
  filtered, duplicates merged, boxes converted or absent; every malformed answer is a
  `malformed` error; the Claude and OpenAI request shapes (image block / `input_image`, schema,
  `store: false`) and every failure kind (timeout, 401/403/429/5xx, connection, refusal, empty);
  settings resolution; `GET /api/equipment/recognition` per mode and the privacy note naming the
  parties; the API happy path, nothing visible, every failure → 502/503/504 with "by hand",
  no key → 503, explicit mode narrowing; nothing sensitive logged; the merge (supersede, agree,
  conflict → question, resolved ambiguity, no boxes, one side only) and the API in mode `both`
  including one provider failing; the regression that a recognised chest press or arm curl
  machine unlocks only its own exercises.
- `backend/tests/test_recognition.py` (the #50 suite, detector path unchanged) and
  `test_recognition_eval.py` (harness v1 and v2, scoring per mode, cost, run_live recording both
  providers and refusing the vision arm without a key).
- `frontend/e2e/photo-recognition.spec.ts` (Playwright, desktop and mobile) with the mocked
  response in mode `both`: a vision item without a box draws no rectangle, the privacy line
  names OpenAI and Roboflow, the rest of the journey (correct, answer, add, save, compatible
  exercises) as before.

## 10. Known limitations

- The vision model sees a photo, not a brand catalogue: it cannot tell what a machine is *for*
  from a nameplate it cannot read, and it **can confuse similar selectorised machines** (chest
  press vs. incline press, lying vs. seated leg curl, lever row vs. high row) — which is why it may
  list two ids with probabilities and why the user still ticks.
- One photo, one request: a panorama of a whole gym yields a long list with lower confidence;
  closer shots work better. Items without a box cannot be pointed at on the photo.
- The threshold is shared with the detector and untuned for the vision model's self-reported
  probabilities, which are not calibrated; the harness's threshold sweep is the tool for that.
- The vision arm has no live measurement yet (§8); the cost per photo is estimated from the
  vendors' token rules until a run records real usage.
- In mode `both` the IoU rule needs boxes on both sides; an unplaced vision item never
  supersedes or conflicts with a detector label.
- A suggestion is about *presence*; it says nothing about whether the machine works or is free,
  and a confirmed item only unlocks the reviewed exercises that need it.

# Catalog audit — the full free-exercise-db dataset (issue #46)

Audit of `yuhonas/free-exercise-db` at the pinned commit `f00c92c7dcf1216a928a52c3706c7ce8e2f71ed5`
(`dist/exercises.json`, SHA-256 `5bb747e3…40bf`, identical to `provenance.source_sha256`), run on
21 Nov 2026 before the catalog was widened from 95 to every suitable exercise. Photo availability
was checked against the repository tree at that commit, not only against the `images` field.
Every number below is recomputed by `backend/app/catalog/annotate.py` from the source; nothing is
carried over from earlier estimates.

## 1. The dataset

876 exercises. Fields per entry: `id`, `name`, `force`, `level`, `mechanic`, `equipment`,
`primaryMuscles`, `secondaryMuscles`, `instructions`, `category`, `images`.

### Equipment (source value → entries → imported after this audit)

| Source `equipment` | Source entries | Imported |
|---|---|---|
| `barbell` | 170 | 114 |
| `dumbbell` | 123 | 122 |
| `other` | 122 | 14 |
| `body only` | 111 | 87 |
| `cable` | 81 | 0 |
| `null` (missing) | 77 | 67 |
| `machine` | 67 | 0 |
| `kettlebells` | 56 | 52 |
| `bands` | 20 | 18 |
| `medicine ball` | 17 | 7 |
| `exercise ball` | 12 | 11 |
| `foam roll` | 11 | 11 |
| `e-z curl bar` | 9 | 8 |

The 77 `null` entries are stretches (62), plyometric drills (8), bodyweight strength moves (6) and
one cardio entry; the upstream README says the field is incomplete. They are treated as body only
(rule `null_equipment_as_bodyweight`), with the text scanned for implements like every other entry.

### Difficulty (`level`)

| Level | Source entries | Imported |
|---|---|---|
| beginner | 525 | 315 |
| intermediate | 294 | 168 |
| expert | 57 | 28 |

Levels are copied verbatim and never re-graded. Expert entries are imported but the planner never
prescribes them (planner-rules §1); they exist so the "beginner never receives expert" rule has
something to refuse.

### Category

| Category | Source entries | Imported |
|---|---|---|
| strength | 584 | 365 |
| stretching | 123 | 92 |
| plyometrics | 61 | 30 |
| powerlifting | 38 | 24 |
| olympic weightlifting | 35 | 0 |
| strongman | 21 | 0 |
| cardio | 14 | 0 |

`force`: push 371, pull 371, static 104, null 30. `mechanic`: compound 491, isolation 298, null 87.
The planner reads both (static → timed hold; compound → 4 s per repetition) and treats null as
compound, as before.

### Instruction completeness

| | Entries |
|---|---|
| No instruction steps at all | 5 — `Iron_Cross`, `One-Arm_Kettlebell_Swings`, `Push_Press`, `Side_Bridge`, `Side_Jackknife` |
| A blank step among real ones | 2 — `Barbell_Squat_To_A_Bench`, `Clean` (the blank step is dropped at import; the rest is verbatim) |
| Steps per entry | median 4, range 1–24 |

### Photo availability (two frames per exercise)

873 entries list two images and both files exist in the repository tree at the pinned commit; 3
have none: `Kettlebell_Halo`, `Kettlebell_Halo_With_Overhead_Extension`,
`Kettlebell_Overhead_Triceps_Extension`. No entry has exactly one frame. The `images` field and the
tree agree for every entry.

## 2. How many exercises the previous location model supported

The location model before this issue knew bodyweight, dumbbells, bench and mat.

| Count | Criteria |
|---|---|
| 311 | source `equipment` is `body only`, `dumbbell` or null, nothing else checked |
| 308 | … and the entry has instructions and both photos |
| **275** | … and the annotation rules of §4 can state its complete requirements inside that model and give it a pattern and tags without ambiguity (`reviewed` or `auto`), i.e. what that model could really import |
| 95 | what it had actually imported (#2: 57 hand-picked; #44: 38 kettlebell, barbell and band entries, which already stepped outside the four-item model) |

**The earlier figure of 441 "usable" exercises is not reproducible from the data.** 876 minus the
347 entries whose equipment is `machine`, `cable`, `other` or null gives 529; no further criterion
we could state turns that into 441. Under the criteria of §3 the suitable set is **511** imported
plus **21** that need a human decision (§5), out of 876.

## 3. Criteria for "suitable"

An exercise is imported when all of the following hold. Everything else is `flagged` in
`data/sample/annotations.v1.json` with the reasons listed, and flagged entries are never imported.

1. **Data complete:** at least one non-blank instruction step and both photos at the pinned commit.
2. **Equipment can be stated** in the model (§4): the source value maps to an item, or the text
   names a known implement; nothing the model lacks is required (cable station, machine, Smith
   machine, dip station, plyo box, sled, tyres, chains, ropes, straps or rings, weight plates on
   their own, landmine, T-bar, trap bar, ab roller, balance board, neck harness, glute-ham bench,
   bicycle, skates, treadmill). A "machine" or "cable" is many different machines, so those two
   source values stay out by decision (as in #44).
3. **No partner:** 32 entries need a second person.
4. **In scope for the planner:** `olympic weightlifting` (35, technical lifts that need coaching)
   and `cardio` (14 modalities such as bicycling, skating, trail running) are out; `strength`,
   `powerlifting`, `plyometrics` and `stretching` are in. Neck-resistance exercises (8) have no
   movement pattern in the model and stay out.
5. **Unambiguous annotation:** exactly one movement pattern rule fires (or a muscle fallback for
   abdominals, calves, arms, chest, traps) and no restriction-tag rule needs a judgement call.

## 4. Equipment model after this issue

`Equipment`: `bodyweight` (implicit), `dumbbells`, `bench`, `mat`, `kettlebells`, `barbell`,
`bands`, and new in #46 **`pull_up_bar`, `medicine_ball`, `exercise_ball`, `ez_curl_bar`,
`foam_roller`** — items a home or basic gym has and that the source names often enough to matter.
Each exercise carries its **complete** requirement list; the rules that fill it:

| Rule | What it does |
|---|---|
| `source:<item>` | the source's `equipment` value maps onto an item (`dumbbell` → `dumbbells`, …) |
| `text:<item>` | for `other`, null and `body only` sources: a known implement named in the text (`pull-up bar`, `kettlebell`, `stability ball`, …) is required; an unknown one flags the entry |
| `title:<item>` | a weight named in the **title** of a body-only entry is required (`Crunch - Legs On Exercise Ball`); one named only in the text ("you may hold a dumbbell") flags it as ambiguous |
| `title:bands` | "… with Bands" / "Reverse Band …" variants of a barbell or E-Z bar lift require the bands as well |
| `title:ez_curl_bar replaces barbell` | the source labels E-Z bar lifts `barbell`; the title decides |
| `bench_rule` | a bench in the title (bench, incline, decline, preacher) or in a non-optional sentence of the starting position; "feet on the floor, or resting on a bench" and "sit on a bench or stand" do not count |
| `chair_as_bench`, `box_as_bench` | a chair, box, platform or step-up in a strength or stretching entry is served by a bench; a box in a plyometric entry (jumping onto it) flags the entry |
| `mat_rule` | the athlete lies, kneels or sits on the floor in the starting position (what the feet or hands rest on does not count; lying on a bench or a ball does not count); hands-and-feet work (push-ups, planks, crawls) never needs a mat — the #2 rule, now automated |
| `null_equipment_as_bodyweight` | a null source value is body only |
| barbell → rack | as in #44, a gym with a barbell has a rack; "set the bar on a rack / pins" does not add an item |

Still not modelled, by decision: cable station and machine (the Locations sheet lists them as
"Not imported yet"), dip station, plyo box, suspension trainer and the strongman implements.

**Update (#50, 21 Nov 2026).** Photo recognition sees thirteen *specific* machines, so the model
gained one identifier per machine (`lat_pulldown_machine`, `seated_row_machine`,
`leg_press_machine`, `leg_extension_machine`, `leg_curl_machine`, `seated_leg_curl_machine`,
`chest_press_machine`, `chest_fly_machine`, `shoulder_press_machine`, `arm_curl_machine`,
`seated_dip_machine`, `dip_station`, `smith_machine`) and **41 hand-reviewed** `cable`/`machine`/
`other` entries performed on exactly one of them (status `reviewed`; the rules never propose a
machine, and the importer accepts a cable/machine entry only when it is reviewed, requires exactly
one machine and the source text names it). Catalog 511 → 552; flagged 365 → 324; the generic
buckets stay out. The list and the reasons for the entries left out are in
[equipment-recognition.md](equipment-recognition.md) §3.

## 5. The annotation layer (`data/sample/annotations.v1.json`, version 1)

One entry per source exercise (876), each with `equipment`, `pattern`, `tags`, a `source`
(the rules that fired, or `reviewed`) and a `status`:

| Status | Entries | Meaning |
|---|---|---|
| `reviewed` | 95 | set by hand in #2 and #44; the rules never overwrite them |
| `auto` | 416 | every rule resolved; imported as proposed |
| `flagged` | 365 | never imported (reasons below) |

A missing or flagged annotation is **never** read as "no restrictions": the importer imports only
`reviewed` and `auto` entries, so an exercise without accepted tags cannot reach the planner at
all. We chose "do not import" over "import but exclude from restriction-sensitive selection"
because the second option would still show the exercise in the catalog and the Locations counts
with tags nobody vouched for.

### Why entries are flagged (an entry can have several reasons)

| Reason | Entries |
|---|---|
| implement not in the model (text) | 98 |
| source equipment `cable` | 81 |
| source equipment `machine` | 67 |
| no pattern rule matched | 37 |
| olympic weightlifting | 35 |
| implement not in the model named in the title (chains, Smith, landmine, T-bar, …) | 33 |
| needs a partner | 32 |
| `other` with no known implement in the text | 17 |
| cardio modality | 14 |
| needs a box or platform (plyometric) | 13 |
| several patterns match | 9 |
| neck exercise | 8 |
| no instructions | 5 |
| "weighted" but the weight is not named | 3 |
| body-only source whose text names a weight (bands 3, dumbbells 1, exercise ball 1) | 5 |
| fewer than two photos | 3 |

Grouped: **344** are hard exclusions (equipment, partner, modality or missing data), **14** are
unclear only about equipment and **7** only about the pattern. Those 21 are the review queue:

- pattern: `Band_Hip_Adductions`, `Crucifix`, `Downward_Facing_Balance`, `Front_Squat_Clean_Grip`,
  `Gorilla_Chin_Crunch`, `Hip_Flexion_with_Band`, `Lying_Close-Grip_Barbell_Triceps_Press_To_Chin`;
- equipment: `Anterior_Tibialis-SMR`, `Bodyweight_Mid_Row`, `Chest_And_Front_Of_Shoulder_Stretch`,
  `Close-Grip_Push-Up_off_of_a_Dumbbell`, `Crunch_-_Legs_On_Exercise_Ball`, `Drop_Push`, `Foot-SMR`,
  `Incline_Push-Up_Depth_Jump`, `Otis-Up`, `Round_The_World_Shoulder_Stretch`,
  `Single-Leg_Stride_Jump`, `Standing_Biceps_Stretch`, `Stride_Jump_Crossover`, `Weighted_Squat`.

To accept one, set its `status` to `reviewed` with the chosen values and run `importer build`;
`annotate propose` keeps reviewed entries untouched.

### Pattern rules

Category first (`stretching` → `mobility`, `plyometrics`/`cardio` → `conditioning`), then ordered
name rules gated by the primary muscle (calves, lunge, squat, hinge, push_horizontal,
push_vertical, pull_vertical, pull_horizontal, arms, shoulders, core), each with vetoes
("split squat" is a lunge, not a squat; a "close-grip bench press" is a push, not arms; an
"upright row" is shoulders, not a row), then a muscle fallback for the unambiguous muscles.
Cleans and snatches are hinges whatever muscle the source lists. `pull_vertical` was added to the
12-value `Pattern` enum for pull-ups and chin-ups (10 imported exercises) and sits after
`pull_horizontal` in the planner's priority list.

### Tag rules

Conservative by design: when in doubt a tag is added, so a user who excludes a tag loses a few
harmless exercises rather than receiving one they wanted to avoid. `overhead`: vertical pushes and
pulls, and names or text with overhead/above-your-head. `jump`: names with jump/hop/bound/leap/
skip/plyo/burpee, or plyometric entries whose text jumps. `floor` = `mat_rule`. `spinal_flexion`:
crunch/sit-up/leg-raise/roll-out names in core or mobility work. `rotation`: twist/wood-chop/
russian/oblique/windmill names, plus "rotate your torso" or "twist to the side" in the text (a
shoulder's external rotation is not trunk rotation). `single_leg`: lunge/step-up/split/pistol/
single-leg names and one-leg phrases in the text. `inverted`: handstand/headstand/pike push-ups.
`bent_over`: "bent-over" names, hinges that are not bridges or kneeling kickbacks, rows with a
bend-forward phrase, and bend-forward phrases in arm or shoulder work.

## 6. How good are the rules?

### Against the 95 hand-made entries

The reviewed entries are the only labelled set. Re-running the rules on their source entries:

| Field | Agree | of 95 |
|---|---|---|
| equipment | 93 | |
| pattern | 90 | |
| tags (as a set) | 92 | |
| all three | **88** | 93 % |
| the rules would have flagged | 6 | |

The seven disagreements, with the reading of each:

| Exercise | Reviewed | Rules | Note |
|---|---|---|---|
| `Band_Skull_Crusher` | no tags | `overhead` | lying triceps extension, arms travel overhead; over-tag |
| `Bench_Dips` | bench, push_vertical | flagged (dip) | the word "dip" is the dip-station flag; reviewed entry stands |
| `Flutter_Kicks` | mat, core, floor | flagged, bench | the source text is a prone flutter kick **on a bench**; the reviewed entry describes the floor version |
| `Monster_Walk` | bands, mobility | flagged | no pattern word; reviewed entry stands |
| `Reverse_Flyes` | dumbbells, bent_over | + bench, no bent_over | the source text is the **incline-bench** version; the reviewed entry describes the standing bent-over version |
| `Straight-Arm_Dumbbell_Pullover` | pull_horizontal | push_horizontal | primary muscle is chest in the source; both readings exist in the literature |
| `Superman` | hinge | mobility | source category is `stretching`; the reviewer treated it as back extension |

`Flutter_Kicks` and `Reverse_Flyes` are worth the owner's look: the frozen evaluation rests on
them, so they were left as reviewed, but their equipment does not match the source text.

### Independent review of a random sample (`evaluation/annotation_review_sample.json`)

40 `auto` entries drawn with seed 46 from the 416 and judged from the source text without looking
at which rules fired (the reviewer is the session that wrote the rules, so this checks the output,
not the author's blind spots):

| | of 40 |
|---|---|
| all three fields right | **32** (80 %) |
| equipment right | 36 |
| pattern right | 39 |
| tags right | 36 |
| tag misses that would remove a restriction a user asked for | 2 (`Hip_Extension_with_Bands` single_leg, `Push_Up_to_Side_Plank` rotation) |
| over-tags (harmless) | 3 |

Five verdicts exposed systematic gaps and the rules were changed afterwards (bands attached to any
bar, E-Z bar in a "barbell" title, bench offered as an alternative to standing, standing one-ankle
hip extension, "twist to the side"); the file records the proposals as reviewed, before the fix.
Known remaining limits: a kneeling "rollout from bench" gets a mat; the kettlebell-windmill rule
tags the lying `Windmills` stretch `overhead`; a seated good morning on a box in a rack lacks the
bench; a few prone-on-bench entries are read as floor work.

## 7. What was imported

**511 exercises** (95 reviewed + 416 auto), ids = source ids, provenance unchanged (commit, source
SHA-256, licence text and the photo caveat in `docs/dataset-and-scope.md`), 1,022 photos hashed in
`data/sample/images.manifest.json` (53 MB in the repository — up from 11 MB; a cost to weigh).

| Item | Exercises needing it |
|---|---|
| none (bodyweight only) | 74 |
| bench | 150 |
| dumbbells | 122 |
| barbell | 112 |
| mat | 87 |
| kettlebells | 52 |
| bands | 29 |
| pull_up_bar | 14 |
| foam_roller | 11 |
| exercise_ball | 11 |
| ez_curl_bar | 10 |
| medicine_ball | 7 |

Patterns: mobility 92, arms 81, core 53, push_horizontal 50, hinge 49, push_vertical 34,
shoulders 31, pull_horizontal 31, conditioning 30, squat 28, lunge 15, pull_vertical 10, calves 7.
Tags: overhead 95, floor 87, bent_over 67, single_leg 61, spinal_flexion 40, rotation 26, jump 21,
inverted 1.

What a location unlocks now (feasible exercises, beginner / intermediate): bodyweight only 63 / 73
(was 7 / 10 in #44), + mat 109 / 126, + dumbbells 98 / 122, + bands 77 / 87, + pull-up bar
69 / 83, dumbbells + bench + mat 215 / 274, everything 315 / 483. The planner's effect on the
frozen scenarios is in `docs/evaluation.md`.

## 8. Reproducing

```bash
cd backend
curl -sSL -o /tmp/exercises.json https://raw.githubusercontent.com/yuhonas/free-exercise-db/f00c92c7dcf1216a928a52c3706c7ce8e2f71ed5/dist/exercises.json
shasum -a 256 /tmp/exercises.json             # 5bb747e3fc658f095a60dcbf6d53c96627acdcc6ffb6fffde86f7e26995d40bf
uv run python -m app.catalog.annotate propose --source /tmp/exercises.json   # keeps reviewed entries
uv run python -m app.catalog.annotate stats   --source /tmp/exercises.json   # agreement with the reviewed 95
uv run python -m app.catalog.importer build   --source /tmp/exercises.json
uv run python -m app.catalog.importer images                                 # only missing photos are fetched
uv run python -m app.catalog.importer check
```

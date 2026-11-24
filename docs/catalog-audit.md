# Catalog audit — the full free-exercise-db dataset (issue #46; updated for #50 and #53)

> **Status (22 Nov 2026, #53):** 747 of 876 source exercises are imported; 129 stay flagged. The
> tables in §1, §5 and §7 give the current numbers; §9 is the record of the #53 review (what came
> in per group, what stays out and why). The criteria of §3 and the rules of §4–§6 are unchanged
> except where an "Update" paragraph says so.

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

| Source `equipment` | Source entries | Imported (#53) |
|---|---|---|
| `barbell` | 170 | 129 |
| `dumbbell` | 123 | 122 |
| `other` | 122 | 94 |
| `body only` | 111 | 99 |
| `cable` | 81 | 73 |
| `null` (missing) | 77 | 72 |
| `machine` | 67 | 49 |
| `kettlebells` | 56 | 52 |
| `bands` | 20 | 18 |
| `medicine ball` | 17 | 7 |
| `exercise ball` | 12 | 12 |
| `foam roll` | 11 | 11 |
| `e-z curl bar` | 9 | 9 |

(Before #53 the imported column read 114, 122, 14, 87, 0, 67, 0, 52, 18, 7, 11, 11, 8; #50 added the 41 machine entries in between.)

The 77 `null` entries are stretches (62), plyometric drills (8), bodyweight strength moves (6) and
one cardio entry; the upstream README says the field is incomplete. They are treated as body only
(rule `null_equipment_as_bodyweight`), with the text scanned for implements like every other entry.

### Difficulty (`level`)

| Level | Source entries | Imported (#53) |
|---|---|---|
| beginner | 525 | 478 |
| intermediate | 294 | 235 |
| expert | 57 | 34 |

Levels are copied verbatim and never re-graded. Expert entries are imported but the planner never
prescribes them (planner-rules §1); they exist so the "beginner never receives expert" rule has
something to refuse.

### Category

| Category | Source entries | Imported (#53) |
|---|---|---|
| strength | 584 | 544 |
| stretching | 123 | 105 |
| plyometrics | 61 | 48 |
| powerlifting | 38 | 34 |
| olympic weightlifting | 35 | 0 |
| strongman | 21 | 16 |
| cardio | 14 | 14 (#54) |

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
   names a known implement; nothing the model lacks is required. *Since #53* the model knows the
   specific machines (incl. a one-pulley cable station and a two-pulley crossover station), the
   strongman implements and the conditioning kit the source names, so this criterion now excludes
   only what is still unmodelled: event apparatus (car deadlift frame, Conan's wheel, power
   stairs, stone trainer), rare machines (donkey calf, reverse hyper, lying squat), a Bosu ball,
   ankle-cuff and jammer/row-handle attachments, bodybars and hand-held roller sticks, cardio
   machines (P1-36), and setups the text leaves ambiguous. A "machine" or "cable" source entry
   is importable only through a hand-reviewed annotation that names exactly one machine the text
   also names (#50, #53).
3. **No partner:** 32 entries need a second person.
4. **In scope for the planner:** `olympic weightlifting` (35, technical lifts that need coaching)
   is out; `strength`, `powerlifting`, `plyometrics`, `stretching`, since #53 `strongman` and
   since #54 `cardio` (a duration-based modality of its own, planner rules §13) are in.
   Neck-resistance exercises have their own accessory pattern since #53.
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

Still not modelled, by decision (at the time of #46): cable station and machine, dip station,
plyo box, suspension trainer and the strongman implements. Most became real items in #50, #53
and #54; what remains out are three rare machines with one entry each (donkey calf raise, lying
squat, reverse hyperextension), recorded as flagged in the annotation file and no longer shown
in the Locations sheet (#70).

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

**Update (#53, 22 Nov 2026).** The owner asked for the reviewable rest of the flagged set. The model
gained **43 identifiers**, each unlocking only the hand-reviewed entries that name it: implements
`weight_plate`, `chains`, `trap_bar`, `suspension_trainer`, `gymnastic_rings`, `battle_rope`,
`climbing_rope`, `sled`, `plyo_box`, `cones`, `towel`, `ab_roller`, `wrist_roller`, `balance_board`,
`heavy_bag`, `dip_belt`, `neck_harness`; strongman implements `atlas_stone`, `axle_bar`, `keg`,
`strongman_log`, `sandbag`, `tire`, `sledgehammer`, `yoke`, `rickshaw_frame`; and machines
`cable_station` (one adjustable pulley column with its handles, rope and bar), `cable_crossover_station`
(two facing columns), `hack_squat_machine`, `standing_calf_raise_machine`, `seated_calf_raise_machine`,
`ab_crunch_machine`, `triceps_extension_machine`, `incline_chest_press_machine`,
`decline_chest_press_machine`, `high_row_machine`, `lever_row_machine`, `t_bar_row_machine`,
`rear_delt_fly_machine`, `standing_leg_curl_machine`, `leverage_shrug_machine`, `glute_ham_developer`,
`back_extension_bench`. The rules know these words (`REVIEWED_ONLY_ITEMS`, `MACHINE_ITEMS` in
`annotate.py`) but never propose them: an auto proposal that names one is flagged "needs a reviewed
annotation", and the importer refuses such an item unless the entry is `reviewed` and the source
text names it. Two rule changes affect auto proposals: "a bar in a rack" counts as a barbell (two
body-only entries), and a neck muscle maps to the new `neck` pattern (stretches stay `mobility`).
Catalog 552 → 747; flagged 324 → 129. The review itself is §9.

## 5. The annotation layer (`data/sample/annotations.v1.json`, version 1)

One entry per source exercise (876), each with `equipment`, `pattern`, `tags`, a `source`
(the rules that fired, or `reviewed`) and a `status`:

| Status | Entries (#53) | Meaning |
|---|---|---|
| `reviewed` | 331 | set by hand: 95 in #2 and #44, 41 in #50, 195 in #53 (`source` "reviewed:#53"); the rules never overwrite them |
| `auto` | 416 | every rule resolved; imported as proposed |
| `flagged` | 129 | never imported (reasons below) |

(#46: 95 / 416 / 365; #50: 136 / 416 / 324.)

A missing or flagged annotation is **never** read as "no restrictions": the importer imports only
`reviewed` and `auto` entries, so an exercise without accepted tags cannot reach the planner at
all. We chose "do not import" over "import but exclude from restriction-sensitive selection"
because the second option would still show the exercise in the catalog and the Locations counts
with tags nobody vouched for.

### Why entries are flagged (an entry can have several reasons)

The 129 entries still flagged after #53, with every reason as the file states it:

| Reason | Entries |
|---|---|
| olympic weightlifting: technical lift, out of planner scope | 35 |
| needs a partner | 32 |
| cardio modality, not a strength-session exercise | 14 |
| source equipment 'machine' is not in the model | 9 |
| source equipment 'other' and no known implement in the text | 5 |
| no instructions in the source | 5 |
| no pattern rule matched | 5 |
| fewer than two photos at the pinned commit | 3 |
| needs a hand-held muscle roller stick or rolling pin (not a foam roller) | 2 |
| chains clipped to cable handle attachments: a second implement the model lacks | 2 |
| needs a bodybar or broomstick, not modelled | 2 |
| several patterns match: hinge, pull_horizontal | 2 |
| needs a stone-trainer implement (loaded bar ends or pipe), not modelled | 1 |
| standing hip abduction isolation: no movement pattern in the model | 1 |
| implement not in the model: bicycle | 1 |
| implement named in the title needs a reviewed annotation: Board | 1 |
| several patterns match: push_horizontal, push_vertical | 1 |
| needs a Bosu ball, not modelled | 1 |
| needs several boxes lined up 8 feet apart, not modelled | 1 |
| a seated cable chest press machine the text never names | 1 |
| needs an ankle cuff attachment; hip adduction has no movement pattern in the model | 1 |
| needs an ankle strap attachment on the low pulley, not modelled | 1 |
| a seated calf press (leg press) machine the text never names | 1 |
| strongman event apparatus (car deadlift frame), not modelled | 1 |
| a Smith machine squat whose text never names the machine | 1 |
| an oversized thick-handled dumbbell (event implement), not a dumbbell | 1 |
| strongman event apparatus (Conan's wheel), not modelled | 1 |
| needs a donkey calf raise machine (rare), not modelled | 1 |
| needs two low boxes or steps set apart, not modelled | 1 |
| needs a 4-6 inch platform on the seat of the row machine, not modelled | 1 |
| needs a foot roller or PVC pipe (not a foam roller) | 1 |
| a bar hung from chains or suspension straps in a rack: ambiguous setup | 1 |
| standing hip flexion isolation: no movement pattern in the model | 1 |
| a seated incline cable chest press machine the text never names | 1 |
| needs a box plus two aerobic steps or thick mats, not modelled | 1 |
| needs a landmine handle (jammer) attachment, not modelled | 1 |
| a climbing rope over a locked Smith bar or box: two-implement setup, not modelled | 1 |
| needs a lying squat machine (rare), not modelled | 1 |
| implement not in the model: machine | 1 |
| body-only source but the text names bands | 1 |
| needs an ankle cuff attachment on the low pulley, not modelled | 1 |
| the weight held is not named (plate, dumbbell or ball) | 1 |
| strongman event apparatus (power stairs with a tyre or box), not modelled | 1 |
| implement needs a reviewed annotation: sled | 1 |
| needs a reverse hyperextension machine (rare), not modelled | 1 |
| implement named in the title needs a reviewed annotation: Rope | 1 |
| implement not in the model: rope | 1 |
| implement needs a reviewed annotation: climbing_rope | 1 |
| a seated cable shoulder press machine the text never names | 1 |
| implement not in the model: skates | 1 |
| hang power clean on a Smith machine: an olympic-style lift, out of planner scope | 1 |
| lying under a Smith bar and pressing it with the feet: left out on purpose (#50) | 1 |
| needs a raised platform under the Smith bar, not modelled | 1 |
| implement needs a reviewed annotation: towel | 1 |
| needs a double-D row handle on the bar, not modelled | 1 |
| seated hip abduction machine: no movement pattern in the model | 1 |
| seated hip adduction machine: no movement pattern in the model | 1 |
| implement not in the model: treadmill or outdoors | 1 |
| implement not in the model: dip station | 1 |
| stands on two benches with a weighted belt: unusual setup, not modelled | 1 |

Grouped: **74** are the owner's hard exclusions (35 olympic lifts, 32 partner exercises, 8 with
no instructions or photos — one entry is in two of these groups) and **41** were reviewed in #53
and left out for the reason their entry now carries (listed in §9). The 14 cardio modalities were
imported in #54 (§10); the table above is the #54 state (115 flagged). The former review queue of 21 entries was decided in #53 (§9); there is no
open queue. To accept a flagged entry later, set its `status` to `reviewed` with the chosen
values and run `importer build` (+ `images`); `annotate propose` keeps reviewed entries untouched.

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

**747 exercises** (331 reviewed + 416 auto; 511 after #46, 552 after #50), ids = source ids,
provenance unchanged (commit, source SHA-256, licence text and the photo caveat in
`docs/dataset-and-scope.md`), 1,494 photos hashed in `data/sample/images.manifest.json` (about
85 MB in the repository — up from 60 MB).

| Item | Exercises needing it |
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
| dip_station | 4 |
| leg_press_machine | 3 |
| gymnastic_rings | 3 |
| standing_calf_raise_machine | 2 |
| hack_squat_machine | 2 |
| leg_extension_machine | 2 |
| chest_press_machine | 2 |
| leverage_shrug_machine | 2 |
| shoulder_press_machine | 2 |
| arm_curl_machine | 2 |
| towel | 2 |
| rickshaw_frame | 2 |
| tire | 2 |
| ab_crunch_machine | 1 |
| ab_roller | 1 |
| atlas_stone | 1 |
| axle_bar | 1 |
| balance_board | 1 |
| battle_rope | 1 |
| chest_fly_machine | 1 |
| seated_dip_machine | 1 |
| glute_ham_developer | 1 |
| heavy_bag | 1 |
| back_extension_bench | 1 |
| keg | 1 |
| decline_chest_press_machine | 1 |
| high_row_machine | 1 |
| incline_chest_press_machine | 1 |
| lever_row_machine | 1 |
| strongman_log | 1 |
| leg_curl_machine | 1 |
| t_bar_row_machine | 1 |
| triceps_extension_machine | 1 |
| rear_delt_fly_machine | 1 |
| climbing_rope | 1 |
| sandbag | 1 |
| seated_calf_raise_machine | 1 |
| neck_harness | 1 |
| seated_leg_curl_machine | 1 |
| sledgehammer | 1 |
| standing_leg_curl_machine | 1 |
| trap_bar | 1 |
| dip_belt | 1 |
| wrist_roller | 1 |
| yoke | 1 |

Patterns: arms 118, mobility 106, push_horizontal 78, core 75, hinge 69, conditioning 57, pull_horizontal 56, squat 43, shoulders 42, push_vertical 41, pull_vertical 26, lunge 20, calves 11, neck 5.
Tags: overhead 135, floor 108, bent_over 87, single_leg 84, spinal_flexion 53, jump 37, rotation 36, inverted 1.

What a location unlocks now (exercises whose level is allowed and whose equipment is present,
beginner / intermediate; the same count the Locations tab shows): bodyweight only 68 / 78,
+ mat 116 / 133, + dumbbells 104 / 130, + bands 83 / 95, + pull-up bar 74 / 90,
+ cable station 93 / 107, + suspension trainer 72 / 84, dumbbells + bench + mat
227 / 288, everything 478 / 713. The planner's effect on the evaluation scenarios is in `docs/evaluation.md`.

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

## 9. The #53 review — the reviewable entries left out until now

Scope decided by the owner (22 Nov 2026): **in** — the entries needing an implement the model
lacked (group a), the `cable`/`machine` entries not yet assigned to a specific machine (group b),
the entries needing only a pattern or tag decision (group c) and the neck exercises (group g);
**out, staying flagged as they were** — the 32 partner exercises, the 35 olympic weightlifting
lifts and the 8 entries with missing instructions or photos (an entry in both an in and an out
group stays out). The 14 cardio modalities are a modality of their own (P1-36). Every imported
entry below was read against its source text and set `reviewed` by hand with its complete
equipment list, one pattern and its restriction tags; entries whose text is genuinely ambiguous
stay flagged with the sharper reason shown. Each group's table is the whole decision record.

| Group | Entries | Imported | Still flagged |
|---|---|---|---|
| (a) implement not in the model | 119 | 98 | 21 |
| (b) `cable` / `machine` source | 102 | 85 | 17 |
| (c) pattern or tag decision only | 7 | 5 | 2 |
| (g) neck | 8 | 7 | 1 |
| **total** | **236** | **195** | **41** |

Reading conventions used throughout: a box that is sat on is a bench (`box_as_bench`); a box that
is jumped onto or pushed off is a `plyo_box`; "a bar in a rack" is a barbell on its rack and a
Smith machine offered as an alternative is not required; "a belt, band or rope" is satisfied by
bands, so bands are required; a sled's straps, handles or harness are part of the sled; a cable
station's handles, rope and straight bar are part of the station, an ankle cuff is not; loaded
carries and sled work are `conditioning` (warm-up only, like the other drills); shrugs are
`pull_horizontal`, rear-delt work `pull_horizontal`, triceps dips `arms`, as in the existing
catalog; neck strength work is `neck`, neck stretches `mobility`; a weight the text does not name
flags the entry.

### New items and what each unlocks

| New item | Exercises | Which |
|---|---|---|
| `weight_plate` | 10 | Front Plate Raise, Lying Face Down Plate Neck Resistance, Lying Face Up Plate Neck Resistance, Plate Pinch, Plate Twist, Reverse Plate Curls, Smith Machine Calf Raise, Squat with Plate Movers, Standing Olympic Plate Hand Squeeze, Svend Press |
| `chains` | 6 | Bench Press with Chains, Box Squat with Chains, Deadlift with Chains, Floor Press with Chains, Squat with Chains, Sumo Deadlift with Chains |
| `trap_bar` | 1 | Trap Bar Deadlift |
| `suspension_trainer` | 6 | Inverted Row with Straps, Suspended Fallout, Suspended Push-Up, Suspended Reverse Crunch, Suspended Row, Suspended Split Squat |
| `gymnastic_rings` | 3 | Kipping Muscle Up, Muscle Up, Ring Dips |
| `battle_rope` | 1 | Battling Ropes |
| `climbing_rope` | 1 | Rope Climb |
| `sled` | 9 | Backward Drag, Bear Crawl Sled Drags, Forward Drag with Press, Sled Drag - Harness, Sled Overhead Backward Walk, Sled Overhead Triceps Extension, Sled Push, Sled Reverse Flye, Sled Row |
| `plyo_box` | 11 | Box Jump (Multiple Response), Front Box Jump, Keg Load, Lateral Box Jump, Quick Leap, Sandbag Load, Side to Side Box Shuffle, Single-Leg High Box Squat, Single-Leg Stride Jump, Single Leg Push-off, Stride Jump Crossover |
| `cones` | 7 | Front Cone Hops (or hurdle hops), Hurdle Hops, Lateral Cone Hops, Side Hop-Sprint, Single-Cone Sprint Drill, Single-Leg Hop Progression, Single-Leg Lateral Hop |
| `towel` | 2 | One Arm Chin-Up, Platform Hamstring Slides |
| `ab_roller` | 1 | Ab Roller |
| `wrist_roller` | 1 | Wrist Roller |
| `balance_board` | 1 | Balance Board |
| `heavy_bag` | 1 | Heavy Bag Thrust |
| `dip_belt` | 1 | Weighted Pull Ups |
| `neck_harness` | 1 | Seated Head Harness Neck Resistance |
| `atlas_stone` | 1 | Atlas Stones |
| `axle_bar` | 1 | Axle Deadlift |
| `keg` | 1 | Keg Load |
| `strongman_log` | 1 | Log Lift |
| `sandbag` | 1 | Sandbag Load |
| `tire` | 2 | Sledgehammer Swings, Tire Flip |
| `sledgehammer` | 1 | Sledgehammer Swings |
| `yoke` | 1 | Yoke Walk |
| `rickshaw_frame` | 2 | Rickshaw Carry, Rickshaw Deadlift |
| `cable_station` | 46 | Bent Over Low-Pulley Side Lateral, Cable Crunch, Cable Hammer Curls - Rope Attachment, Cable Incline Pushdown, Cable Incline Triceps Extension, Cable Internal Rotation, Cable Judo Flip, Cable Lying Triceps Extension, Cable One Arm Tricep Extension, Cable Preacher Curl, Cable Rope Overhead Triceps Extension, Cable Russian Twists, Cable Seated Crunch, Cable Shrugs, Cable Wrist Curl, External Rotation with Cable, Face Pull, Front Cable Raise, Kneeling Cable Crunch With Alternating Oblique Twists, Kneeling Cable Triceps Extension, Kneeling High Pulley Row, Kneeling Single-Arm High Pulley Row, Lying Cable Curl, Lying Close-Grip Bar Curl On High Pulley, One-Arm High-Pulley Cable Side Bends, Pallof Press, Pallof Press With Rotation, Pull Through, Reverse Cable Curl, Reverse Grip Triceps Pushdown, Rope Crunch, Rope Straight-Arm Pulldown, Seated Two-Arm Palms-Up Low-Pulley Wrist Curl, Shotgun Row, Standing Biceps Cable Curl, Standing Cable Lift, Standing Cable Wood Chop, Standing Low-Pulley Deltoid Raise, Standing Low-Pulley One-Arm Triceps Extension, Standing One-Arm Cable Curl, Standing Rope Crunch, Triceps Overhead Extension with Rope, Triceps Pushdown, Triceps Pushdown - Rope Attachment, Triceps Pushdown - V-Bar Attachment, Upright Cable Row |
| `cable_crossover_station` | 15 | Alternating Cable Shoulder Press, Cable Crossover, Cable Deadlifts, Cable Iron Cross, Cable Rear Delt Fly, Cable Seated Lateral Raise, Cable Shoulder Press, Flat Bench Cable Flyes, Full Range-Of-Motion Lat Pulldown, High Cable Curls, Incline Cable Flye, Low Cable Crossover, Overhead Cable Curl, Single-Arm Cable Crossover, Standing Cable Chest Press |
| `hack_squat_machine` | 2 | Hack Squat, Narrow Stance Hack Squats |
| `standing_calf_raise_machine` | 2 | Calf-Machine Shoulder Shrug, Standing Calf Raises |
| `seated_calf_raise_machine` | 1 | Seated Calf Raise |
| `ab_crunch_machine` | 1 | Ab Crunch Machine |
| `triceps_extension_machine` | 1 | Machine Triceps Extension |
| `incline_chest_press_machine` | 1 | Leverage Incline Chest Press |
| `decline_chest_press_machine` | 1 | Leverage Decline Chest Press |
| `high_row_machine` | 1 | Leverage High Row |
| `lever_row_machine` | 1 | Leverage Iso Row |
| `t_bar_row_machine` | 1 | Lying T-Bar Row |
| `rear_delt_fly_machine` | 1 | Reverse Machine Flyes |
| `standing_leg_curl_machine` | 1 | Standing Leg Curl |
| `leverage_shrug_machine` | 2 | Leverage Deadlift, Leverage Shrug |
| `glute_ham_developer` | 1 | Glute Ham Raise |
| `back_extension_bench` | 1 | Hyperextensions (Back Extensions) |

Eight more entries landed on the #50 machines (Straight-Arm Pulldown and Wide-Grip Pulldown Behind
The Neck on the lat pulldown; Cable Rope Rear-Delt Rows, Low Cable Triceps Extension and Low Pulley
Row To Neck on the seated row; Knee/Hip Raise On Parallel Bars on the dip station; Lunge Sprint and
Smith Machine Calf Raise (with a plate under the toes) on the Smith machine).

### (a) Implements — imported (98)

| Exercise | Equipment | Pattern | Tags |
|---|---|---|---|
| Ab Roller | ab_roller, mat | core | floor, spinal_flexion |
| Atlas Stones | atlas_stone | hinge | bent_over |
| Axle Deadlift | axle_bar | hinge | bent_over |
| Backward Drag | sled | conditioning | — |
| Balance Board | balance_board | mobility | — |
| Battling Ropes | battle_rope | conditioning | — |
| Bear Crawl Sled Drags | sled | conditioning | — |
| Bench Press with Chains | barbell, chains, bench | push_horizontal | — |
| Body Tricep Press | barbell | arms | — |
| Bodyweight Mid Row | pull_up_bar | pull_horizontal | — |
| Box Jump (Multiple Response) | plyo_box | conditioning | jump |
| Box Squat | barbell, bench | squat | — |
| Box Squat with Bands | barbell, bands, bench | squat | — |
| Box Squat with Chains | barbell, chains, bench | squat | — |
| Close-Grip Push-Up off of a Dumbbell | dumbbells | push_horizontal | — |
| Crunch - Legs On Exercise Ball | exercise_ball, mat | core | floor, spinal_flexion |
| Deadlift with Chains | barbell, chains | hinge | bent_over |
| Farmer's Walk | dumbbells | conditioning | — |
| Floor Press with Chains | barbell, chains, mat | push_horizontal | floor |
| Forward Drag with Press | sled | push_horizontal | — |
| Front Box Jump | plyo_box | conditioning | jump |
| Front Cone Hops (or hurdle hops) | cones | conditioning | jump |
| Front Plate Raise | weight_plate | shoulders | — |
| Hamstring Stretch | bands, mat | mobility | floor, single_leg |
| Heavy Bag Thrust | heavy_bag | conditioning | rotation |
| Hurdle Hops | cones | conditioning | jump |
| Hyperextensions (Back Extensions) | back_extension_bench | hinge | bent_over |
| IT Band and Glute Stretch | bands, mat | mobility | floor, single_leg |
| Incline Push-Up Close-Grip | bench | push_horizontal | — |
| Incline Push-Up Medium | bench | push_horizontal | — |
| Incline Push-Up Reverse Grip | bench | push_horizontal | — |
| Incline Push-Up Wide | bench | push_horizontal | — |
| Intermediate Groin Stretch | bands, mat | mobility | floor, single_leg |
| Intermediate Hip Flexor and Quad Stretch | bands, mat | mobility | floor, single_leg |
| Inverted Row | barbell | pull_horizontal | — |
| Inverted Row with Straps | suspension_trainer | pull_horizontal | — |
| Keg Load | plyo_box, keg | hinge | bent_over |
| Kipping Muscle Up | gymnastic_rings | pull_vertical | overhead |
| Knee Tuck Jump | — | conditioning | jump |
| Knee/Hip Raise On Parallel Bars | dip_station | core | spinal_flexion |
| Landmine 180's | barbell | core | rotation |
| Lateral Box Jump | plyo_box | conditioning | jump |
| Lateral Cone Hops | cones | conditioning | jump |
| Log Lift | strongman_log | push_vertical | overhead, bent_over |
| Muscle Up | gymnastic_rings | pull_vertical | overhead |
| One Arm Chin-Up | pull_up_bar, towel | pull_vertical | overhead |
| Peroneals Stretch | bands | mobility | single_leg |
| Plate Pinch | weight_plate | arms | — |
| Plate Twist | weight_plate, mat | core | floor, rotation |
| Platform Hamstring Slides | towel | hinge | floor, single_leg |
| Posterior Tibialis Stretch | bands | mobility | single_leg |
| Quad Stretch | bands, mat | mobility | overhead, floor, single_leg |
| Quick Leap | plyo_box | conditioning | overhead, jump |
| Reverse Band Box Squat | barbell, bands, bench | squat | — |
| Reverse Plate Curls | weight_plate | arms | — |
| Rickshaw Carry | rickshaw_frame | conditioning | — |
| Rickshaw Deadlift | rickshaw_frame | hinge | bent_over |
| Ring Dips | gymnastic_rings | arms | — |
| Rope Climb | climbing_rope | pull_vertical | overhead |
| Sandbag Load | plyo_box, sandbag | hinge | bent_over |
| Seated Calf Stretch | mat | mobility | floor, single_leg |
| Seated Hamstring and Calf Stretch | bands, mat | mobility | floor, single_leg |
| Side Hop-Sprint | cones | conditioning | jump |
| Side to Side Box Shuffle | plyo_box | conditioning | jump |
| Single Leg Push-off | plyo_box | conditioning | jump, single_leg |
| Single-Arm Linear Jammer | barbell | push_vertical | overhead |
| Single-Cone Sprint Drill | cones | conditioning | — |
| Single-Leg High Box Squat | bands, plyo_box | lunge | single_leg |
| Single-Leg Hop Progression | cones | conditioning | jump, single_leg |
| Single-Leg Lateral Hop | cones | conditioning | jump, single_leg |
| Single-Leg Stride Jump | plyo_box | conditioning | jump, single_leg |
| Sled Drag - Harness | sled | conditioning | — |
| Sled Overhead Backward Walk | sled | conditioning | overhead |
| Sled Overhead Triceps Extension | sled | arms | overhead |
| Sled Push | sled | conditioning | — |
| Sled Reverse Flye | sled | pull_horizontal | — |
| Sled Row | sled | pull_horizontal | — |
| Sledgehammer Swings | tire, sledgehammer | conditioning | overhead, rotation |
| Speed Box Squat | barbell, bands, bench | squat | — |
| Squat with Chains | barbell, chains | squat | — |
| Squat with Plate Movers | barbell, weight_plate | squat | — |
| Standing Biceps Stretch | — | mobility | — |
| Standing Hamstring and Calf Stretch | bands | mobility | single_leg |
| Standing Olympic Plate Hand Squeeze | weight_plate | arms | — |
| Stride Jump Crossover | plyo_box | conditioning | jump, single_leg |
| Sumo Deadlift with Chains | barbell, chains | hinge | bent_over |
| Suspended Fallout | suspension_trainer | core | overhead |
| Suspended Push-Up | suspension_trainer | push_horizontal | — |
| Suspended Reverse Crunch | suspension_trainer | core | spinal_flexion |
| Suspended Row | suspension_trainer | pull_horizontal | — |
| Suspended Split Squat | suspension_trainer | lunge | single_leg |
| Svend Press | weight_plate | push_horizontal | — |
| Tire Flip | tire | hinge | bent_over |
| Trap Bar Deadlift | trap_bar | hinge | bent_over |
| Weighted Pull Ups | pull_up_bar, dip_belt | pull_vertical | overhead |
| Weighted Sit-Ups - With Bands | bands, bench | core | spinal_flexion |
| Wrist Roller | wrist_roller | arms | — |
| Yoke Walk | yoke | conditioning | — |

### (a) Implements — still flagged (21)

| Exercise | Why it stays out |
|---|---|
| Anterior Tibialis-SMR | needs a hand-held muscle roller stick or rolling pin (not a foam roller) |
| Atlas Stone Trainer | needs a stone-trainer implement (loaded bar ends or pipe), not modelled |
| Box Skip | needs several boxes lined up 8 feet apart, not modelled |
| Car Deadlift | strongman event apparatus (car deadlift frame), not modelled |
| Chain Handle Extension | chains clipped to cable handle attachments: a second implement the model lacks |
| Chain Press | chains clipped to cable handle attachments: a second implement the model lacks |
| Chest And Front Of Shoulder Stretch | needs a bodybar or broomstick, not modelled |
| Circus Bell | an oversized thick-handled dumbbell (event implement), not a dumbbell |
| Conan's Wheel | strongman event apparatus (Conan's wheel), not modelled |
| Donkey Calf Raises | needs a donkey calf raise machine (rare), not modelled |
| Drop Push | needs two low boxes or steps set apart, not modelled |
| Foot-SMR | needs a foot roller or PVC pipe (not a foam roller) |
| Hanging Bar Good Morning | a bar hung from chains or suspension straps in a rack: ambiguous setup |
| Incline Push-Up Depth Jump | needs a box plus two aerobic steps or thick mats, not modelled |
| Landmine Linear Jammer | needs a landmine handle (jammer) attachment, not modelled |
| London Bridges | a climbing rope over a locked Smith bar or box: two-implement setup, not modelled |
| Otis-Up | the weight held is not named (plate, dumbbell or ball) |
| Power Stairs | strongman event apparatus (power stairs with a tyre or box), not modelled |
| Round The World Shoulder Stretch | needs a bodybar or broomstick, not modelled |
| T-Bar Row with Handle | needs a double-D row handle on the bar, not modelled |
| Weighted Squat | stands on two benches with a weighted belt: unusual setup, not modelled |

### (b) Cable and machine entries — imported (85)

| Exercise | Equipment | Pattern | Tags |
|---|---|---|---|
| Ab Crunch Machine | ab_crunch_machine | core | spinal_flexion |
| Alternating Cable Shoulder Press | cable_crossover_station | push_vertical | overhead |
| Bent Over Low-Pulley Side Lateral | cable_station | pull_horizontal | bent_over |
| Cable Crossover | cable_crossover_station | push_horizontal | — |
| Cable Crunch | cable_station, mat | core | floor, spinal_flexion |
| Cable Deadlifts | cable_crossover_station | hinge | bent_over |
| Cable Hammer Curls - Rope Attachment | cable_station | arms | — |
| Cable Incline Pushdown | cable_station, bench | pull_vertical | overhead |
| Cable Incline Triceps Extension | cable_station, bench | arms | overhead |
| Cable Internal Rotation | cable_station, mat | shoulders | floor |
| Cable Iron Cross | cable_crossover_station | push_horizontal | — |
| Cable Judo Flip | cable_station | core | rotation |
| Cable Lying Triceps Extension | cable_station, bench | arms | — |
| Cable One Arm Tricep Extension | cable_station | arms | — |
| Cable Preacher Curl | cable_station, bench | arms | — |
| Cable Rear Delt Fly | cable_crossover_station | pull_horizontal | overhead |
| Cable Rope Overhead Triceps Extension | cable_station | arms | overhead |
| Cable Rope Rear-Delt Rows | seated_row_machine | pull_horizontal | — |
| Cable Russian Twists | exercise_ball, cable_station | core | rotation |
| Cable Seated Crunch | cable_station, bench | core | spinal_flexion |
| Cable Seated Lateral Raise | cable_crossover_station, bench | shoulders | bent_over |
| Cable Shoulder Press | cable_crossover_station | push_vertical | overhead |
| Cable Shrugs | cable_station | pull_horizontal | — |
| Cable Wrist Curl | cable_station, bench | arms | — |
| Calf-Machine Shoulder Shrug | standing_calf_raise_machine | pull_horizontal | — |
| External Rotation with Cable | cable_station | shoulders | — |
| Face Pull | cable_station | pull_horizontal | — |
| Flat Bench Cable Flyes | cable_crossover_station, bench | push_horizontal | — |
| Front Cable Raise | cable_station | shoulders | — |
| Full Range-Of-Motion Lat Pulldown | cable_crossover_station | pull_vertical | overhead |
| Glute Ham Raise | glute_ham_developer | hinge | — |
| Hack Squat | hack_squat_machine | squat | — |
| High Cable Curls | cable_crossover_station | arms | — |
| Incline Cable Flye | cable_crossover_station, bench | push_horizontal | — |
| Kneeling Cable Crunch With Alternating Oblique Twists | cable_station, mat | core | floor, spinal_flexion, rotation |
| Kneeling Cable Triceps Extension | cable_station, bench, mat | arms | overhead, floor |
| Kneeling High Pulley Row | cable_station, mat | pull_horizontal | overhead, floor |
| Kneeling Single-Arm High Pulley Row | cable_station, mat | pull_horizontal | floor |
| Leverage Deadlift | leverage_shrug_machine | hinge | bent_over |
| Leverage Decline Chest Press | decline_chest_press_machine | push_horizontal | — |
| Leverage High Row | high_row_machine | pull_horizontal | — |
| Leverage Incline Chest Press | incline_chest_press_machine | push_horizontal | — |
| Leverage Iso Row | lever_row_machine | pull_horizontal | — |
| Leverage Shrug | leverage_shrug_machine | pull_horizontal | — |
| Low Cable Crossover | cable_crossover_station | push_horizontal | — |
| Low Cable Triceps Extension | seated_row_machine | arms | overhead |
| Low Pulley Row To Neck | seated_row_machine | pull_horizontal | — |
| Lunge Sprint | smith_machine | lunge | jump, single_leg |
| Lying Cable Curl | cable_station, mat | arms | floor |
| Lying Close-Grip Bar Curl On High Pulley | cable_station, bench | arms | — |
| Lying T-Bar Row | t_bar_row_machine | pull_horizontal | — |
| Machine Triceps Extension | triceps_extension_machine | arms | — |
| Narrow Stance Hack Squats | hack_squat_machine | squat | — |
| One-Arm High-Pulley Cable Side Bends | cable_station | core | — |
| Overhead Cable Curl | cable_crossover_station | arms | overhead |
| Pallof Press | cable_station | core | — |
| Pallof Press With Rotation | cable_station | core | rotation |
| Pull Through | cable_station | hinge | bent_over |
| Reverse Cable Curl | cable_station | arms | — |
| Reverse Grip Triceps Pushdown | cable_station | arms | — |
| Reverse Machine Flyes | rear_delt_fly_machine | pull_horizontal | — |
| Rope Crunch | cable_station, mat | core | overhead, floor, spinal_flexion |
| Rope Straight-Arm Pulldown | cable_station | pull_vertical | overhead, bent_over |
| Seated Calf Raise | seated_calf_raise_machine | calves | — |
| Seated Two-Arm Palms-Up Low-Pulley Wrist Curl | cable_station, bench | arms | — |
| Shotgun Row | cable_station | pull_horizontal | — |
| Single-Arm Cable Crossover | cable_crossover_station | push_horizontal | — |
| Smith Machine Calf Raise | smith_machine, weight_plate | calves | — |
| Standing Biceps Cable Curl | cable_station | arms | — |
| Standing Cable Chest Press | cable_crossover_station | push_horizontal | — |
| Standing Cable Lift | cable_station | core | overhead, rotation |
| Standing Cable Wood Chop | cable_station | core | rotation |
| Standing Calf Raises | standing_calf_raise_machine | calves | — |
| Standing Leg Curl | standing_leg_curl_machine | hinge | single_leg |
| Standing Low-Pulley Deltoid Raise | cable_station | shoulders | — |
| Standing Low-Pulley One-Arm Triceps Extension | cable_station | arms | overhead |
| Standing One-Arm Cable Curl | cable_station | arms | — |
| Standing Rope Crunch | cable_station | core | spinal_flexion |
| Straight-Arm Pulldown | lat_pulldown_machine | pull_vertical | overhead, bent_over |
| Triceps Overhead Extension with Rope | cable_station | arms | overhead |
| Triceps Pushdown | cable_station | arms | — |
| Triceps Pushdown - Rope Attachment | cable_station | arms | — |
| Triceps Pushdown - V-Bar Attachment | cable_station | arms | — |
| Upright Cable Row | cable_station | shoulders | — |
| Wide-Grip Pulldown Behind The Neck | lat_pulldown_machine | pull_vertical | overhead |

### (b) Cable and machine entries — still flagged (17)

| Exercise | Why it stays out |
|---|---|
| Bosu Ball Cable Crunch With Side Bends | needs a Bosu ball, not modelled |
| Cable Chest Press | a seated cable chest press machine the text never names |
| Cable Hip Adduction | needs an ankle cuff attachment; hip adduction has no movement pattern in the model |
| Cable Reverse Crunch | needs an ankle strap attachment on the low pulley, not modelled |
| Calf Press | a seated calf press (leg press) machine the text never names |
| Chair Squat | a Smith machine squat whose text never names the machine |
| Elevated Cable Rows | needs a 4-6 inch platform on the seat of the row machine, not modelled |
| Incline Cable Chest Press | a seated incline cable chest press machine the text never names |
| Lying Machine Squat | needs a lying squat machine (rare), not modelled |
| One-Legged Cable Kickback | needs an ankle cuff attachment on the low pulley, not modelled |
| Reverse Hyperextension | needs a reverse hyperextension machine (rare), not modelled |
| Seated Cable Shoulder Press | a seated cable shoulder press machine the text never names |
| Smith Machine Hang Power Clean | hang power clean on a Smith machine: an olympic-style lift, out of planner scope |
| Smith Machine Leg Press | lying under a Smith bar and pressing it with the feet: left out on purpose (#50) |
| Smith Machine Reverse Calf Raises | needs a raised platform under the Smith bar, not modelled |
| Thigh Abductor | seated hip abduction machine: no movement pattern in the model |
| Thigh Adductor | seated hip adduction machine: no movement pattern in the model |

### (c) Pattern decisions — imported (5), flagged (2)

| Exercise | Equipment | Pattern | Tags |
|---|---|---|---|
| Crucifix | dumbbells | shoulders | — |
| Downward Facing Balance | exercise_ball | hinge | — |
| Front Squat (Clean Grip) | barbell | squat | — |
| Gorilla Chin/Crunch | pull_up_bar | pull_vertical | overhead, spinal_flexion |
| Lying Close-Grip Barbell Triceps Press To Chin | ez_curl_bar, bench | arms | — |

| Exercise | Why it stays out |
|---|---|
| Band Hip Adductions | standing hip abduction isolation: no movement pattern in the model |
| Hip Flexion with Band | standing hip flexion isolation: no movement pattern in the model |

### (g) Neck — imported (7), flagged (1)

| Exercise | Equipment | Pattern | Tags |
|---|---|---|---|
| Chin To Chest Stretch | mat | mobility | floor |
| Isometric Neck Exercise - Front And Back | — | neck | — |
| Isometric Neck Exercise - Sides | — | neck | — |
| Lying Face Down Plate Neck Resistance | weight_plate, bench | neck | — |
| Lying Face Up Plate Neck Resistance | weight_plate, bench | neck | — |
| Seated Head Harness Neck Resistance | neck_harness, bench | neck | — |
| Side Neck Stretch | — | mobility | — |

| Exercise | Why it stays out |
|---|---|
| Neck-SMR | needs a hand-held muscle roller stick or rolling pin (not a foam roller) |

The `neck` pattern is an accessory block: last in the planner's priority list, at most one per
session and always the closing exercise (`docs/planner-rules.md` §12). Two bodyweight neck
isometrics are beginner mains available everywhere, which is why two version-2 evaluation labels
flipped and the scenario set was versioned (`docs/evaluation.md`).

## 10. The #54 cardio import

The 14 `cardio` source entries were read against their text and set `reviewed` (`source`
"reviewed:#54") with the `cardio` pattern (planner rules §13: a duration, never sets and reps)
and these requirements; `outdoors` is a place, not a thing the text names, so like bench and mat it
is never checked against the words of the source:

| Exercise | Equipment | Tags | Note |
|---|---|---|---|
| Bicycling | bicycle, outdoors | — | a bike to ride outside |
| Bicycling, Stationary | stationary_bike | — | |
| Recumbent Bike | stationary_bike | — | the same item: a bike you sit on, upright or recumbent |
| Elliptical Trainer | elliptical | — | intermediate in the source |
| Jogging, Treadmill | treadmill | jump | impact |
| Running, Treadmill | treadmill | jump | impact |
| Walking, Treadmill | treadmill | — | the low-impact treadmill option |
| Prowler Sprint | sled | — | the sled's cardio entry (the #53 drags are conditioning) |
| Rope Jumping | jump_rope | overhead, jump | the rope turns over the head; impact |
| Rowing, Stationary | rowing_machine | bent_over | the stroke bends at the hips; intermediate |
| Skating | skates, outdoors | single_leg | balance; intermediate |
| Stairmaster | stair_climber | — | intermediate |
| Step Mill | stair_climber | — | the same item, stepper or stepmill; intermediate |
| Trail Running/Walking | outdoors | jump | impact (running or hiking); beginner |

Equipment model: +9 items (`stationary_bike`, `treadmill`, `elliptical`, `rowing_machine`,
`stair_climber`, `jump_rope`, `bicycle`, `skates`, `outdoors`), 68 → 77. The cardio machines are
`MACHINE_ITEMS` (a `machine`-source entry needs exactly one, named in its text); the kit is
reviewed-only. Catalog 747 → 761; flagged 129 → 115; photos 1,522.

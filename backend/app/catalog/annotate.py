"""Rule-based proposals for the versioned annotation layer (data/sample/annotations.v1.json).

    uv run python -m app.catalog.annotate propose --source /path/to/exercises.json
    uv run python -m app.catalog.annotate stats   --source /path/to/exercises.json

For every exercise of the pinned source file the rules below propose the complete equipment
list, one movement pattern and the restriction tags, from the source's name, category, force,
mechanic, primary muscles and instruction text. Each proposal records which rules fired
(`source`) and a `status`:

* `reviewed` — values set by hand (the #2 and #44 selections, the #50 machine entries and the
               #53 implement, cable, machine and neck entries, whose `source` is
               "reviewed:#53"); the rules never overwrite them;
* `auto`     — every rule resolved without ambiguity; imported as proposed;
* `flagged`  — not importable (unsupported equipment, no instructions or photos, partner work,
               a modality out of scope) or ambiguous (several patterns match, none matches,
               an implement the model does not know, or an implement or machine that is
               imported only through a hand-reviewed annotation). Never imported: a missing or
               unreviewed annotation is never read as "no restrictions".

The rules are deliberately conservative: when in doubt they add a restriction tag (so a user who
excludes a tag loses a few harmless exercises rather than receiving one they wanted to avoid) and
flag rather than guess a pattern. `stats` reports how often they reproduce the reviewed entries.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from app.catalog.schema import Equipment, Pattern, Tag

REPO_ROOT = Path(__file__).resolve().parents[3]
ANNOTATIONS_FILE = REPO_ROOT / "data" / "sample" / "annotations.v1.json"
ANNOTATIONS_VERSION = 1
RULES_VERSION = "2026-11-22"

# ---------------------------------------------------------------------------------------------
# equipment
# ---------------------------------------------------------------------------------------------

# source "equipment" value → the item it implies (None: bodyweight; "other": resolved from the
# text; absent: unsupported). A null source value is treated as body only (upstream README:
# the field is incomplete; every null entry is a stretch, drill or bodyweight move).
SOURCE_EQUIPMENT: dict[str | None, Equipment | None | str] = {
    "body only": None,
    None: None,
    "dumbbell": Equipment.dumbbells,
    "kettlebells": Equipment.kettlebells,
    "barbell": Equipment.barbell,
    "bands": Equipment.bands,
    "medicine ball": Equipment.medicine_ball,
    "exercise ball": Equipment.exercise_ball,
    "e-z curl bar": Equipment.ez_curl_bar,
    "foam roll": Equipment.foam_roller,
    "other": "other",
    # #50: a cable or machine entry is importable only when a *reviewed* annotation names exactly
    # one of the specific machines below and the source text names that machine too; the rules
    # never propose one (UNSUPPORTED_SOURCE keeps flagging these entries for auto proposals)
    "cable": "station",
    "machine": "station",
}
UNSUPPORTED_SOURCE = {"cable", "machine"}

# #50: the specific machines of the model and the words a source entry must use to require one.
# Reviewed by hand against the source text (docs/equipment-recognition.md §3); the importer
# refuses a machine requirement the title or instructions do not name.
MACHINE_ITEMS: dict[Equipment, str] = {
    Equipment.lat_pulldown_machine: r"pull-?down machine|lat pull-?down|pulldown",
    Equipment.seated_row_machine: (
        r"low pulley row machine|seated cable row|seated row machine|sit down on the machine"
    ),
    Equipment.leg_press_machine: r"leg press",
    Equipment.leg_extension_machine: r"leg extension",
    Equipment.leg_curl_machine: r"lie face down on the leg curl machine|lying leg curl",
    Equipment.seated_leg_curl_machine: r"seated leg curl|sit on the machine with your back",
    Equipment.chest_press_machine: r"chest press machine|leverage chest press",
    Equipment.chest_fly_machine: r"butterfly|pec deck|chest fly machine",
    Equipment.shoulder_press_machine: r"shoulder press machine|leverage shoulder press",
    Equipment.arm_curl_machine: r"preacher curl machine|machine bicep curl|machine preacher",
    Equipment.seated_dip_machine: r"dip machine",
    Equipment.dip_station: r"dip bars?|parallel bars?|dip station|above the bars|\bdips?\b",
    Equipment.smith_machine: r"smith",
    # #53: one adjustable pulley column (any "cable" exercise done on one pulley) versus two
    # facing columns (both hands on a cable each); the word lists tell them apart
    Equipment.cable_station: r"\bcable|pulley|\btower\b",
    Equipment.cable_crossover_station: r"pulleys|cables|towers|cross-?over",
    Equipment.hack_squat_machine: r"hack squat",
    Equipment.standing_calf_raise_machine: (
        r"calf[- ]machine|calf raise machine|standing calf raise"
    ),
    Equipment.seated_calf_raise_machine: r"seated calf raise",
    Equipment.ab_crunch_machine: r"ab crunch machine|\bab machine",
    Equipment.triceps_extension_machine: r"machine triceps extension|triceps extension machine",
    Equipment.incline_chest_press_machine: (
        r"leverage incline chest press|incline chest press machine"
    ),
    Equipment.decline_chest_press_machine: (
        r"leverage decline chest press|decline chest press machine"
    ),
    Equipment.high_row_machine: r"leverage high row|high row machine",
    Equipment.lever_row_machine: r"leverage iso row|iso-?lateral row",
    Equipment.t_bar_row_machine: r"t-?bar row machine|lying t-?bar row",
    Equipment.rear_delt_fly_machine: r"reverse machine fly|rear delt machine|reverse pec deck",
    Equipment.standing_leg_curl_machine: r"standing leg curl",
    Equipment.leverage_shrug_machine: r"leverage (shrug|deadlift)",
    Equipment.glute_ham_developer: r"glute.ham",
    Equipment.back_extension_bench: r"hyperextension bench|back extension bench|roman chair",
    # #54: cardio machines
    Equipment.stationary_bike: r"\bbike\b|bicycling stationary|recumbent",
    Equipment.treadmill: r"treadmill",
    Equipment.elliptical: r"elliptical",
    Equipment.rowing_machine: r"\brower\b|rowing",
    Equipment.stair_climber: r"stairmaster|step ?mill|stair",
}

# #53: implements the model knows but the rules never propose — every exercise that needs one is
# imported only through a hand-reviewed annotation (an auto proposal that names one is flagged).
# The word list is what the importer checks the source text against.
REVIEWED_ONLY_ITEMS: dict[Equipment, str] = {
    Equipment.weight_plate: r"\bplates?\b",
    Equipment.chains: r"\bchains?\b",
    Equipment.trap_bar: r"trap bar|hex bar",
    Equipment.suspension_trainer: r"suspension|\bstraps?\b|\btrx\b|suspended",
    Equipment.gymnastic_rings: r"\brings?\b",
    Equipment.battle_rope: r"battling ropes?|battle ropes?|heavy rope",
    Equipment.climbing_rope: r"climbing rope|rope climb|\bthe rope\b",
    Equipment.sled: r"\bsleds?\b|prowler",
    Equipment.plyo_box: r"\bbox(es)?\b|\bplatform\b",
    Equipment.cones: r"\bcones?\b|\bhurdles?\b",
    Equipment.towel: r"\btowel\b",
    Equipment.ab_roller: r"ab roller|ab wheel",
    Equipment.wrist_roller: r"wrist roller",
    Equipment.balance_board: r"balance board",
    Equipment.heavy_bag: r"heavy bag|punching bag",
    Equipment.dip_belt: r"dip belt",
    Equipment.neck_harness: r"neck strap|head harness|neck harness",
    Equipment.atlas_stone: r"atlas stones?",
    Equipment.axle_bar: r"\baxle\b",
    Equipment.keg: r"\bkegs?\b",
    Equipment.strongman_log: r"\blog\b",
    Equipment.sandbag: r"sandbags?",
    Equipment.tire: r"\btires?\b|\btyres?\b",
    Equipment.sledgehammer: r"sledge ?hammer",
    Equipment.yoke: r"\byoke\b",
    Equipment.rickshaw_frame: r"rickshaw|\bframe\b",
    # #54: cardio kit; `outdoors` is a place, not a thing the text names (see SUPPORT_ITEMS)
    Equipment.jump_rope: r"rope jumping|jump(ing)? rope|\bthe rope\b",
    Equipment.bicycle: r"\bbicycl|\bbike\b",
    Equipment.skates: r"\bskat",
}

# implements named in the text that map onto the model (checked for "other"/null sources and,
# for the support items, for every source)
TEXT_ITEMS: list[tuple[Equipment, str]] = [
    (
        Equipment.pull_up_bar,
        r"pull-?up bar|chin-?up bar|chinning bar|pullup bar|hang(ing)? from (a|the) (bar|pull)"
        r"|\b(pull-?ups?|pullups?|chin-?ups?|chinups?|muscle-?ups?)\b|pull-?up apparatus",
    ),
    (Equipment.kettlebells, r"\bkettlebells?\b"),
    (Equipment.dumbbells, r"\bdumbbells?\b"),
    # #53: "position a bar in a rack" is a barbell on its rack (inverted rows, body triceps press)
    (Equipment.barbell, r"\bbarbell\b|\bbar (in|on) (a|the) (power |squat )?rack\b"),
    (Equipment.bands, r"\b(resistance |exercise )?bands?\b|\btubing\b"),
    (Equipment.medicine_ball, r"medicine ball|med ball"),
    (Equipment.exercise_ball, r"exercise ball|stability ball|swiss ball|physio-?ball|fitness ball"),
    (Equipment.ez_curl_bar, r"e-?z[ -]?(curl )?bar"),
    (Equipment.foam_roller, r"foam roll(er)?"),
]
BENCH_RE = re.compile(r"\bbench(es)?\b", re.I)
CHAIR_RE = re.compile(r"\bchair\b", re.I)
BOX_NAME_RE = re.compile(r"\bbox\b|platform|step[-_ ]?ups?|stepup|stairs?", re.I)
BOX_TEXT_RE = re.compile(
    r"\b(onto|on top of|up onto|step up on(to)?) (a|the) (sturdy )?(box|platform|step|elevated)",
    re.I,
)
OPTIONAL_RE = re.compile(
    r"(floor|ground|mat|stand(ing)?)[^.]*\bor\b[^.]*(bench|box|chair)"
    r"|(bench|box|chair)[^.]*\bor\b[^.]*\b(stand|standing|floor|ground)\b"
    r"|also|alternativ|variation|advanced|optional|if you|can be|may\b|instead",
    re.I,
)
# implements the model does not have; any of these in an "other"/null entry flags it
UNSUPPORTED_ITEMS: list[tuple[str, str]] = [
    ("dip station", r"dip(ping)? bars?|parallel bars?|dip station|\bdips?\b"),
    ("rope", r"\bropes?\b"),  # a cable attachment, a belt alternative or a rope to hang a bar
    (
        "strongman event apparatus",
        r"farmer|circus|conan|stone trainer|car deadlift|power stairs|loading platform",
    ),
    ("bosu or wobble board", r"\bbosu\b|wobble"),
    ("cable or pulley", r"\bcables?\b|\bpulleys?\b"),
    ("machine", r"\bmachine\b|smith"),
    ("landmine", r"landmine"),
    ("muscle roller stick", r"muscle roller|rolling pin|foot roller|pvc pipe"),
    ("stick or bodybar", r"bodybar|broomstick"),
]
PARTNER_RE = re.compile(r"\bpartner\b", re.I)
# implements that need a reviewed annotation when they appear in the *name* of an entry of any
# source (a "… with Chains" barbell lift, a "Sled …" entry, a "Smith …" lift labelled barbell)
NAME_UNSUPPORTED_RE = re.compile(
    r"smith|machine|cable|chains?|landmine|jammer|t-bar|board|sled|\brope|straps?|\brings?\b"
    r"|plate movers|hanging bar|trap bar|wrist roller|ab roller",
    re.I,
)

# ---------------------------------------------------------------------------------------------
# positions (mat rule, floor tag, bench rule)
# ---------------------------------------------------------------------------------------------

FLOOR_RE = re.compile(r"\b(floor|ground|mat)\b", re.I)
KNEEL_RE = re.compile(
    r"\b(kneel|kneeling|on all fours|hands and knees|on your knees|knees on the (floor|ground|mat)"
    r"|quadruped)\b",
    re.I,
)
SIT_FLOOR_RE = re.compile(
    r"\b(sit|seated|sitting)\b[^.]{0,30}\b(floor|ground|mat)\b|\bon the (floor"
    r"|ground|mat)\b[^.]{0,20}\b(sit|seated)\b",
    re.I,
)
SUPPORT_RE = re.compile(r"\b(bench|ball|incline|decline)\b", re.I)
NAME_FLOOR_RE = re.compile(
    r"lying|floor|prone|supine|kneeling|on[-_ ]your[-_ ](back|side)|side[-_ ]lying|childs[-_ ]pose"
    r"|cat[-_ ]stretch|dead[-_ ]bug|bird[-_ ]dog|superman|glute[-_ ]bridge|hip[-_ ]thrust"
    r"|bridge|crunch|sit-?up|flutter|air[-_ ]bike|hollow|windshield|locust",
    re.I,
)
# hands-and-feet work: no mat, no floor tag (push-ups, planks, crawls)
HANDS_FEET_RE = re.compile(
    r"push-?ups?|pushups?|plank|crawl|climber|inchworm|burpee|walkout|walk-?out|hand walk",
    re.I,
)
STANDING_RE = re.compile(r"\b(stand|standing|stood)\b", re.I)

# ---------------------------------------------------------------------------------------------
# patterns: (pattern, name regex, primary-muscle gate or None)
# ---------------------------------------------------------------------------------------------

LOWER = {"quadriceps", "hamstrings", "glutes", "adductors", "abductors", "calves"}
PULL_MUSCLES = {"lats", "middle back", "traps", "shoulders"}
# (pattern, name regex, primary-muscle gate or None, name regex that vetoes the rule)
PATTERN_RULES: list[tuple[Pattern, str, set[str] | None, str | None]] = [
    (Pattern.calves, r"calf|calves|donkey[-_ ]calf|tibia|soleus|gastroc", None, None),
    (
        Pattern.lunge,
        r"lunge|step[-_ ]?ups?|stepup|split[-_ ]squat|bulgarian|pistol|single[-_ ]leg[-_ ]squat"
        r"|one[-_ ]leg(ged)?.*squat|skater|curtsy|rear[-_ ]foot|high[-_ ]box[-_ ]squat",
        None,
        None,
    ),
    (
        Pattern.squat,
        r"squat|sissy|wall[-_ ]sit|goblet|leg[-_ ]press|hack|zercher|thruster",
        None,
        r"split|single|pistol|one[-_ ]leg|bulgarian|high[-_ ]box|lunge",
    ),
    (
        Pattern.hinge,
        r"deadlift|\brdl\b|romanian|good[-_ ]morning|hip[-_ ]thrust|glute[-_ ]bridge|bridge|swing"
        r"|hyperextension|back[-_ ]extension|superman|hip[-_ ]extension|stiff|pull[-_ ]through"
        r"|reverse[-_ ]hyper|clean|snatch|high[-_ ]pull|hamstring[-_ ]curl|leg[-_ ]curl|glute"
        r"|kickback|donkey[-_ ]kick|fire[-_ ]hydrant|hip[-_ ]raise|nordic"
        r"|straight[-_ ]leg|good-morning"
        r"|rack[-_ ]pull|hip[-_ ]lift|leg[-_ ]lift",
        LOWER | {"lower back"},
        r"tricep",
    ),
    # cleans and snatches: a hinge that finishes high, whatever muscle the source lists
    (Pattern.hinge, r"snatch|\bcleans?\b", None, r"press|jerk|grip|squat|thruster"),
    (
        Pattern.push_horizontal,
        r"bench[-_ ]press|chest[-_ ]press|push-?up|pushup|push[-_ ]up|fl(y|ye|ies"
        r"|yes)|floor[-_ ]press"
        r"|pullover|svend|cross-?over|incline[-_ ]press|decline[-_ ]press"
        r"|chest[-_ ]dip|dips?[-_ ].*chest"
        r"|board[-_ ]press|chain[-_ ]press|guillotine|hex[-_ ]press|squeeze[-_ ]press",
        None,
        r"pullover.*lat|shoulder[-_ ]press|military|rear|reverse[-_ ]fly"
        r"|back[-_ ]fly|handstand|pike",
    ),
    (
        Pattern.push_vertical,
        r"shoulder[-_ ]press|overhead[-_ ]press|military|arnold|push[-_ ]press|handstand|pike"
        r"|jerk|z[-_ ]press|bradford|press\b|see[-_ ]saw|seesaw|viking|landmine[-_ ]press",
        {"shoulders", "triceps"},
        r"bench|chest|floor|fly|tricep|tate|\bjm\b|close[-_ ]grip|cuban",
    ),
    (
        Pattern.pull_vertical,
        r"pull-?up|pullup|chin-?up|chins?\b|pulldown|pull[-_ ]down|lat[-_ ]pull|muscle[-_ ]up"
        r"|scapular",
        None,
        r"row|pull[-_ ]apart|pull[-_ ]through|face[-_ ]pull|rack[-_ ]pull"
        r"|high[-_ ]pull|pull[-_ ]down.*band|chin[-_ ]crunch",
    ),
    (
        Pattern.pull_horizontal,
        r"\brows?\b|reverse[-_ ]fly|rear[-_ ]delt|face[-_ ]pull|pull[-_ ]apart"
        r"|back[-_ ]fly|bent[-_ ]over"
        r"|rear[-_ ]lateral|renegade|t-bar|seal|shrug|pullover.*lat"
        r"|lat[-_ ]pull.*band|rear[-_ ]fly|bench[-_ ]pull",
        PULL_MUSCLES | {"middle back", "lats", "shoulders", "traps"},
        r"upright",
    ),
    (
        Pattern.arms,
        r"curl|hammer|preacher|concentration|biceps?|triceps?|skull|extension"
        r"|kickback|close[-_ ]grip"
        r"|wrist|forearm|dips?\b|pushdown|press-?down|tate|jm[-_ ]press|french"
        r"|zottman|drag[-_ ]curl",
        {"biceps", "triceps", "forearms"},
        r"push-?up|pushup|leg[-_ ]curl|hamstring|back[-_ ]extension|hyperextension"
        r"|hip[-_ ]extension|glute"
        r"|bench[-_ ]press",
    ),
    (
        Pattern.shoulders,
        r"lateral[-_ ]raise|front[-_ ]raise|side[-_ ]raise|side[-_ ]lateral|raise|upright.*row"
        r"|cuban|external[-_ ]rotation|internal[-_ ]rotation"
        r"|around[-_ ]the[-_ ]world|plate[-_ ]raise"
        r"|scarecrow|lateral|iron[-_ ]cross|l-?fly|pirate|scaption|partials|car[-_ ]driver",
        {"shoulders", "traps"},
        r"leg[-_ ]raise|knee[-_ ]raise|hip[-_ ]raise|calf[-_ ]raise|rear[-_ ]delt"
        r"|reverse[-_ ]fly|back[-_ ]fly"
        r"|rear[-_ ]lateral",
    ),
    (
        Pattern.core,
        r"crunch|sit-?up|situp|plank|leg[-_ ]raise|knee[-_ ]raise|hollow|v-?up|jackknife|twist"
        r"|wood[-_ ]?chop|dead[-_ ]bug|bird[-_ ]dog|\bab\b|abs\b|oblique|side[-_ ]bend|bicycle"
        r"|air[-_ ]bike|flutter|scissor|toe[-_ ]touch|windmill|dragon|roll-?out"
        r"|l-?sit|hip[-_ ]raise"
        r"|mountain|pallof|suitcase|side[-_ ]bridge|hip[-_ ]circle|otis|get-?up|turkish|cocoon"
        r"|bottoms[-_ ]up|elbow[-_ ]to[-_ ]knee|press[-_ ]sit|janda|frog[-_ ]sit|spell|3/4|sprinter"
        r"|crunches|bent[-_ ]press|hanging|landmine|kick",
        {"abdominals", "lower back"},
        None,
    ),
]
# muscle fallback when no name rule fires
MUSCLE_FALLBACK: dict[str, Pattern] = {
    "abdominals": Pattern.core,
    "calves": Pattern.calves,
    "biceps": Pattern.arms,
    "triceps": Pattern.arms,
    "forearms": Pattern.arms,
    "chest": Pattern.push_horizontal,
    "traps": Pattern.shoulders,
}
NECK_MUSCLES = {"neck"}  # #53: strength work for the neck is its own accessory pattern

# ---------------------------------------------------------------------------------------------
# tags
# ---------------------------------------------------------------------------------------------

OVERHEAD_RE = re.compile(
    r"overhead|over[-_ ]your[-_ ]head|above[-_ ]your[-_ ]head|over[-_ ]head|snatch|jerk|windmill"
    r"|pullover|halo|y[-_ ]raise|get-?up|turkish|handstand|military|shoulder[-_ ]press|arnold"
    r"|push[-_ ]press|thruster|upward|pull-?up|chin-?up|pulldown|hang\b|arms? (straight )?up\b",
    re.I,
)
JUMP_NAME_RE = re.compile(r"jump|\bhops?\b|bound|leap|skip|plyo|burpee|explosive|depth|clap", re.I)
JUMP_TEXT_RE = re.compile(
    r"\b(jump|jumps|jumping|hop|hops|hopping|bound|bounds|bounding|leap|leaps|leaping)\b", re.I
)
SPINAL_FLEXION_RE = re.compile(
    r"crunch|sit-?up|situp|curl-?up|jackknife|v-?up|toe[-_ ]touch|knee[-_ ]raise"
    r"|leg[-_ ]raise|hollow"
    r"|roll-?out|rollout|reverse[-_ ]crunch|bicycle|air[-_ ]bike|pike|tuck"
    r"|ab[-_ ]wheel|ab[-_ ]roller"
    r"|get-?up|cat[-_ ]stretch|childs|hug[-_ ]knees|knees?[-_ ]to[-_ ]chest|roll|scissor|flutter"
    r"|cocoon|otis|janda|frog[-_ ]sit|elbow[-_ ]to[-_ ]knee|3/4|sprinter|bottoms|hip[-_ ]raise"
    r"|hanging[-_ ]leg|hanging[-_ ]pike|lower[-_ ]back[-_ ]curl"
    r"|seated[-_ ]leg[-_ ]tuck|heel[-_ ]touch",
    re.I,
)
ROTATION_RE = re.compile(  # trunk rotation named in any exercise
    r"twist|windmill|wood[-_ ]?chop|chop|russian|oblique|turkish|halo|carioca|pirate|windshield"
    r"|scorpion|spiderman|cross[-_ ]body[-_ ]crunch|lying[-_ ]crossover"
    r"|press[-_ ]sit-?up|landmine[-_ ]180",
    re.I,
)
ROTATION_CORE_RE = re.compile(  # words that mean trunk rotation only in core / mobility work
    r"rotat|bicycle|air[-_ ]bike|side[-_ ]to[-_ ]side|around[-_ ]the[-_ ]world|cross-?over|dancers"
    r"|iron[-_ ]cross(es)?[-_ ]stretch|elbow[-_ ]to[-_ ]knee|torso",
    re.I,
)
SINGLE_LEG_RE = re.compile(
    r"lunge|step[-_ ]?ups?|stepup|split[-_ ]squat|bulgarian|pistol|single[-_ ]leg|one[-_ ]leg(ged)?"
    r"|one[-_ ]arm[-_ ]one[-_ ]leg|skater|curtsy|rear[-_ ]foot"
    r"|alternating[-_ ]leg|high[-_ ]knee|march"
    r"|donkey[-_ ]kick|fire[-_ ]hydrant|glute[-_ ]kickback|bird[-_ ]dog"
    r"|hip[-_ ]circle|leg[-_ ]swing"
    r"|split[-_ ]jump|scissor[-_ ]jump|one[-_ ]foot|stride|carioca|hurdle|skip|bound|runners"
    r"|standing[-_ ]hip[-_ ]flexor|knee[-_ ]to[-_ ]chest|quad[-_ ]stretch"
    r"|hamstring[-_ ]stretch|hop",
    re.I,
)
ROTATION_TEXT_RE = re.compile(
    r"\b(rotate|rotating|twist|twisting|turn|turning) (your|the) (torso|trunk"
    r"|upper body|shoulders)\b"
    r"|\btwist to (the|one|each|your) (other )?side\b",
    re.I,
)
SINGLE_LEG_TEXT_RE = re.compile(
    r"\b(on one leg|one foot|one leg|single leg|other leg|opposite leg|one ankle|resisted leg)\b",
    re.I,
)
INVERTED_RE = re.compile(r"handstand|headstand|wall[-_ ]walk|pike[-_ ]push|upside", re.I)
BENT_OVER_RE = re.compile(
    r"bent[-_ ]over|bent-over|deadlift|good[-_ ]morning|\brdl\b|romanian|stiff"
    r"|swing|clean|snatch|high[-_ ]pull"
    r"|hyperextension|back[-_ ]extension|windmill|pull[-_ ]through|jefferson|zercher|hang\b|row",
    re.I,
)
ROW_SUPPORTED_RE = re.compile(
    r"upright|incline|seated|inverted|supported|lying|bench|renegade|chest", re.I
)
BENT_TEXT_RE = re.compile(
    r"\b(bend (forward|over|at the (hips|waist))|bent over|bent-over|hinge|lean forward"
    r"|torso (is )?(parallel|nearly parallel|almost parallel)|bring your torso forward"
    r"|lower your torso|bending (forward|at the waist)|bend (your )?(upper body|torso))\b",
    re.I,
)


# ---------------------------------------------------------------------------------------------


def _text(ex: dict) -> str:
    return " ".join(ex.get("instructions") or [])


def _name(ex: dict) -> str:
    return ex["name"].replace("_", " ")


def propose_equipment(ex: dict) -> tuple[list[Equipment], list[str], list[str]]:
    """(equipment, rule names, flag reasons)."""
    rules: list[str] = []
    flags: list[str] = []
    items: set[Equipment] = set()
    src = ex.get("equipment")
    if src in UNSUPPORTED_SOURCE:
        return [], [], [f"source equipment '{src}' is not in the model"]
    implied = SOURCE_EQUIPMENT.get(src, "unknown")
    if implied == "unknown":
        return [], [], [f"source equipment {src!r} unknown"]
    name, text = _name(ex), _text(ex)
    both = f"{name}. {text}"
    if src is None:
        rules.append("null_equipment_as_bodyweight")
    if PARTNER_RE.search(both):
        flags.append("needs a partner")
    if NAME_UNSUPPORTED_RE.search(name):
        flags.append(
            "implement named in the title needs a reviewed annotation: "
            + NAME_UNSUPPORTED_RE.search(name).group(0)
        )
    support_named = bool(BENCH_RE.search(both) or CHAIR_RE.search(both) or BOX_NAME_RE.search(name))
    if isinstance(implied, Equipment):
        items.add(implied)
        rules.append(f"source:{implied.value}")
    if implied == "other" or src is None or src == "body only":
        found: dict[Equipment, str] = {}
        for item, pat in TEXT_ITEMS:
            if re.search(pat, both, re.I):
                found.setdefault(item, pat)
        unsupported = [label for label, pat in UNSUPPORTED_ITEMS if re.search(pat, both, re.I)]
        # a dip/pull-up bar name can co-occur with "bar" words; keep the explicit mapping
        if Equipment.pull_up_bar in found:
            unsupported = [
                u for u in unsupported if u != "dip station" or re.search(r"\bdips?\b", both, re.I)
            ]
        if unsupported:
            flags.append("implement not in the model: " + ", ".join(sorted(set(unsupported))))
        weighted = {i for i in found if i not in (Equipment.pull_up_bar,)}
        if implied == "other":
            if not found and not unsupported and not support_named:
                flags.append("source equipment 'other' and no known implement in the text")
            if re.search(r"weighted|weight", name, re.I) and not weighted:
                flags.append("'weighted' but the weight implement is not named")
            if len(weighted) > 1:
                flags.append(
                    "several implements named: " + ", ".join(sorted(w.value for w in weighted))
                )
        for item in found:
            if implied == "other" or item == Equipment.pull_up_bar:
                items.add(item)
                rules.append(f"text:{item.value}")
            elif src in (None, "body only") and item in weighted:
                if re.search(pat, name, re.I):  # named in the title: it is part of the exercise
                    items.add(item)
                    rules.append(f"title:{item.value}")
                else:  # only in the text ("you may hold a dumbbell"): ambiguous
                    flags.append(f"body-only source but the text names {item.value}")
    if (
        isinstance(implied, Equipment)
        and implied != Equipment.bands
        and re.search(r"\bbands?\b", name, re.I)
    ):
        items.add(Equipment.bands)  # "… with Bands", "Reverse Band …": the band is part of the lift
        rules.append("title:bands")
    if implied == Equipment.barbell and re.search(r"\be-?z\b", name, re.I):
        items.discard(
            Equipment.barbell
        )  # the source labels E-Z bar lifts "barbell"; the title says
        items.add(Equipment.ez_curl_bar)
        rules.append("title:ez_curl_bar replaces barbell")
    # support items (every source)
    if needs_bench(ex):
        items.add(Equipment.bench)
        rules.append("bench_rule")
    elif CHAIR_RE.search(both):
        items.add(Equipment.bench)
        rules.append("chair_as_bench")
    elif BOX_NAME_RE.search(name) or BOX_TEXT_RE.search(text):
        if ex.get("category") == "strength":
            items.add(Equipment.bench)
            rules.append("box_as_bench")
        else:
            flags.append("needs a box or platform (plyometric)")
    if needs_mat(ex):
        items.add(Equipment.mat)
        rules.append("mat_rule")
    if implied == "other" or src is None or src == "body only":
        # #53: a known implement that only a hand-reviewed entry may require; a box or platform
        # already served by a bench (box_as_bench, bench_rule) is not a plyo box
        reviewed_only = [
            item.value
            for item, pat in REVIEWED_ONLY_ITEMS.items()
            if re.search(pat, both, re.I)
            and not (item == Equipment.plyo_box and Equipment.bench in items)
        ]
        if reviewed_only:
            flags.append("implement needs a reviewed annotation: " + ", ".join(reviewed_only))
    return order_equipment(items), rules, flags


SUPPORT_ITEMS = (Equipment.bench, Equipment.mat)
# #54: `outdoors` is where an exercise happens, not an implement its text names; like bench and
# mat it is never checked against the words of the source
PLACE_ITEMS = (Equipment.outdoors,)


def order_equipment(items: set[Equipment] | list[Equipment]) -> list[Equipment]:
    """Implements first (enum order), then the support items bench and mat — the convention of
    the reviewed entries ("dumbbells, bench"; "kettlebells, mat")."""
    order = list(Equipment)
    return sorted(
        set(items), key=lambda e: (e in SUPPORT_ITEMS or e in PLACE_ITEMS, order.index(e))
    )


def needs_bench(ex: dict) -> bool:
    """A bench named in the title, or in a non-optional sentence of the starting position."""
    if re.search(r"bench|incline|decline|preacher", _name(ex), re.I):
        return True
    for step in (ex.get("instructions") or [])[:2]:
        for sentence in step.split("."):
            if sentence.strip().lower().startswith("tip"):
                continue
            if re.search(r"resembl|similar|like a bench press", sentence, re.I):
                continue
            if BENCH_RE.search(sentence) and not OPTIONAL_RE.search(sentence):
                return True
    return False


LIE_WORD_RE = re.compile(r"\b(lie|lying|lay|laying)\b", re.I)
BODY_RE = re.compile(r"\b(back|stomach|side|face ?down|face ?up|belly|supine|prone)\b", re.I)
# what the feet or hands rest on is not what the body lies on; and anything after "or" is optional
NOT_SURFACE_RE = re.compile(
    r"(feet|heels|hands|legs|ankles|calves|arms|elbows|head)[^.]{0,25}?\b(bench|ball|box|chair)\b"
    r"|\bor\b[^.]*",
    re.I,
)


def lying_surface(sentence: str) -> str | None:
    """'support' (bench or ball), 'floor', or None when the sentence has no lying phrase."""
    m = LIE_WORD_RE.search(sentence)
    if not m:
        return None
    window = NOT_SURFACE_RE.sub(" ", sentence[m.end() : m.end() + 80])
    if re.search(r"\b(bench|ball)\b", window, re.I):
        return "support"
    if FLOOR_RE.search(window) or BODY_RE.search(window):
        return "floor"
    return None


def needs_mat(ex: dict) -> bool:
    """Lying, kneeling or seated floor work needs a mat; hands-and-feet work does not."""
    name = _name(ex)
    if HANDS_FEET_RE.search(name):
        return False
    steps = ex.get("instructions") or []
    for step in steps[:3]:  # the starting position is described first
        for sentence in step.split("."):
            surface = lying_surface(sentence)
            if surface == "support":
                return False
            if surface == "floor":
                return True
            if KNEEL_RE.search(sentence) or SIT_FLOOR_RE.search(sentence):
                return True
    if NAME_FLOOR_RE.search(name) and not SUPPORT_RE.search(" ".join(steps[:2])):
        return True
    return False


def propose_pattern(ex: dict) -> tuple[Pattern | None, list[str], list[str]]:
    name = _name(ex)
    primary = set(ex.get("primaryMuscles") or [])
    cat = ex.get("category")
    if cat == "stretching":
        return Pattern.mobility, ["category:stretching→mobility"], []
    if primary & NECK_MUSCLES:
        return Pattern.neck, ["muscle:neck→neck"], []
    if cat == "plyometrics":
        return Pattern.conditioning, ["category:plyometrics→conditioning"], []
    if cat == "cardio":  # #54: a duration-based modality; imported only through a reviewed entry
        return Pattern.cardio, ["category:cardio→cardio"], []
    hits: list[Pattern] = []
    for pattern, regex, gate, veto in PATTERN_RULES:
        if not re.search(regex, name, re.I):
            continue
        if veto and re.search(veto, name, re.I):
            continue
        if gate is not None and not primary & gate:
            continue
        if pattern not in hits:
            hits.append(pattern)
    if len(hits) == 1:
        return hits[0], [f"name→{hits[0].value}"], []
    if len(hits) > 1:
        return None, [], ["several patterns match: " + ", ".join(p.value for p in hits)]
    for muscle in ex.get("primaryMuscles") or []:
        if muscle in MUSCLE_FALLBACK:
            return MUSCLE_FALLBACK[muscle], [f"muscle:{muscle}→{MUSCLE_FALLBACK[muscle].value}"], []
    return None, [], ["no pattern rule matched"]


def propose_tags(
    ex: dict, pattern: Pattern | None, equipment: list[Equipment]
) -> tuple[list[Tag], list[str]]:
    name, text = _name(ex), _text(ex)
    tags: set[Tag] = set()
    rules: list[str] = []

    def add(tag: Tag, rule: str) -> None:
        if tag not in tags:
            tags.add(tag)
            rules.append(f"{tag.value}:{rule}")

    if pattern in (Pattern.push_vertical, Pattern.pull_vertical):
        add(Tag.overhead, "pattern")
    if OVERHEAD_RE.search(name):
        add(Tag.overhead, "name")
    elif pattern not in (Pattern.push_horizontal, Pattern.calves) and re.search(
        r"overhead|over your head|above your head", text, re.I
    ):
        add(Tag.overhead, "text")
    if JUMP_NAME_RE.search(name):
        add(Tag.jump, "name")
    elif ex.get("category") == "plyometrics" and JUMP_TEXT_RE.search(text):
        add(Tag.jump, "text")
    if Equipment.mat in equipment:
        add(Tag.floor, "mat_rule")
    if pattern in (Pattern.core, Pattern.mobility, None) and SPINAL_FLEXION_RE.search(name):
        add(Tag.spinal_flexion, "name")
    if ROTATION_RE.search(name):
        add(Tag.rotation, "name")
    elif pattern in (
        Pattern.core,
        Pattern.mobility,
        Pattern.conditioning,
    ) and ROTATION_CORE_RE.search(name):
        add(Tag.rotation, "name")
    elif ROTATION_TEXT_RE.search(text):
        add(Tag.rotation, "text")
    if SINGLE_LEG_RE.search(name):
        add(Tag.single_leg, "name")
    elif pattern in (
        Pattern.lunge,
        Pattern.hinge,
        Pattern.calves,
        Pattern.squat,
        Pattern.mobility,
        Pattern.conditioning,
    ) and SINGLE_LEG_TEXT_RE.search(text):
        add(Tag.single_leg, "text")
    if INVERTED_RE.search(name):
        add(Tag.inverted, "name")
    supported = re.search(
        r"bridge|thrust|superman|lying|seated|floor|hanging|incline|supported|bench", name, re.I
    )
    if re.search(r"\bbent\b|bent-", name, re.I):
        add(
            Tag.bent_over, "name"
        )  # "Bent Over …", "Bent-Knee …" rows and raises, however supported
    elif pattern in (
        Pattern.hinge,
        Pattern.pull_horizontal,
        Pattern.shoulders,
        Pattern.core,
        Pattern.arms,
        Pattern.push_vertical,
    ):
        if re.search(r"\brows?\b", name, re.I):
            if not ROW_SUPPORTED_RE.search(name) and BENT_TEXT_RE.search(text):
                add(Tag.bent_over, "row+bend")
        elif BENT_OVER_RE.search(name) and not supported:
            add(Tag.bent_over, "name")
        elif Equipment.mat in equipment or pattern in (Pattern.core, Pattern.push_vertical):
            pass  # floor work and presses are not bent-over standing work
        elif pattern == Pattern.hinge and not re.search(
            r"kickback|donkey|hydrant|curl|bridge|thrust|superman|lying|lift|hip[-_ ]extension",
            name,
            re.I,
        ):
            add(Tag.bent_over, "hinge")
        elif BENT_TEXT_RE.search(text) and not supported:
            add(Tag.bent_over, "text")
    order = list(Tag)
    return sorted(tags, key=order.index), rules


def propose(ex: dict, has_photos: bool) -> dict:
    """One annotation entry for a source exercise."""
    flags: list[str] = []
    if not ex.get("instructions"):
        flags.append("no instructions in the source")
    if not has_photos:
        flags.append("fewer than two photos at the pinned commit")
    if ex.get("category") == "olympic weightlifting":
        flags.append("olympic weightlifting: technical lift, out of planner scope")
    if ex.get("category") == "cardio":  # #54: reviewed-only, like the implements and machines
        flags.append("cardio modality: imported only through a reviewed annotation")
    equipment, eq_rules, eq_flags = propose_equipment(ex)
    pattern, pat_rules, pat_flags = propose_pattern(ex)
    tags, tag_rules = propose_tags(ex, pattern, equipment)
    flags += eq_flags + pat_flags
    entry = {
        "equipment": [e.value for e in equipment],
        "pattern": pattern.value if pattern else None,
        "tags": [t.value for t in tags],
        "source": "; ".join(eq_rules + pat_rules + tag_rules) or "no rule fired",
        "status": "flagged" if flags else "auto",
    }
    if flags:
        entry["reasons"] = flags
    return entry


def load_annotations(path: Path = ANNOTATIONS_FILE) -> dict:
    return json.loads(path.read_text())


def build_annotations(source: list[dict], photo_ids: set[str], previous: dict | None) -> dict:
    """Propose every entry; keep `reviewed` entries of the previous file verbatim."""
    reviewed = {
        sid: e
        for sid, e in ((previous or {}).get("entries") or {}).items()
        if e.get("status") == "reviewed"
    }
    entries: dict[str, dict] = {}
    for ex in sorted(source, key=lambda e: e["id"]):
        if ex["id"] in reviewed:
            entries[ex["id"]] = reviewed[ex["id"]]
        else:
            entries[ex["id"]] = propose(ex, ex["id"] in photo_ids)
    counts = Counter(e["status"] for e in entries.values())
    return {
        "version": ANNOTATIONS_VERSION,
        "rules_version": RULES_VERSION,
        "$comment": (
            "Annotation layer for yuhonas/free-exercise-db: one entry per source exercise at the "
            "pinned commit. equipment = every item that must be available (bodyweight implicit); "
            "pattern = primary movement pattern; tags = restriction tags a user can exclude. "
            "source = rules that fired, or 'reviewed'. status: reviewed (set by hand, never "
            "overwritten by the rules), auto (imported as proposed), flagged (never imported; "
            "see reasons). Regenerate with `python -m app.catalog.annotate propose`."
        ),
        "equipment_enum": [e.value for e in Equipment],
        "pattern_enum": [p.value for p in Pattern],
        "tag_enum": [t.value for t in Tag],
        "counts": dict(sorted(counts.items())),
        "entries": entries,
    }


def stats(source: list[dict], annotations: dict) -> dict:
    """How often the rules reproduce the reviewed entries (they are the only labelled set)."""
    by_id = {e["id"]: e for e in source}
    reviewed = {k: v for k, v in annotations["entries"].items() if v["status"] == "reviewed"}
    agree = Counter()
    diffs: list[dict] = []
    machines = {m.value for m in MACHINE_ITEMS} | {m.value for m in REVIEWED_ONLY_ITEMS}
    for sid, rev in reviewed.items():
        if set(rev["equipment"]) & machines or rev["source"] != "reviewed":
            # #50/#53: the rules never propose a machine or a reviewed-only implement, and the
            # #53 entries (source "reviewed:#53") were flagged by the rules by design: a human
            # decision was the point, so they say nothing about how well the rules reproduce one
            agree["machine_reviewed"] += 1
            continue
        prop = propose(by_id[sid], True)
        same_e = prop["equipment"] == rev["equipment"]
        same_p = prop["pattern"] == rev["pattern"]
        same_t = set(prop["tags"]) == set(rev["tags"])
        agree["equipment"] += same_e
        agree["pattern"] += same_p
        agree["tags"] += same_t
        agree["all"] += same_e and same_p and same_t
        agree["would_flag"] += prop["status"] == "flagged"
        if not (same_e and same_p and same_t):
            diffs.append({"id": sid, "reviewed": rev, "proposed": prop})
    scored = len(reviewed) - agree["machine_reviewed"]
    return {"reviewed": scored, "agree": dict(agree), "diffs": diffs}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("propose", "stats"):
        p = sub.add_parser(name)
        p.add_argument("--source", required=True, help="local copy of the pinned exercises.json")
        p.add_argument("--out", default=str(ANNOTATIONS_FILE))
    args = ap.parse_args(argv)
    source = json.loads(Path(args.source).read_bytes())
    photo_ids = {e["id"] for e in source if len(e.get("images") or []) >= 2}
    out = Path(args.out)
    previous = json.loads(out.read_text()) if out.exists() else None
    if args.cmd == "propose":
        doc = build_annotations(source, photo_ids, previous)
        out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        print(f"wrote {out}: {doc['counts']}")
    else:
        if previous is None:
            print("no annotations file yet", file=sys.stderr)
            return 1
        result = stats(source, previous)
        print(json.dumps({k: v for k, v in result.items() if k != "diffs"}, indent=2))
        for d in result["diffs"]:
            print(d["id"], "\n  reviewed:", d["reviewed"], "\n  proposed:", d["proposed"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

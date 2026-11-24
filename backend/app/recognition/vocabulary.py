"""The closed vocabulary the vision model may answer with (#77).

Every catalog equipment item except the implicit `bodyweight`, with the label the app shows and
a one-line description where the name alone could be read two ways (one pulley column versus two
facing columns, lying versus seated leg curl). The prompt lists exactly these ids; an answer that
names anything else is dropped and counted, never guessed at. Pure and offline.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.catalog.schema import Equipment


@dataclass(frozen=True)
class VocabItem:
    id: Equipment
    label: str
    description: str


# label, description — the labels mirror frontend/lib/equipment.ts EQUIPMENT_LABEL
_ITEMS: dict[Equipment, tuple[str, str]] = {
    Equipment.dumbbells: ("Dumbbells", "hand weights: a pair, a rack or a single one"),
    Equipment.bench: ("Bench", "a flat or adjustable weight bench"),
    Equipment.mat: ("Mat", "an exercise or yoga mat"),
    Equipment.kettlebells: ("Kettlebells", "one or more kettlebells"),
    Equipment.barbell: (
        "Barbell",
        "a straight bar with plates (a rack counts only together with a bar), not a Smith bar",
    ),
    Equipment.bands: ("Resistance bands", "elastic bands or loops"),
    Equipment.pull_up_bar: (
        "Pull-up bar",
        "a bar to hang from: doorway bar, rack-mounted bar or chin-up tower",
    ),
    Equipment.medicine_ball: ("Medicine ball", "a weighted ball, also wall balls and slam balls"),
    Equipment.exercise_ball: ("Exercise ball", "a large stability / Swiss ball"),
    Equipment.ez_curl_bar: ("E-Z curl bar", "a zig-zag curl bar with plates"),
    Equipment.foam_roller: ("Foam roller", "a foam cylinder for self-massage"),
    Equipment.lat_pulldown_machine: (
        "Lat pulldown machine",
        "a seated station with a knee pad and a bar on a high pulley",
    ),
    Equipment.seated_row_machine: (
        "Seated cable row machine",
        "a low-pulley seated row with a foot platform",
    ),
    Equipment.leg_press_machine: ("Leg press machine", "a seated or 45-degree sled leg press"),
    Equipment.leg_extension_machine: (
        "Leg extension machine",
        "seated, a pad on the shins, the knees extend",
    ),
    Equipment.leg_curl_machine: ("Lying leg curl machine", "a face-down (prone) leg curl"),
    Equipment.seated_leg_curl_machine: (
        "Seated leg curl machine",
        "an upright seat with a thigh pad, the heels curl under",
    ),
    Equipment.chest_press_machine: (
        "Chest press machine",
        "a seated flat chest press, weight stack or plate-loaded",
    ),
    Equipment.chest_fly_machine: ("Chest fly (pec deck) machine", "arm pads or handles that close"),
    Equipment.shoulder_press_machine: (
        "Shoulder press machine",
        "a seated overhead press machine",
    ),
    Equipment.arm_curl_machine: (
        "Arm curl machine",
        "a seated biceps curl machine, including the preacher type",
    ),
    Equipment.seated_dip_machine: (
        "Seated dip machine",
        "a seated dip / triceps press machine with a weight stack",
    ),
    Equipment.dip_station: (
        "Dip station (parallel bars)",
        "parallel dip bars, a chin/dip tower or an assisted dip machine",
    ),
    Equipment.smith_machine: ("Smith machine", "a barbell fixed on vertical rails"),
    Equipment.weight_plate: ("Weight plate", "loose plates, also on a plate tree"),
    Equipment.chains: ("Lifting chains", "heavy chains to hang on a bar"),
    Equipment.trap_bar: ("Trap (hex) bar", "a hexagonal bar you stand inside"),
    Equipment.suspension_trainer: (
        "Suspension trainer (straps)",
        "straps with handles anchored overhead (TRX type)",
    ),
    Equipment.gymnastic_rings: ("Gymnastic rings", "rings hung on straps"),
    Equipment.battle_rope: ("Battle rope", "a heavy rope anchored at its centre"),
    Equipment.climbing_rope: ("Climbing rope", "a rope hung from the ceiling"),
    Equipment.sled: ("Sled (with straps or handles)", "a push or drag sled"),
    Equipment.plyo_box: ("Plyo box", "a sturdy box to jump onto"),
    Equipment.cones: ("Cones or low hurdles", "agility cones or small hurdles"),
    Equipment.towel: ("Towel", "a towel"),
    Equipment.ab_roller: ("Ab roller", "an ab wheel with handles"),
    Equipment.wrist_roller: ("Wrist roller", "a handle with a cord and a hanging weight"),
    Equipment.balance_board: ("Balance board", "a wobble or balance board"),
    Equipment.heavy_bag: ("Heavy bag", "a punching bag"),
    Equipment.dip_belt: ("Dip belt (with a weight)", "a belt with a chain to hang a weight from"),
    Equipment.neck_harness: ("Neck harness", "a head harness with a hanging weight"),
    Equipment.atlas_stone: ("Atlas stone", "a large round concrete stone"),
    Equipment.axle_bar: ("Axle bar", "a thick-handled straight bar"),
    Equipment.keg: ("Keg", "a keg used as a weight"),
    Equipment.strongman_log: ("Strongman log", "a log bar with neutral handles"),
    Equipment.sandbag: ("Sandbag", "a training sandbag"),
    Equipment.tire: ("Tyre (to flip or hit)", "a large tyre"),
    Equipment.sledgehammer: ("Sledgehammer", "a sledgehammer"),
    Equipment.yoke: ("Yoke", "a frame carried on the shoulders"),
    Equipment.rickshaw_frame: (
        "Rickshaw frame",
        "a frame with handles for carries and deadlifts",
    ),
    Equipment.cable_station: (
        "Cable station (one adjustable pulley)",
        "ONE adjustable pulley column (a functional trainer used from one side counts)",
    ),
    Equipment.cable_crossover_station: (
        "Cable crossover station (two pulleys)",
        "TWO pulley columns facing each other, usually joined by a bridge",
    ),
    Equipment.hack_squat_machine: (
        "Hack squat machine",
        "an angled sled with shoulder pads, squatted standing",
    ),
    Equipment.standing_calf_raise_machine: (
        "Standing calf raise machine",
        "standing under shoulder pads, toes on a step",
    ),
    Equipment.seated_calf_raise_machine: (
        "Seated calf raise machine",
        "seated, a pad on the knees",
    ),
    Equipment.ab_crunch_machine: (
        "Ab crunch machine",
        "a seated crunch machine with a chest pad or handles",
    ),
    Equipment.triceps_extension_machine: (
        "Triceps extension machine",
        "a seated machine where the elbows extend down or forward",
    ),
    Equipment.incline_chest_press_machine: (
        "Incline chest press machine",
        "a pressing machine whose handles move up and forward",
    ),
    Equipment.decline_chest_press_machine: (
        "Decline chest press machine",
        "a pressing machine whose handles move down and forward",
    ),
    Equipment.high_row_machine: (
        "High row machine (plate-loaded)",
        "handles above the seat, pulled down and back",
    ),
    Equipment.lever_row_machine: (
        "Lever row machine (plate-loaded)",
        "handles at chest height with a chest pad",
    ),
    Equipment.t_bar_row_machine: (
        "T-bar row machine (chest-supported)",
        "a lever row done lying on a chest pad",
    ),
    Equipment.rear_delt_fly_machine: (
        "Rear delt fly machine (reverse pec deck)",
        "a fly machine used facing the pad; often the chest fly machine turned around",
    ),
    Equipment.standing_leg_curl_machine: (
        "Standing leg curl machine",
        "a one-leg curl done standing",
    ),
    Equipment.leverage_shrug_machine: (
        "Leverage shrug / deadlift machine",
        "a plate-loaded frame with handles at the sides",
    ),
    Equipment.glute_ham_developer: (
        "Glute-ham developer",
        "a GHD bench with a foot plate and rollers",
    ),
    Equipment.back_extension_bench: (
        "Back extension bench (hyperextension)",
        "a 45-degree or horizontal hyperextension bench / roman chair",
    ),
    Equipment.stationary_bike: (
        "Stationary bike (upright or recumbent)",
        "an upright, recumbent or spin bike",
    ),
    Equipment.treadmill: ("Treadmill", "a treadmill"),
    Equipment.elliptical: ("Elliptical trainer", "an elliptical cross trainer"),
    Equipment.rowing_machine: ("Rowing machine", "an indoor rower (ergometer)"),
    Equipment.stair_climber: ("Stair climber (stepper or stepmill)", "a stepper or stepmill"),
    Equipment.jump_rope: ("Jump rope", "a skipping rope"),
    Equipment.bicycle: ("Bicycle (to ride outside)", "a bicycle, not an exercise bike"),
    Equipment.skates: ("Skates", "inline or roller skates"),
    Equipment.outdoors: (
        "Outdoors (room to run, ride or skate)",
        "only when the photo clearly shows open space outside",
    ),
}

_expected = {e for e in Equipment if e is not Equipment.bodyweight}
if set(_ITEMS) != _expected:  # pragma: no cover - a programming error, caught at import time
    raise RuntimeError(
        f"vision vocabulary and Equipment differ: missing={_expected - set(_ITEMS)} "
        f"extra={set(_ITEMS) - _expected}"
    )

VOCABULARY: tuple[VocabItem, ...] = tuple(
    VocabItem(e, *_ITEMS[e]) for e in Equipment if e is not Equipment.bodyweight
)
BY_ID: dict[str, VocabItem] = {v.id.value: v for v in VOCABULARY}


def vocabulary_text() -> str:
    """The list as the prompt carries it: one line per id."""
    return "\n".join(f"- {v.id.value}: {v.label} — {v.description}" for v in VOCABULARY)

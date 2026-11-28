/**
 * Equipment words and the feasibility test the Locations tab and the plan form share.
 *
 * The counts here mirror the backend's selection filter (planner rules §2): an exercise is
 * available at a location when its level is allowed and every piece of equipment it needs is
 * there; bodyweight is always there.
 */
import { SELECTABLE_EQUIPMENT, type CatalogExercise, type Equipment, type UserLevel } from "./api";

export const EQUIPMENT_LABEL: Record<Equipment, string> = {
  bodyweight: "Bodyweight",
  dumbbells: "Dumbbells",
  bench: "Bench",
  mat: "Mat",
  kettlebells: "Kettlebells",
  barbell: "Barbell",
  bands: "Resistance bands",
  pull_up_bar: "Pull-up bar",
  medicine_ball: "Medicine ball",
  exercise_ball: "Exercise ball",
  ez_curl_bar: "E-Z curl bar",
  foam_roller: "Foam roller",
  lat_pulldown_machine: "Lat pulldown machine",
  seated_row_machine: "Seated cable row machine",
  leg_press_machine: "Leg press machine",
  leg_extension_machine: "Leg extension machine",
  leg_curl_machine: "Lying leg curl machine",
  seated_leg_curl_machine: "Seated leg curl machine",
  chest_press_machine: "Chest press machine",
  chest_fly_machine: "Chest fly (pec deck) machine",
  shoulder_press_machine: "Shoulder press machine",
  arm_curl_machine: "Arm curl machine",
  seated_dip_machine: "Seated dip machine",
  dip_station: "Dip station (parallel bars)",
  smith_machine: "Smith machine",
  weight_plate: "Weight plate",
  chains: "Lifting chains",
  trap_bar: "Trap (hex) bar",
  suspension_trainer: "Suspension trainer (straps)",
  gymnastic_rings: "Gymnastic rings",
  battle_rope: "Battle rope",
  climbing_rope: "Climbing rope",
  sled: "Sled (with straps or handles)",
  plyo_box: "Plyo box",
  cones: "Cones or low hurdles",
  towel: "Towel",
  ab_roller: "Ab roller",
  wrist_roller: "Wrist roller",
  balance_board: "Balance board",
  heavy_bag: "Heavy bag",
  dip_belt: "Dip belt (with a weight)",
  neck_harness: "Neck harness",
  atlas_stone: "Atlas stone",
  axle_bar: "Axle bar",
  keg: "Keg",
  strongman_log: "Strongman log",
  sandbag: "Sandbag",
  tire: "Tyre (to flip or hit)",
  sledgehammer: "Sledgehammer",
  yoke: "Yoke",
  rickshaw_frame: "Rickshaw frame",
  cable_station: "Cable station (one adjustable pulley)",
  cable_crossover_station: "Cable crossover station (two pulleys)",
  hack_squat_machine: "Hack squat machine",
  standing_calf_raise_machine: "Standing calf raise machine",
  seated_calf_raise_machine: "Seated calf raise machine",
  ab_crunch_machine: "Ab crunch machine",
  triceps_extension_machine: "Triceps extension machine",
  incline_chest_press_machine: "Incline chest press machine",
  decline_chest_press_machine: "Decline chest press machine",
  high_row_machine: "High row machine (plate-loaded)",
  lever_row_machine: "Lever row machine (plate-loaded)",
  t_bar_row_machine: "T-bar row machine (chest-supported)",
  rear_delt_fly_machine: "Rear delt fly machine (reverse pec deck)",
  standing_leg_curl_machine: "Standing leg curl machine",
  leverage_shrug_machine: "Leverage shrug / deadlift machine",
  glute_ham_developer: "Glute-ham developer",
  back_extension_bench: "Back extension bench (hyperextension)",
  stationary_bike: "Stationary bike (upright or recumbent)",
  treadmill: "Treadmill",
  elliptical: "Elliptical trainer",
  rowing_machine: "Rowing machine",
  stair_climber: "Stair climber (stepper or stepmill)",
  jump_rope: "Jump rope",
  bicycle: "Bicycle (to ride outside)",
  skates: "Skates",
  outdoors: "Outdoors (room to run, ride or skate)",
};

/** Keeps `base` as it is and appends what is new in `items`; bodyweight is never stored. */
export function mergeEquipment(base: Equipment[], items: Equipment[]): Equipment[] {
  const out = [...base];
  for (const item of items) {
    if (item !== "bodyweight" && !out.includes(item)) out.push(item);
  }
  return out;
}

/** Mirrors backend rules.LEVEL_ALLOWS: expert-tagged exercises are never prescribed. */
export const LEVEL_ALLOWS: Record<UserLevel, string[]> = {
  beginner: ["beginner"],
  intermediate: ["beginner", "intermediate"],
};

/** What the planner could pick with this equipment for this level (same test as the backend). */
export function feasibleWith(
  ex: CatalogExercise,
  equipment: Equipment[],
  level: UserLevel,
): boolean {
  return (
    LEVEL_ALLOWS[level].includes(ex.level) &&
    ex.equipment.every((e) => e === "bodyweight" || equipment.includes(e))
  );
}

export const countFeasible = (
  catalog: CatalogExercise[],
  equipment: Equipment[],
  level: UserLevel,
) => catalog.filter((ex) => feasibleWith(ex, equipment, level)).length;

/** "Dumbbells · Mat", or "Bodyweight only". */
export function gearWords(equipment: Equipment[]): string {
  const gear = equipment.filter((e) => e !== "bodyweight");
  return gear.length ? gear.map((e) => EQUIPMENT_LABEL[e]).join(" · ") : "Bodyweight only";
}

/**
 * The one-line version for a small card (issue #79): the first two items in words and how many
 * more there are, so "Chest press machine · Weight plate" + 2, or "Bodyweight only" + 0.
 */
export function gearSummary(equipment: Equipment[]): { shown: string; more: number } {
  const gear = equipment.filter((e) => e !== "bodyweight");
  if (!gear.length) return { shown: "Bodyweight only", more: 0 };
  return {
    shown: gear
      .slice(0, 2)
      .map((e) => EQUIPMENT_LABEL[e])
      .join(" · "),
    more: Math.max(0, gear.length - 2),
  };
}

/** "Bodyweight plus dumbbells, a bench and a mat." — the full kit in a sentence. */
export function gearSentence(equipment: Equipment[]): string {
  const gear = equipment.filter((e) => e !== "bodyweight").map((e) => EQUIPMENT_LABEL[e].toLowerCase());
  if (!gear.length) return "Bodyweight only.";
  const list = gear.length === 1 ? gear[0] : `${gear.slice(0, -1).join(", ")} and ${gear[gear.length - 1]}`;
  return `Bodyweight plus ${list}.`;
}

/** The single missing item that would unlock the most exercises, with the count it reaches. */
export function bestAddition(
  catalog: CatalogExercise[],
  equipment: Equipment[],
  level: UserLevel,
): { item: Equipment; count: number } | null {
  const missing = SELECTABLE_EQUIPMENT.filter((e) => !equipment.includes(e));
  const now = countFeasible(catalog, equipment, level);
  let best: { item: Equipment; count: number } | null = null;
  for (const item of missing) {
    const count = countFeasible(catalog, [...equipment, item], level);
    if (count > now && (!best || count > best.count)) best = { item, count };
  }
  return best;
}

/**
 * Limits (#87): plain words for the restriction tags, the count helpers the plan form and the
 * profile share, and the "what stays available" test that mirrors the backend filter.
 *
 * Body areas come from the API (`Catalog.body_areas`): the muscle strings they stand for are
 * never written down here.
 */
import type { BodyAreaOption, CatalogExercise, Equipment, RestrictionTag, UserLevel } from "./api";
import { feasibleWith } from "./equipment";

/** Plain words for the catalog's restriction tags, one to one. */
export const EASY_ON: { tag: RestrictionTag; label: string }[] = [
  { tag: "jump", label: "No jumping" },
  { tag: "floor", label: "No floor work" },
  { tag: "overhead", label: "Nothing overhead" },
  { tag: "rotation", label: "No twisting" },
  { tag: "bent_over", label: "No bending forward" },
  { tag: "spinal_flexion", label: "No crunching or curling" },
  { tag: "single_leg", label: "No balancing on one leg" },
  { tag: "inverted", label: "Nothing upside down" },
];

export const tagLabel = (tag: string) => EASY_ON.find((e) => e.tag === tag)?.label ?? tag;

export type Limits = {
  tags: RestrictionTag[];
  bodyAreas: string[];
  exerciseIds: string[];
};

export const limitCount = (l: Limits) => l.tags.length + l.bodyAreas.length + l.exerciseIds.length;

/** "3 today · 2 always", either half alone, or "" when nothing is chosen. */
export function limitsSummary(today: number, always: number): string {
  const parts: string[] = [];
  if (today > 0) parts.push(`${today} today`);
  if (always > 0) parts.push(`${always} always`);
  return parts.join(" · ");
}

/** The primary-muscle strings the chosen body areas cover, from the API's list. */
export function musclesOf(areas: string[], options: BodyAreaOption[]): Set<string> {
  const out = new Set<string>();
  for (const area of areas) {
    for (const m of options.find((o) => o.id === area)?.muscles ?? []) out.add(m);
  }
  return out;
}

/** Same test as the backend filter: not skipped, no excluded tag, no primary muscle rested. */
export function allowedBy(ex: CatalogExercise, limits: Limits, rested: Set<string>): boolean {
  return (
    !limits.exerciseIds.includes(ex.id) &&
    !ex.tags.some((t) => (limits.tags as string[]).includes(t)) &&
    !ex.primary_muscles.some((m) => rested.has(m))
  );
}

/** How many exercises the planner could pick at a location for this level, with and without the limits. */
export function availability(
  catalog: CatalogExercise[],
  equipment: Equipment[],
  level: UserLevel,
  limits: Limits,
  options: BodyAreaOption[],
): { kept: number; total: number } {
  const rested = musclesOf(limits.bodyAreas, options);
  const feasible = catalog.filter((ex) => feasibleWith(ex, equipment, level));
  return {
    kept: feasible.filter((ex) => allowedBy(ex, limits, rested)).length,
    total: feasible.length,
  };
}

/** The plan form's remembered choices (this browser only). The Locations tab preselects through it. */
export const PLAN_PREFS_KEY = "awp.plan-prefs";
export type PlanPrefs = { locationId?: number; minutes?: number };

export function readPlanPrefs(): PlanPrefs {
  try {
    return JSON.parse(window.localStorage.getItem(PLAN_PREFS_KEY) ?? "{}") as PlanPrefs;
  } catch {
    return {}; // private mode or blocked storage: the form simply starts from its defaults
  }
}

export function writePlanPrefs(prefs: PlanPrefs): void {
  try {
    window.localStorage.setItem(PLAN_PREFS_KEY, JSON.stringify(prefs));
  } catch {
    /* a convenience only */
  }
}

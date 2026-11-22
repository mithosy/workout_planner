/** Pure helpers behind the Today dashboard. All dates are local time; the API gives UTC instants. */
import type { HistoryItem, Location } from "./api";

/** Mirrors backend/app/stats.py: a session left open by mistake counts as at most this long. */
export const MAX_SESSION_MINUTES = 180;
/** The history endpoint's hard limit; comparisons that need older data say so instead of guessing. */
export const HISTORY_LIMIT = 20;

export type Timed = { started_at: string; completed_at: string };

export function sessionMinutes(s: Timed): number {
  const ms = new Date(s.completed_at).getTime() - new Date(s.started_at).getTime();
  return Math.min(Math.max(ms, 0) / 60_000, MAX_SESSION_MINUTES);
}

export const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
export function addDays(d: Date, n: number): Date {
  const x = new Date(d);
  x.setDate(x.getDate() + n);
  return x;
}
export const sameDay = (a: Date, b: Date) =>
  a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
/** Monday 00:00 of the week containing `d`. */
export function startOfWeek(d: Date): Date {
  const s = startOfDay(d);
  return addDays(s, -((s.getDay() + 6) % 7));
}

/** Active minutes of the sessions completed in [from, to). */
export function minutesBetween(items: HistoryItem[], from: Date, to: Date): number {
  return items
    .filter((s) => {
      const t = new Date(s.completed_at);
      return t >= from && t < to;
    })
    .reduce((n, s) => n + sessionMinutes(s), 0);
}

export type DayBucket = {
  date: Date;
  minutes: number;
  count: number;
  future: boolean;
  today: boolean;
};

/** Monday → Sunday of the current week. */
export function weekBuckets(items: HistoryItem[], now: Date): DayBucket[] {
  const monday = startOfWeek(now);
  const today = startOfDay(now);
  return Array.from({ length: 7 }, (_, i) => {
    const date = addDays(monday, i);
    const done = items.filter((s) => sameDay(new Date(s.completed_at), date));
    return {
      date,
      minutes: done.reduce((n, s) => n + sessionMinutes(s), 0),
      count: done.length,
      future: date > today,
      today: sameDay(date, today),
    };
  });
}

/** Consecutive days with a completed workout, ending today or (if today is still open) yesterday. */
export function streakDays(items: HistoryItem[], now: Date): number {
  const days = new Set(items.map((s) => startOfDay(new Date(s.completed_at)).getTime()));
  let day = startOfDay(now);
  if (!days.has(day.getTime())) day = addDays(day, -1);
  let n = 0;
  while (days.has(day.getTime())) {
    n += 1;
    day = addDays(day, -1);
  }
  return n;
}

/** True when the history list is complete back to `from` (so a comparison against it is fair). */
export function coversBackTo(items: HistoryItem[], from: Date): boolean {
  if (items.length < HISTORY_LIMIT) return true;
  const oldest = items[items.length - 1];
  return new Date(oldest.completed_at) < from;
}

export type Recommendation = { location: Location; reason: string };

/**
 * Where to train next: a transparent rule, not a model. Prefer a saved location other than the
 * last one used, and among those the one with the most equipment. The UI says it is a simple rule.
 */
export function recommendLocation(
  locations: Location[],
  last: HistoryItem | null,
): Recommendation | null {
  if (locations.length === 0) return null;
  const gearOf = (l: Location) => l.equipment.filter((e) => e !== "bodyweight");
  if (locations.length === 1) {
    return {
      location: locations[0],
      reason: "Your only saved location. Add another under Locations to get a suggestion between them.",
    };
  }
  const others = locations.filter((l) => l.name !== last?.location_name);
  const pool = others.length > 0 ? others : locations;
  const pick = [...pool].sort(
    (a, b) => gearOf(b).length - gearOf(a).length || a.name.localeCompare(b.name),
  )[0];
  const gear = gearOf(pick);
  const withGear = gear.length > 0 ? ` with ${gear.join(", ")}` : ", bodyweight only";
  const reason = last
    ? `You trained at ${last.location_name} last time. ${pick.name} is a change of scene${withGear}.`
    : `Your saved location with the most equipment${withGear}.`;
  return { location: pick, reason };
}

/** "<1" for a fraction of a minute, otherwise a whole number. */
export const wholeMinutes = (n: number) => (n > 0 && n < 1 ? "<1" : String(Math.round(n)));
export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

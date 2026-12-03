/**
 * The user's profile: name, main goal, default level, AI toggle and an optional photo.
 *
 * Since #72 it lives on the server (`GET/PUT /api/profile`) and follows the user between
 * devices. The copy this browser kept before #72 (`awp.profile` in localStorage) is imported
 * once, the first time a user without a saved server profile signs in, and then removed.
 */
import { useSyncExternalStore } from "react";
import {
  getProfile,
  putProfile,
  RESTRICTION_TAGS,
  type RestrictionTag,
  type ServerProfile,
  type UserLevel,
} from "./api";

export const GOALS = {
  fitness: "General fitness",
  strength: "Build strength",
  cardio: "Cardio fitness",
} as const;
export type Goal = keyof typeof GOALS;

export type Profile = {
  name: string;
  goal: Goal;
  level: UserLevel;
  /** Small square JPEG as a data URL, or null for an initials avatar. */
  photo: string | null;
  /** Let the AI reranker order exercises when a provider is configured (rules still validate). */
  ai: boolean;
  /** #87: limits for every workout — restriction tags, body areas to rest, exercise ids. */
  alwaysTags: RestrictionTag[];
  alwaysBodyAreas: string[];
  alwaysExerciseIds: string[];
};

export const DEFAULT_PROFILE: Profile = {
  name: "",
  goal: "fitness",
  level: "beginner",
  photo: null,
  ai: true,
  alwaysTags: [],
  alwaysBodyAreas: [],
  alwaysExerciseIds: [],
};
/** The pre-#72 browser copy; read once for the import, then deleted. */
export const PROFILE_KEY = "awp.profile";
export const NAME_MAX = 40;
/** Side of the stored photo in pixels; keeps the data URL around 10 KB. */
export const PHOTO_SIDE = 128;

type State = { profile: Profile; loaded: boolean };
const listeners = new Set<() => void>();
let state: State = { profile: DEFAULT_PROFILE, loaded: false };
const SERVER_STATE: State = state;
let loadedFor: number | null = null;

function emit(next: State) {
  state = next;
  listeners.forEach((l) => l());
}

function parseLegacy(raw: string | null): Profile | null {
  if (!raw) return null;
  try {
    const p = JSON.parse(raw) as Partial<Profile>;
    return {
      name: typeof p.name === "string" ? p.name.slice(0, NAME_MAX) : "",
      goal: p.goal && p.goal in GOALS ? p.goal : "fitness",
      level: p.level === "intermediate" ? "intermediate" : "beginner",
      photo: typeof p.photo === "string" && p.photo.startsWith("data:image/") ? p.photo : null,
      ai: p.ai !== false,
      alwaysTags: [],
      alwaysBodyAreas: [],
      alwaysExerciseIds: [],
    };
  } catch {
    return null;
  }
}

function readLegacy(): Profile | null {
  try {
    return parseLegacy(window.localStorage.getItem(PROFILE_KEY));
  } catch {
    return null; // private mode or blocked storage
  }
}

function clearLegacy(): void {
  try {
    window.localStorage.removeItem(PROFILE_KEY);
  } catch {
    /* nothing to clear */
  }
}

function fromServer(p: ServerProfile): Profile {
  return {
    name: p.display_name.slice(0, NAME_MAX),
    goal: p.goal,
    level: p.level,
    photo: p.photo,
    ai: p.ai,
    alwaysTags: (p.always_excluded_tags ?? []).filter((t) => RESTRICTION_TAGS.includes(t)),
    alwaysBodyAreas: p.always_excluded_body_areas ?? [],
    alwaysExerciseIds: p.always_excluded_exercise_ids ?? [],
  };
}

function toServer(p: Profile) {
  return {
    display_name: p.name,
    goal: p.goal,
    level: p.level,
    ai: p.ai,
    photo: p.photo,
    always_excluded_tags: p.alwaysTags,
    always_excluded_body_areas: p.alwaysBodyAreas,
    always_excluded_exercise_ids: p.alwaysExerciseIds,
  };
}

/**
 * Load the signed-in user's profile (called by the auth provider), importing the browser copy
 * the first time this user signs in without a saved profile. `null` = signed out: back to the
 * defaults.
 */
export async function syncProfile(userId: number | null): Promise<void> {
  if (userId === null) {
    loadedFor = null;
    if (state.loaded) emit({ profile: DEFAULT_PROFILE, loaded: false });
    return;
  }
  if (loadedFor === userId) return;
  let server = await getProfile();
  const legacy = readLegacy();
  if (!server.saved && legacy) server = await putProfile(toServer(legacy));
  clearLegacy();
  loadedFor = userId;
  emit({ profile: fromServer(server), loaded: true });
}

/** Save the profile to the account; resolves to what the server kept. */
export async function writeProfile(next: Profile): Promise<Profile> {
  const saved = fromServer(await putProfile(toServer(next)));
  emit({ profile: saved, loaded: true });
  return saved;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The current profile; the defaults during server rendering and until it has loaded. */
export function useProfile(): Profile {
  return useSyncExternalStore(subscribe, () => state, () => SERVER_STATE).profile;
}

/** The profile plus whether it has been loaded from the server yet (the form waits for it). */
export function useProfileState(): State {
  return useSyncExternalStore(subscribe, () => state, () => SERVER_STATE);
}

/** "Nayef Al Baloushi" → "NA"; "" → "". */
export function initials(name: string): string {
  return name
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0].toUpperCase())
    .join("");
}

/** Resize an image file to a PHOTO_SIDE square (centre crop) and return it as a JPEG data URL. */
export async function photoFromFile(file: File): Promise<string> {
  const bitmap = await createImageBitmap(file);
  const side = Math.min(bitmap.width, bitmap.height);
  const canvas = document.createElement("canvas");
  canvas.width = PHOTO_SIDE;
  canvas.height = PHOTO_SIDE;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Could not process the image");
  ctx.drawImage(
    bitmap,
    (bitmap.width - side) / 2,
    (bitmap.height - side) / 2,
    side,
    side,
    0,
    0,
    PHOTO_SIDE,
    PHOTO_SIDE,
  );
  bitmap.close();
  return canvas.toDataURL("image/jpeg", 0.85);
}

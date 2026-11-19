/**
 * The user's profile: name, main goal, default level and an optional photo.
 *
 * Stored in this browser only (localStorage). The backend has no profile table yet, so the
 * profile does not sync between devices and the planner does not read the goal; the UI says so.
 */
import { useSyncExternalStore } from "react";
import type { UserLevel } from "./api";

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
};

export const DEFAULT_PROFILE: Profile = {
  name: "",
  goal: "fitness",
  level: "beginner",
  photo: null,
  ai: true,
};
export const PROFILE_KEY = "awp.profile";
export const NAME_MAX = 40;
/** Side of the stored photo in pixels; keeps the data URL around 10 KB. */
export const PHOTO_SIDE = 128;

const listeners = new Set<() => void>();
let cached: Profile | null = null;

function parse(raw: string | null): Profile {
  if (!raw) return DEFAULT_PROFILE;
  try {
    const p = JSON.parse(raw) as Partial<Profile>;
    return {
      name: typeof p.name === "string" ? p.name.slice(0, NAME_MAX) : "",
      goal: p.goal && p.goal in GOALS ? p.goal : "fitness",
      level: p.level === "intermediate" ? "intermediate" : "beginner",
      photo: typeof p.photo === "string" && p.photo.startsWith("data:image/") ? p.photo : null,
      ai: p.ai !== false,
    };
  } catch {
    return DEFAULT_PROFILE;
  }
}

export function readProfile(): Profile {
  if (cached) return cached;
  try {
    cached = parse(window.localStorage.getItem(PROFILE_KEY));
  } catch {
    cached = DEFAULT_PROFILE; // private mode or blocked storage
  }
  return cached;
}

export function writeProfile(next: Profile): void {
  cached = next;
  try {
    window.localStorage.setItem(PROFILE_KEY, JSON.stringify(next));
  } catch {
    /* a convenience only: the in-memory copy still updates this page */
  }
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  const onStorage = (e: StorageEvent) => {
    if (e.key === PROFILE_KEY) {
      cached = null;
      listener();
    }
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

/** The current profile; the default during server rendering and before hydration. */
export function useProfile(): Profile {
  return useSyncExternalStore(subscribe, readProfile, () => DEFAULT_PROFILE);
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

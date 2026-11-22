/**
 * Exercise photos: two frames per exercise (start and end position) imported with the catalog
 * from yuhonas/free-exercise-db at its pinned commit, stored in the app database and served by
 * the backend (#35). Nothing is fetched from GitHub while the app runs.
 */
import { API_BASE_URL } from "./api";

export const EXERCISE_MEDIA_SOURCE = {
  name: "free-exercise-db",
  url: "https://github.com/yuhonas/free-exercise-db",
} as const;

/** The two frames for an exercise id such as "Air_Bike", served by this app's backend. */
export const exerciseFrames = (id: string): [string, string] => [
  `${API_BASE_URL}/api/exercises/${encodeURIComponent(id)}/images/0`,
  `${API_BASE_URL}/api/exercises/${encodeURIComponent(id)}/images/1`,
];

/**
 * Exercise photos come from the catalog's own source, yuhonas/free-exercise-db, which hosts two
 * frames per exercise (start and end position) under the same ids this app uses. They are loaded
 * from GitHub at view time and never copied into this repository (docs/dataset-and-scope.md).
 */
export const EXERCISE_MEDIA_SOURCE = {
  name: "free-exercise-db",
  url: "https://github.com/yuhonas/free-exercise-db",
} as const;

const BASE = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/exercises";

/** The two frames for an exercise id such as "Air_Bike". */
export const exerciseFrames = (id: string): [string, string] => [
  `${BASE}/${encodeURIComponent(id)}/0.jpg`,
  `${BASE}/${encodeURIComponent(id)}/1.jpg`,
];

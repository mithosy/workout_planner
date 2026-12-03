/**
 * Thin client for the FastAPI backend. The base URL is public configuration, not a secret.
 * Baked in at build time. Unset → the local backend; the empty string → relative URLs, i.e. the
 * API on the same origin as the page (the VPS deployment, deploy/vps, where Caddy routes /api/*).
 */
export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL === undefined
    ? "http://localhost:8000"
    : process.env.NEXT_PUBLIC_API_URL.trim().replace(/\/$/, "");

/**
 * Mirrors the backend `Equipment` enum, in its order (#2; kettlebells, barbell, bands from #44;
 * pull-up bar, medicine ball, exercise ball, E-Z curl bar, foam roller from #46; the specific
 * machines from #50, one per class the photo recognition can see).
 */
export const EQUIPMENT = [
  "bodyweight",
  "dumbbells",
  "bench",
  "mat",
  "kettlebells",
  "barbell",
  "bands",
  "pull_up_bar",
  "medicine_ball",
  "exercise_ball",
  "ez_curl_bar",
  "foam_roller",
  "lat_pulldown_machine",
  "seated_row_machine",
  "leg_press_machine",
  "leg_extension_machine",
  "leg_curl_machine",
  "seated_leg_curl_machine",
  "chest_press_machine",
  "chest_fly_machine",
  "shoulder_press_machine",
  "arm_curl_machine",
  "seated_dip_machine",
  "dip_station",
  "smith_machine",
  // #53: implements of the hand-reviewed import (free weights and small kit)
  "weight_plate",
  "chains",
  "trap_bar",
  "suspension_trainer",
  "gymnastic_rings",
  "battle_rope",
  "climbing_rope",
  "sled",
  "plyo_box",
  "cones",
  "towel",
  "ab_roller",
  "wrist_roller",
  "balance_board",
  "heavy_bag",
  "dip_belt",
  "neck_harness",
  // #53: strongman implements
  "atlas_stone",
  "axle_bar",
  "keg",
  "strongman_log",
  "sandbag",
  "tire",
  "sledgehammer",
  "yoke",
  "rickshaw_frame",
  // #53: more specific machines
  "cable_station",
  "cable_crossover_station",
  "hack_squat_machine",
  "standing_calf_raise_machine",
  "seated_calf_raise_machine",
  "ab_crunch_machine",
  "triceps_extension_machine",
  "incline_chest_press_machine",
  "decline_chest_press_machine",
  "high_row_machine",
  "lever_row_machine",
  "t_bar_row_machine",
  "rear_delt_fly_machine",
  "standing_leg_curl_machine",
  "leverage_shrug_machine",
  "glute_ham_developer",
  "back_extension_bench",
  // #54: cardio machines, kit and the outdoors flag
  "stationary_bike",
  "treadmill",
  "elliptical",
  "rowing_machine",
  "stair_climber",
  "jump_rope",
  "bicycle",
  "skates",
  "outdoors",
] as const;
export type Equipment = (typeof EQUIPMENT)[number];
/** Items the user can toggle; bodyweight is always available and never stored. */
export const SELECTABLE_EQUIPMENT = EQUIPMENT.filter((e) => e !== "bodyweight");
/** The machine group (#50, #53): shown under their own heading in the location sheet. */
export const MACHINE_EQUIPMENT: readonly Equipment[] = [
  ...EQUIPMENT.slice(EQUIPMENT.indexOf("lat_pulldown_machine"), EQUIPMENT.indexOf("weight_plate")),
  ...EQUIPMENT.slice(EQUIPMENT.indexOf("cable_station"), EQUIPMENT.indexOf("stationary_bike")),
];
/** Cardio (#54): the machines, kit and the outdoors flag that unlock the duration-based entries. */
export const CARDIO_EQUIPMENT: readonly Equipment[] = EQUIPMENT.slice(
  EQUIPMENT.indexOf("stationary_bike"),
);
/** Conditioning and strongman kit (#53): sleds, ropes, boxes, cones and the event implements. */
export const CONDITIONING_EQUIPMENT: readonly Equipment[] = [
  "suspension_trainer",
  "gymnastic_rings",
  "battle_rope",
  "climbing_rope",
  "sled",
  "plyo_box",
  "cones",
  "heavy_bag",
  ...EQUIPMENT.slice(EQUIPMENT.indexOf("atlas_stone"), EQUIPMENT.indexOf("cable_station")),
];

/** The signed-in account (#72). `must_change_password` is set after an admin reset. */
export type AuthUser = {
  id: number;
  username: string;
  display_name: string;
  role: "admin" | "member";
  must_change_password: boolean;
};
/** `configured` is false while no account exists (the first admin is not set up yet). */
export type AuthStatus = { authenticated: boolean; configured: boolean; user: AuthUser | null };

export type Location = {
  id: number;
  name: string;
  equipment: Equipment[];
  /** #62: the photo shown on cards (null until one is added) and how many the gallery holds. */
  cover_photo_id: number | null;
  photo_count: number;
};
export type LocationInput = { name: string; equipment: Equipment[] };

export type CatalogExercise = {
  id: string;
  name: string;
  level: "beginner" | "intermediate" | "expert";
  equipment: Equipment[];
  pattern: string;
  tags: string[];
  primary_muscles: string[];
  instructions: string[];
};
/** #87: a body area the user can rest, and the catalog primary-muscle strings it stands for. */
export type BodyAreaOption = { id: string; label: string; muscles: string[] };
export type Catalog = {
  provenance: { repository: string; commit: string; license: string; count: number };
  equipment_options: Equipment[];
  body_areas: BodyAreaOption[];
  exercises: CatalogExercise[];
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    credentials: "include",
    cache: "no-store",
    headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail)) {
        detail = body.detail
          .map((d: { msg?: string; loc?: unknown[] }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}`)
          .join("; ");
      }
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const getAuthStatus = () => request<AuthStatus>("/api/auth/status");
export const login = (username: string, password: string) =>
  request<AuthStatus>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
export const logout = () => request<AuthStatus>("/api/auth/logout", { method: "POST" });
/** Replaces the caller's password (#72); older cookies die, this browser gets a fresh one. */
export const changePassword = (current_password: string, new_password: string) =>
  request<AuthStatus>("/api/auth/change-password", {
    method: "POST",
    body: JSON.stringify({ current_password, new_password }),
  });

// ---- the user's profile, server-side since #72 (PR 2) ----
export type ProfileGoal = "fitness" | "strength" | "cardio";
export type ServerProfile = {
  display_name: string;
  goal: ProfileGoal;
  level: UserLevel;
  ai: boolean;
  /** A 128 px square JPEG as a data URL, or null for an initials avatar. */
  photo: string | null;
  /** False until the user saved once; the browser copy from before #72 is imported then. */
  saved: boolean;
  /** #87: limits for every workout; the server merges them into each generate call. */
  always_excluded_tags: RestrictionTag[];
  always_excluded_body_areas: string[];
  always_excluded_exercise_ids: string[];
};
export type ServerProfileInput = Omit<ServerProfile, "saved">;
export const getProfile = () => request<ServerProfile>("/api/profile");
export const putProfile = (body: ServerProfileInput) =>
  request<ServerProfile>("/api/profile", { method: "PUT", body: JSON.stringify(body) });

// ---- user management, admin role only (#72, PR 2); everyone else gets 404 ----
export type AdminUser = {
  id: number;
  username: string;
  display_name: string;
  role: "admin" | "member";
  is_active: boolean;
  must_change_password: boolean;
  created_at: string;
  last_login_at: string | null;
};
export const listUsers = () => request<AdminUser[]>("/api/admin/users");
export const createUser = (body: { username: string; display_name?: string; role?: "admin" | "member" }) =>
  request<{ user: AdminUser; temporary_password: string }>("/api/admin/users", {
    method: "POST",
    body: JSON.stringify(body),
  });
export const updateUser = (id: number, body: { is_active?: boolean; role?: "admin" | "member" }) =>
  request<AdminUser>(`/api/admin/users/${id}`, { method: "PATCH", body: JSON.stringify(body) });
export const resetUserPassword = (id: number) =>
  request<{ user: AdminUser; temporary_password: string }>(`/api/admin/users/${id}/reset-password`, {
    method: "POST",
  });
export const listLocations = () => request<Location[]>("/api/locations");
export const createLocation = (body: LocationInput) =>
  request<Location>("/api/locations", { method: "POST", body: JSON.stringify(body) });
export const updateLocation = (id: number, body: LocationInput) =>
  request<Location>(`/api/locations/${id}`, { method: "PUT", body: JSON.stringify(body) });
export const deleteLocation = (id: number) =>
  request<void>(`/api/locations/${id}`, { method: "DELETE" });
export const getCatalog = () => request<Catalog>("/api/exercises");

// ---- photo-based equipment recognition (issue #50) ----
export type RecognitionLabel = {
  label: string;
  kind: "equipment" | "ambiguous" | "unsupported";
  equipment: Equipment[];
  candidates: Equipment[];
  reason: string | null;
};
export type RecognitionInfo = {
  configured: boolean;
  provider: string;
  model_id: string;
  model_url: string;
  model_license: string;
  mapping_version: number;
  confidence_threshold: number;
  threshold_note: string;
  max_upload_bytes: number;
  accepted_types: string[];
  privacy_note: string;
  labels: RecognitionLabel[];
  /** #77: which recogniser(s) answer, and the providers that are configured (keys present). */
  mode: RecognitionMode;
  vision: VisionProviderInfo | null;
  roboflow: RoboflowProviderInfo | null;
};
export type RecognitionMode = "roboflow" | "vision" | "both" | "none";
export type VisionProviderInfo = {
  provider: string;
  vendor: string;
  model_id: string;
  prompt_version: string;
  vocabulary_size: number;
};
export type RoboflowProviderInfo = {
  model_id: string;
  model_url: string;
  model_license: string;
  mapping_version: number;
  classes: number;
};
/** Centre-based box in the frame of `RecognizeResponse.image`. */
export type DetectionBox = { x: number; y: number; width: number; height: number };
export type Detection = {
  id: number;
  label: string;
  confidence: number;
  /** Null when the vision model named the item without placing it (#77). */
  box: DetectionBox | null;
  kind: "equipment" | "ambiguous" | "unsupported" | "unknown";
};
export type Suggestion = {
  equipment: Equipment;
  confidence: number;
  detection_ids: number[];
  labels: string[];
  /** Which provider named it (#77). */
  source: "roboflow" | "vision" | "both";
  note: string | null;
};
export type Ambiguity = {
  detection_id: number;
  label: string;
  confidence: number;
  candidates: Equipment[];
  question: string;
  note: string | null;
};
export type RecognizeResponse = {
  provider: { name: string; model_id: string; inference_id: string | null; latency_ms: number };
  mapping_version: number;
  confidence_threshold: number;
  image: { width: number; height: number };
  detections: Detection[];
  suggestions: Suggestion[];
  ambiguous: Ambiguity[];
  unsupported: { detection_id: number; label: string; confidence: number; reason: string }[];
  unknown: { detection_id: number; label: string; confidence: number }[];
  below_threshold: number;
  /** #77: every provider call of this request, and answers outside the vocabulary. */
  providers: ProviderRun[];
  mode: RecognitionMode;
  dropped_unknown_ids: number;
  notes: string[];
};
export type ProviderRun = {
  name: string;
  model_id: string;
  latency_ms: number;
  inference_id: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  failed: string | null;
};
export const getRecognitionInfo = () => request<RecognitionInfo>("/api/equipment/recognition");
/** Multipart upload: the browser sets the boundary, so no JSON content type here. */
async function postForm<T>(path: string, form: FormData): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    body: form,
    credentials: "include",
    cache: "no-store",
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export function recognizeEquipment(photo: File): Promise<RecognizeResponse> {
  const form = new FormData();
  form.append("photo", photo, photo.name || "photo.jpg");
  return postForm<RecognizeResponse>("/api/equipment/recognize", form);
}

// ---- location photos (issue #62): a cover per location, a gallery fed by recognition ----

/** A detection kept with a recognition photo, in the stored image's frame (centre-based). */
export type SavedBox = {
  id: number;
  label: string;
  kind: string;
  confidence: number;
  x: number;
  y: number;
  width: number;
  height: number;
};
export type PhotoSource = "upload" | "recognition";
export type LocationPhoto = {
  id: number;
  location_id: number;
  source: PhotoSource;
  caption_items: Equipment[];
  detections: SavedBox[];
  width: number;
  height: number;
  is_cover: boolean;
  created_at: string;
};
export type PhotoMeta = {
  source?: PhotoSource;
  caption_items?: Equipment[];
  detections?: SavedBox[];
};
export const MAX_LOCATION_PHOTOS = 20;

export const listLocationPhotos = (locationId: number) =>
  request<LocationPhoto[]>(`/api/locations/${locationId}/photos`);
export function uploadLocationPhoto(
  locationId: number,
  photo: File,
  meta: PhotoMeta = {},
): Promise<LocationPhoto> {
  const form = new FormData();
  form.append("photo", photo, photo.name || "photo.jpg");
  form.append("source", meta.source ?? "upload");
  if (meta.caption_items?.length) form.append("caption_items", meta.caption_items.join(","));
  if (meta.detections?.length) form.append("detections", JSON.stringify(meta.detections));
  return postForm<LocationPhoto>(`/api/locations/${locationId}/photos`, form);
}
export const deleteLocationPhoto = (locationId: number, photoId: number) =>
  request<void>(`/api/locations/${locationId}/photos/${photoId}`, { method: "DELETE" });
export const setLocationCover = (locationId: number, photoId: number | null) =>
  request<{ id: number; cover_photo_id: number | null }>(`/api/locations/${locationId}/cover`, {
    method: "PUT",
    body: JSON.stringify({ photo_id: photoId }),
  });
/** The image itself; the browser sends the sign-in cookie with it like any other request. */
export const locationPhotoUrl = (locationId: number, photoId: number, size: "full" | "thumb") =>
  `${API_BASE_URL}/api/locations/${locationId}/photos/${photoId}/image?size=${size}`;

// ---- workout generation (issue #3) ----
export const TIME_PRESETS = [15, 20, 30, 45, 60] as const;
export const LEVELS = ["beginner", "intermediate"] as const;
export type UserLevel = (typeof LEVELS)[number];
export const RESTRICTION_TAGS = [
  "overhead",
  "jump",
  "floor",
  "spinal_flexion",
  "rotation",
  "single_leg",
  "inverted",
  "bent_over",
] as const;
export type RestrictionTag = (typeof RESTRICTION_TAGS)[number];

export type Goal = "general_strength" | "cardio";
export type GenerateRequest = {
  location_id: number;
  minutes: number;
  level: UserLevel;
  /** #54: a cardio session is one steady-state block after the warm-up. */
  goal?: Goal;
  /** #54: strength sessions may end with a 5–10 min cardio finisher when time allows. */
  cardio_block?: boolean;
  excluded_exercise_ids?: string[];
  excluded_tags?: RestrictionTag[];
  /** #87: body areas to rest (ids from the catalog's `body_areas`); primary muscles only. */
  excluded_body_areas?: string[];
  recent_sessions?: { exercise_ids: string[] }[];
  mode?: Mode;
  seed?: number;
  use_history?: boolean;
};

/** Suggested working weight (#39/#40): the progression rule's number, or the AI's within its band. */
export type LoadSuggestion = {
  weight_kg: number | null;
  change: "up" | "same" | "down" | "start";
  basis: string;
  source: "rules" | "ai";
  /** #90: what the weight is set on; fixes the step (free 1–2 kg, bar 2.5 kg, pin stack 5 kg). */
  gear: "free" | "bar" | "stack";
};

export type PlannedExercise = {
  exercise_id: string;
  name: string;
  pattern: string;
  level: string;
  equipment: Equipment[];
  sets: number;
  reps: number | null;
  hold_seconds: number | null;
  /** #54: cardio is prescribed as a duration; exactly one of reps / hold / duration is set. */
  duration_seconds?: number | null;
  rest_seconds: number;
  estimated_seconds: number;
  reason: string;
  instructions: string[];
  load: LoadSuggestion | null;
};

export type Plan = {
  level: string;
  minutes_budget: number;
  /** #54: a cardio session is one duration block; a strength plan may end with a cardio block. */
  kind?: "strength" | "cardio";
  warm_up: { minutes: number; suggestion: string; exercise_id: string | null };
  exercises: PlannedExercise[];
  time: {
    warm_up_seconds: number;
    work_seconds: number;
    rest_seconds: number;
    transition_seconds: number;
    total_seconds: number;
    budget_seconds: number;
  };
  estimated_minutes: number;
};

export type Mode = "rules" | "hybrid";
export type ActualMode = "rules" | "hybrid" | "rules_fallback";
export type AiInfo = {
  status: "not_requested" | "used" | "fallback";
  provider: string | null;
  model: string | null;
  prompt_version: string | null;
  fallback_reason: string | null;
  latency_ms: number | null;
  returned_ids: number;
  dropped_ids: string[];
  rationale: string | null;
};

export type GenerateResponse = {
  status: "plan" | "no_plan";
  requested_mode: Mode;
  actual_mode: ActualMode;
  ai: AiInfo;
  validator: { passed: boolean; violations: { rule: string; message: string }[] };
  filter_summary: Record<string, number>;
  explanation: string[];
  plan: Plan | null;
  no_plan: { reason_code: string; message: string; minimum_minutes: number | null } | null;
  history_sessions_used: number;
  /** #87: the limits the server merged in from the profile (drawn as fixed chips). */
  from_profile: {
    excluded_tags: RestrictionTag[];
    excluded_body_areas: string[];
    excluded_exercise_ids: string[];
  };
};

export const generateWorkout = (body: GenerateRequest) =>
  request<GenerateResponse>("/api/workouts/generate", { method: "POST", body: JSON.stringify(body) });

// ---- session logging and recent history (issue #5) ----
export type SetLog = {
  id: number;
  set_number: number;
  reps: number | null;
  hold_seconds: number | null;
  /** #54: the minutes actually done on a cardio block, in seconds. */
  duration_seconds?: number | null;
  weight_kg: number | null;
  effort: number | null;
  /** Measured by the exercise player; null for sets logged without a timer. */
  active_seconds: number | null;
  rest_seconds: number | null;
  logged_at: string;
};
export type SessionExercise = {
  id: number;
  exercise_id: string;
  name: string;
  position: number;
  /** The warm-up is one timed block (#42); a cardio block is timed and logged in minutes (#54). */
  role: "main" | "warm_up" | "cardio";
  sets: number;
  reps: number | null;
  hold_seconds: number | null;
  duration_seconds?: number | null;
  reason: string;
  note: string | null;
  /** Planned rest between sets, from the level's rule. */
  rest_seconds: number;
  completed_at: string | null;
  load: LoadSuggestion | null;
  set_logs: SetLog[];
};
export type WorkoutSession = {
  id: number;
  location_id: number;
  location_name: string;
  level: string;
  minutes: number;
  requested_mode: string;
  actual_mode: string;
  status: "started" | "completed";
  started_at: string;
  completed_at: string | null;
  exercises: SessionExercise[];
};
export type SessionStart = {
  location_id: number;
  level: UserLevel;
  minutes: number;
  requested_mode?: Mode;
  actual_mode?: ActualMode;
  exercises: {
    exercise_id: string;
    sets: number;
    reps: number | null;
    hold_seconds: number | null;
    duration_seconds?: number | null;
    reason: string;
    load?: LoadSuggestion | null;
    role?: "main" | "warm_up" | "cardio";
  }[];
};
export type SetInput = {
  set_number: number;
  reps?: number | null;
  hold_seconds?: number | null;
  duration_seconds?: number | null;
  weight_kg?: number | null;
  effort?: number | null;
  active_seconds?: number | null;
  rest_seconds?: number | null;
};
export type HistoryItem = {
  id: number;
  location_name: string;
  level: string;
  minutes: number;
  started_at: string;
  completed_at: string;
  exercise_count: number;
  sets_logged: number;
  /** #54: minutes logged on cardio blocks. */
  cardio_minutes?: number;
  exercises: { exercise_id: string; name: string; sets_logged: number }[];
};

/** Build the start-session payload from a generated plan (one-to-one with the plan). */
export function sessionFromPlan(
  locationId: number,
  level: UserLevel,
  result: GenerateResponse,
): SessionStart | null {
  if (!result.plan) return null;
  const { warm_up } = result.plan;
  // the warm-up is the session's first timed block when the planner picked a catalog exercise (#42)
  const warmUp: SessionStart["exercises"] = warm_up.exercise_id
    ? [
        {
          exercise_id: warm_up.exercise_id,
          sets: 1,
          reps: null,
          hold_seconds: warm_up.minutes * 60,
          reason: warm_up.suggestion,
          load: null,
          role: "warm_up",
        },
      ]
    : [];
  return {
    location_id: locationId,
    level,
    minutes: result.plan.minutes_budget,
    requested_mode: result.requested_mode,
    actual_mode: result.actual_mode,
    exercises: [
      ...warmUp,
      ...result.plan.exercises.map((e) => ({
        exercise_id: e.exercise_id,
        sets: e.sets,
        reps: e.reps,
        hold_seconds: e.hold_seconds,
        duration_seconds: e.duration_seconds ?? null,
        reason: e.reason,
        load: e.load,
        // a cardio block (#54) is timed and logged in minutes; everything else is a main exercise
        role: e.duration_seconds ? ("cardio" as const) : ("main" as const),
      })),
    ],
  };
}

export const startSession = (body: SessionStart) =>
  request<WorkoutSession>("/api/sessions", { method: "POST", body: JSON.stringify(body) });
export const getSession = (id: number) => request<WorkoutSession>(`/api/sessions/${id}`);
export const logSet = (sessionId: number, sessionExerciseId: number, body: SetInput) =>
  request<SetLog>(`/api/sessions/${sessionId}/exercises/${sessionExerciseId}/sets`, {
    method: "POST",
    body: JSON.stringify(body),
  });
export const setExerciseNote = (sessionId: number, sessionExerciseId: number, note: string) =>
  request<{ session_exercise_id: number; note: string | null }>(
    `/api/sessions/${sessionId}/exercises/${sessionExerciseId}/note`,
    { method: "PUT", body: JSON.stringify({ note }) },
  );
export const finishExercise = (sessionId: number, sessionExerciseId: number) =>
  request<{ session_exercise_id: number; completed_at: string }>(
    `/api/sessions/${sessionId}/exercises/${sessionExerciseId}/finish`,
    { method: "POST" },
  );
export const completeSession = (id: number) =>
  request<WorkoutSession>(`/api/sessions/${id}/complete`, { method: "POST" });
export const discardSession = (id: number) =>
  request<void>(`/api/sessions/${id}`, { method: "DELETE" });
/** Without a window: the last `limit` (≤ 20). With one: sessions completed in [from, to) (≤ 200). */
export const listHistory = (limit = 10, window?: { from: string; to: string }) => {
  const q = new URLSearchParams({ limit: String(limit) });
  if (window) {
    q.set("from", window.from);
    q.set("to", window.to);
  }
  return request<HistoryItem[]>(`/api/sessions?${q.toString()}`);
};

// ---- progress summary (issue #15) ----
export type WeekBucket = { week_start: string; sessions: number; sets: number };
export type Stats = {
  completed_sessions: number;
  sets_logged: number;
  total_volume_kg: number;
  total_minutes: number;
  /** #54: minutes logged on cardio blocks, and sessions with one. */
  cardio_minutes?: number;
  cardio_sessions?: number;
  sessions_last_7_days: number;
  sessions_last_30_days: number;
  average_effort: number | null;
  last_completed_at: string | null;
  first_completed_at: string | null;
  weeks: WeekBucket[];
  patterns: { pattern: string; sets: number }[];
  top_exercises: {
    exercise_id: string;
    name: string;
    sessions: number;
    sets: number;
    best_weight_kg: number | null;
  }[];
};
export const getStats = () => request<Stats>("/api/sessions/stats");

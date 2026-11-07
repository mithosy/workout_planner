/** Thin client for the FastAPI backend. The base URL is public configuration, not a secret. */

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "http://localhost:8000";

export const EQUIPMENT = ["bodyweight", "dumbbells", "bench", "mat"] as const;
export type Equipment = (typeof EQUIPMENT)[number];
/** Items the user can toggle; bodyweight is always available and never stored. */
export const SELECTABLE_EQUIPMENT = EQUIPMENT.filter((e) => e !== "bodyweight");

export type HealthResponse = {
  status: "ok" | "degraded";
  app: string;
  version: string;
  environment: string;
  database_ready: boolean;
};

export type AuthStatus = { gate_enabled: boolean; authenticated: boolean };

export type Location = { id: number; name: string; equipment: Equipment[] };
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
export type Catalog = {
  provenance: { repository: string; commit: string; license: string; count: number };
  equipment_options: Equipment[];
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

export const fetchHealth = (signal?: AbortSignal) =>
  request<HealthResponse>("/api/health", { signal });
export const getAuthStatus = () => request<AuthStatus>("/api/auth/status");
export const login = (secret: string) =>
  request<AuthStatus>("/api/auth/login", { method: "POST", body: JSON.stringify({ secret }) });
export const logout = () => request<AuthStatus>("/api/auth/logout", { method: "POST" });
export const listLocations = () => request<Location[]>("/api/locations");
export const createLocation = (body: LocationInput) =>
  request<Location>("/api/locations", { method: "POST", body: JSON.stringify(body) });
export const updateLocation = (id: number, body: LocationInput) =>
  request<Location>(`/api/locations/${id}`, { method: "PUT", body: JSON.stringify(body) });
export const deleteLocation = (id: number) =>
  request<void>(`/api/locations/${id}`, { method: "DELETE" });
export const getCatalog = () => request<Catalog>("/api/exercises");

// ---- workout generation (issue #3) ----
export const TIME_PRESETS = [20, 30, 45] as const;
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

export type GenerateRequest = {
  location_id: number;
  minutes: number;
  level: UserLevel;
  excluded_exercise_ids?: string[];
  excluded_tags?: RestrictionTag[];
  recent_sessions?: { exercise_ids: string[] }[];
  mode?: "rules" | "hybrid";
  seed?: number;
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
  rest_seconds: number;
  estimated_seconds: number;
  reason: string;
  instructions: string[];
};

export type Plan = {
  level: string;
  minutes_budget: number;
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

export type GenerateResponse = {
  status: "plan" | "no_plan";
  requested_mode: "rules" | "hybrid";
  actual_mode: "rules";
  validator: { passed: boolean; violations: { rule: string; message: string }[] };
  filter_summary: Record<string, number>;
  explanation: string[];
  plan: Plan | null;
  no_plan: { reason_code: string; message: string; minimum_minutes: number | null } | null;
};

export const generateWorkout = (body: GenerateRequest) =>
  request<GenerateResponse>("/api/workouts/generate", { method: "POST", body: JSON.stringify(body) });

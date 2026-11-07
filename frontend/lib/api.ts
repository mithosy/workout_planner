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

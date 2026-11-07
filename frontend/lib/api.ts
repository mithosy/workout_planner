/** Thin client for the FastAPI backend. The base URL is public configuration, not a secret. */

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "http://localhost:8000";

export type HealthResponse = {
  status: "ok" | "degraded";
  app: string;
  version: string;
  environment: string;
  database_ready: boolean;
};

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const res = await fetch(`${API_BASE_URL}/api/health`, { signal, cache: "no-store" });
  if (!res.ok) {
    throw new Error(`Backend responded with HTTP ${res.status}`);
  }
  return (await res.json()) as HealthResponse;
}

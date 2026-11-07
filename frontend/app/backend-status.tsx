"use client";

import { useEffect, useState } from "react";
import { API_BASE_URL, fetchHealth, type HealthResponse } from "@/lib/api";

type State =
  | { kind: "loading" }
  | { kind: "ok"; health: HealthResponse }
  | { kind: "error"; message: string };

export function BackendStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    fetchHealth(controller.signal)
      .then((health) => setState({ kind: "ok", health }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({ kind: "error", message: err instanceof Error ? err.message : String(err) });
      });
    return () => controller.abort();
  }, []);

  if (state.kind === "loading") {
    return <p>Checking backend at {API_BASE_URL}…</p>;
  }
  if (state.kind === "error") {
    return (
      <>
        <span className="status status-err">unreachable</span>
        <dl>
          <dt>API</dt>
          <dd>{API_BASE_URL}</dd>
          <dt>Error</dt>
          <dd>{state.message}</dd>
        </dl>
      </>
    );
  }
  const { health } = state;
  const cls = health.status === "ok" ? "status-ok" : "status-warn";
  return (
    <>
      <span className={`status ${cls}`}>{health.status}</span>
      <dl>
        <dt>API</dt>
        <dd>{API_BASE_URL}</dd>
        <dt>App</dt>
        <dd>
          {health.app} v{health.version}
        </dd>
        <dt>Environment</dt>
        <dd>{health.environment}</dd>
        <dt>Database</dt>
        <dd>{health.database_ready ? "ready" : "not ready"}</dd>
      </dl>
    </>
  );
}

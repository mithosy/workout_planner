"use client";

import type { ReactNode } from "react";
import { AccessGate } from "./access-gate";
import { useAuth } from "./auth-context";
import { ActivityIcon } from "./icons";

/**
 * While the access gate is on and nobody is signed in, every route shows this one screen instead
 * of the app (no header, no tabs, no data). With the gate off (local development without
 * AWP_ACCESS_SECRET) the app renders as before.
 */
export function RequireSignIn({ children }: { children: ReactNode }) {
  const { auth, setAuth, error } = useAuth();

  if (error) {
    return (
      <main className="signin-screen">
        <span className="brand">
          <ActivityIcon />
          Anywhere
        </span>
        <h1>Can&rsquo;t reach the backend.</h1>
        <p className="error" role="alert">
          {error}
        </p>
      </main>
    );
  }
  if (auth === null) {
    return (
      <main className="signin-screen" aria-busy="true">
        <p className="muted">Checking access…</p>
      </main>
    );
  }
  if (auth.gate_enabled && !auth.authenticated) {
    return (
      <main className="signin-screen">
        <span className="brand">
          <ActivityIcon />
          Anywhere
        </span>
        <span className="overline">Workout Plan Anywhere</span>
        <h1>Sign in to continue.</h1>
        <p className="subtitle">
          Your workouts, locations and progress are personal. Enter the access secret to open the
          app.
        </p>
        <div className="card">
          <AccessGate status={auth} onChange={setAuth} />
        </div>
      </main>
    );
  }
  return <>{children}</>;
}

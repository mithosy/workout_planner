"use client";

import type { ReactNode } from "react";
import { AccessGate } from "./access-gate";
import { useAuth } from "./auth-context";
import { ActivityIcon } from "./icons";

/**
 * While nobody is signed in, every route shows this one screen instead of the app (no header,
 * no tabs, no data). Since #72 every record belongs to a user, so there is no signed-out mode.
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
  if (!auth.authenticated) {
    return (
      <main className="signin-screen">
        <span className="brand">
          <ActivityIcon />
          Anywhere
        </span>
        <span className="overline">Workout Plan Anywhere</span>
        <h1>Sign in to continue.</h1>
        <p className="subtitle">
          Your workouts, locations and progress are personal. Sign in with the username and
          password your admin gave you.
        </p>
        <div className="card">
          <AccessGate status={auth} onChange={setAuth} />
        </div>
      </main>
    );
  }
  return <>{children}</>;
}

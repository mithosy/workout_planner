"use client";

import { useState } from "react";
import { ApiError, login, logout, type AuthStatus } from "@/lib/api";

type Props = { status: AuthStatus; onChange: (next: AuthStatus) => void };

/** Minimal single-user sign-in. Shown only when the backend's write gate is enabled. */
export function AccessGate({ status, onChange }: Props) {
  const [secret, setSecret] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!status.gate_enabled) return null;

  if (status.authenticated) {
    return (
      <p className="gate-row">
        <span className="status status-ok">signed in</span>
        <button
          type="button"
          className="btn btn-quiet"
          onClick={async () => onChange(await logout())}
        >
          Sign out
        </button>
      </p>
    );
  }

  return (
    <form
      className="gate-form"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          onChange(await login(secret));
          setSecret("");
        } catch (err) {
          setError(err instanceof ApiError ? err.message : "Could not sign in");
        } finally {
          setBusy(false);
        }
      }}
    >
      <label htmlFor="access-secret">Access secret (required to save changes)</label>
      <div className="row">
        <input
          id="access-secret"
          type="password"
          autoComplete="current-password"
          value={secret}
          onChange={(e) => setSecret(e.target.value)}
          required
        />
        <button type="submit" className="btn" disabled={busy || !secret}>
          Sign in
        </button>
      </div>
      {error && <p className="error">{error}</p>}
    </form>
  );
}

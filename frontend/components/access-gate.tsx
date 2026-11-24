"use client";

import { useState } from "react";
import { ApiError, login, type AuthStatus } from "@/lib/api";

type Props = { status: AuthStatus; onChange: (next: AuthStatus) => void };

/** Username + password sign-in (#72). Shown by `RequireSignIn` while nobody is signed in. */
export function AccessGate({ status, onChange }: Props) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!status.configured) {
    return (
      <p className="muted" role="status">
        No accounts exist yet. The server admin creates the first one by setting
        AWP_ADMIN_USERNAME and AWP_ADMIN_PASSWORD before the backend starts.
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
          onChange(await login(username, password));
          setPassword("");
        } catch (err) {
          setError(err instanceof ApiError ? err.message : "Could not sign in");
        } finally {
          setBusy(false);
        }
      }}
    >
      <label htmlFor="login-username">Username</label>
      <input
        id="login-username"
        type="text"
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        value={username}
        onChange={(e) => setUsername(e.target.value)}
        required
      />
      <label htmlFor="login-password">Password</label>
      <div className="row">
        <input
          id="login-password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        <button type="submit" className="btn" disabled={busy || !username || !password}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

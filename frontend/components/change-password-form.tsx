"use client";

import { useState } from "react";
import { ApiError, changePassword, type AuthStatus } from "@/lib/api";

export const PASSWORD_MIN = 10;

type Props = {
  /** The current password is a temporary one from the admin (first sign-in or after a reset). */
  temporary?: boolean;
  onChanged: (next: AuthStatus) => void;
};

/** Current + new + confirm; on success the backend re-issues this browser's cookie (#72). */
export function ChangePasswordForm({ temporary = false, onChanged }: Props) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const mismatch = confirm.length > 0 && next !== confirm;
  const ready = current.length > 0 && next.length >= PASSWORD_MIN && next === confirm;

  return (
    <form
      className="gate-form"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!ready) return;
        setBusy(true);
        setError(null);
        try {
          const status = await changePassword(current, next);
          setCurrent("");
          setNext("");
          setConfirm("");
          setDone(true);
          onChanged(status);
        } catch (err) {
          setError(err instanceof ApiError ? err.message : "Could not change the password");
        } finally {
          setBusy(false);
        }
      }}
    >
      <label htmlFor="pw-current">{temporary ? "Temporary password" : "Current password"}</label>
      <input
        id="pw-current"
        type="password"
        autoComplete="current-password"
        value={current}
        onChange={(e) => setCurrent(e.target.value)}
        required
      />
      <label htmlFor="pw-new">New password (at least {PASSWORD_MIN} characters)</label>
      <input
        id="pw-new"
        type="password"
        autoComplete="new-password"
        minLength={PASSWORD_MIN}
        value={next}
        onChange={(e) => setNext(e.target.value)}
        required
      />
      <label htmlFor="pw-confirm">Repeat the new password</label>
      <input
        id="pw-confirm"
        type="password"
        autoComplete="new-password"
        value={confirm}
        onChange={(e) => setConfirm(e.target.value)}
        aria-invalid={mismatch}
        required
      />
      {mismatch && <p className="error">The two passwords differ.</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="row">
        <button type="submit" className="btn" disabled={busy || !ready}>
          {busy ? "Saving…" : temporary ? "Set password and continue" : "Change password"}
        </button>
        {done && !temporary && (
          <span className="saved" role="status">
            Password changed ✓
          </span>
        )}
      </div>
    </form>
  );
}

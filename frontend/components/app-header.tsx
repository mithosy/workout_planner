"use client";

import Link from "next/link";
import { useState } from "react";
import { AccessGate } from "./access-gate";
import { useAuth } from "./auth-context";
import { ActivityIcon } from "./icons";

/** App header on every page: the logo on the left, the access control on the right. */
export function AppHeader() {
  const { auth, setAuth } = useAuth();
  const [open, setOpen] = useState(false);
  const gated = auth?.gate_enabled === true;
  const signedOut = gated && !auth.authenticated;

  return (
    <header className="app-header">
      <div className="app-header-row">
        <Link href="/" className="brand" aria-label="Workout Plan Anywhere, home">
          <ActivityIcon />
          Anywhere
        </Link>
        {gated &&
          (auth.authenticated ? (
            <AccessGate status={auth} onChange={setAuth} />
          ) : (
            <button
              type="button"
              className="btn btn-quiet btn-small"
              aria-expanded={open}
              aria-controls="access-panel"
              onClick={() => setOpen((o) => !o)}
            >
              {open ? "Cancel" : "Sign in"}
            </button>
          ))}
      </div>
      {signedOut && open && (
        <div id="access-panel" className="access-panel">
          <div className="card">
            <AccessGate
              status={auth}
              onChange={(next) => {
                setAuth(next);
                if (next.authenticated) setOpen(false);
              }}
            />
          </div>
        </div>
      )}
    </header>
  );
}

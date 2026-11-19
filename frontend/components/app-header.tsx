"use client";

import Link from "next/link";
import { useState } from "react";
import { AccessGate } from "./access-gate";
import { AccountMenu } from "./account-menu";
import { useAuth } from "./auth-context";
import { ActivityIcon } from "./icons";

/**
 * App header on every page: the logo on the left; on the right the avatar that opens the account
 * drawer, or a Sign in button (with a small panel) while the access gate is on and nobody is in.
 */
export function AppHeader() {
  const { auth, setAuth } = useAuth();
  const [open, setOpen] = useState(false);
  const signedOut = auth !== null && auth.gate_enabled && !auth.authenticated;

  return (
    <header className="app-header">
      <div className="app-header-row">
        <Link href="/" className="brand" aria-label="Workout Plan Anywhere, home">
          <ActivityIcon />
          Anywhere
        </Link>
        {auth &&
          (signedOut ? (
            <button
              type="button"
              className="btn btn-quiet btn-small"
              aria-expanded={open}
              aria-controls="access-panel"
              onClick={() => setOpen((o) => !o)}
            >
              {open ? "Cancel" : "Sign in"}
            </button>
          ) : (
            <AccountMenu auth={auth} onAuthChange={setAuth} />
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

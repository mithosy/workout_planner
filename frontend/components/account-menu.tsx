"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ApiError, logout, type AuthStatus } from "@/lib/api";
import { GOALS, useProfile } from "@/lib/profile";
import { Avatar } from "./avatar";
import { CloseIcon, LogOutIcon, PencilIcon, UserIcon } from "./icons";

type Props = { auth: AuthStatus; onAuthChange: (next: AuthStatus) => void };

/** The avatar in the header; tapping it slides in the account drawer (Edit profile, Sign out). */
export function AccountMenu({ auth, onAuthChange }: Props) {
  const profile = useProfile();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const canSignOut = auth.authenticated;
  const who = profile.name || auth.user?.display_name || "Your profile";

  // Close when the route changes (state adjusted during render, per the React docs).
  const [seenPath, setSeenPath] = useState(pathname);
  if (pathname !== seenPath) {
    setSeenPath(pathname);
    setOpen(false);
  }

  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const close = () => {
    setOpen(false);
    buttonRef.current?.focus();
  };

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        className="avatar-btn"
        aria-label="Account menu"
        aria-expanded={open}
        aria-controls="account-drawer"
        onClick={() => setOpen((o) => !o)}
      >
        <Avatar profile={profile} size={36} />
      </button>
      <div className={`drawer-backdrop ${open ? "open" : ""}`} onClick={close} aria-hidden="true" />
      <aside
        id="account-drawer"
        className={`drawer ${open ? "open" : ""}`}
        role="dialog"
        aria-modal={open}
        aria-label="Account"
        inert={!open}
      >
        <div className="drawer-head">
          <Avatar profile={profile} size={52} />
          <div className="drawer-who">
            <strong>{who}</strong>
            <span className="muted">
              {auth.user ? `@${auth.user.username} · ` : ""}
              {GOALS[profile.goal]} · {profile.level}
            </span>
          </div>
          <button ref={closeRef} type="button" className="icon-btn" aria-label="Close menu" onClick={close}>
            <CloseIcon />
          </button>
        </div>
        <div className="drawer-menu">
          <Link href="/profile" className="drawer-item" onClick={() => setOpen(false)}>
            <PencilIcon />
            Edit profile
          </Link>
          {auth.user?.role === "admin" && (
            <Link href="/admin" className="drawer-item" onClick={() => setOpen(false)}>
              <UserIcon />
              Manage users
            </Link>
          )}
          {canSignOut && (
            <button
              type="button"
              className="drawer-item"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setError(null);
                try {
                  onAuthChange(await logout());
                  setOpen(false);
                } catch (err) {
                  setError(err instanceof ApiError ? err.message : "Could not sign out");
                } finally {
                  setBusy(false);
                }
              }}
            >
              <LogOutIcon />
              {busy ? "Signing out…" : "Sign out"}
            </button>
          )}
        </div>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <p className="muted drawer-note">
          {profile.photo
            ? "Your profile is saved to your account."
            : "Add a photo under Edit profile; it follows you between devices."}
        </p>
      </aside>
    </>
  );
}

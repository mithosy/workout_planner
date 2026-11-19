"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { getAuthStatus, type AuthStatus } from "@/lib/api";

/**
 * One sign-in state for the whole app. The header owns the control; pages read `auth` and
 * reload their personal data when it changes. `auth` is null until the backend has answered.
 */
type AuthContextValue = {
  auth: AuthStatus | null;
  setAuth: (next: AuthStatus) => void;
  error: string | null;
};

const AuthContext = createContext<AuthContextValue>({
  auth: null,
  setAuth: () => {},
  error: null,
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    getAuthStatus()
      .then((a) => {
        if (active) setAuth(a);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Could not reach the backend");
      });
    return () => {
      active = false;
    };
  }, []);

  return <AuthContext.Provider value={{ auth, setAuth, error }}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);

/** Personal data may be read: the gate is off, or the user is signed in. False while unknown. */
export const canRead = (auth: AuthStatus | null): boolean =>
  auth !== null && (!auth.gate_enabled || auth.authenticated);

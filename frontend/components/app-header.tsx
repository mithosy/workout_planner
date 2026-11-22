"use client";

import Link from "next/link";
import { AccountMenu } from "./account-menu";
import { useAuth } from "./auth-context";
import { ActivityIcon } from "./icons";

/**
 * App header on every page: the logo on the left, the avatar that opens the account drawer on the
 * right. It only renders once `RequireSignIn` has let the app through, so there is no signed-out
 * state to show here.
 */
export function AppHeader() {
  const { auth, setAuth } = useAuth();
  return (
    <header className="app-header">
      <div className="app-header-row">
        <Link href="/" className="brand" aria-label="Workout Plan Anywhere, home">
          <ActivityIcon />
          Anywhere
        </Link>
        {auth && <AccountMenu auth={auth} onAuthChange={setAuth} />}
      </div>
    </header>
  );
}

"use client";

import { useAuth } from "@/components/auth-context";
import { ChangePasswordForm } from "@/components/change-password-form";

/** The "Change password" card on the profile page; the header's auth state picks up the result. */
export function ChangePasswordCard() {
  const { setAuth } = useAuth();
  return (
    <div className="card">
      <ChangePasswordForm onChanged={setAuth} />
    </div>
  );
}

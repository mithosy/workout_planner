import { ChangePasswordCard } from "./change-password-card";
import { ProfileForm } from "./profile-form";

export const metadata = { title: "Edit profile — Workout Plan Anywhere" };

export default function ProfilePage() {
  return (
    <main>
      <span className="overline">Your profile</span>
      <h1>Make it yours.</h1>
      <p className="subtitle">
        Your name and photo appear in the header and the greeting. Saved to your account, so they
        follow you between devices, as are the limits that apply to every workout. The planner
        does not read your goal yet.
      </p>
      <ProfileForm />
      <h2>Change password</h2>
      <p className="muted">Signs you out everywhere else; this browser stays signed in.</p>
      <ChangePasswordCard />
    </main>
  );
}

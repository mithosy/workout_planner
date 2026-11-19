import { ProfileForm } from "./profile-form";

export const metadata = { title: "Edit profile — Workout Plan Anywhere" };

export default function ProfilePage() {
  return (
    <main>
      <span className="overline">Your profile</span>
      <h1>Make it yours.</h1>
      <p className="subtitle">
        Your name and photo appear in the header and the greeting. Saved in this browser only: the
        server keeps no profile yet, and the planner does not read your goal yet.
      </p>
      <ProfileForm />
    </main>
  );
}

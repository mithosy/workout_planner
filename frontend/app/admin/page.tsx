import { AdminUsers } from "./admin-users";

export const metadata = { title: "Manage users — Workout Plan Anywhere" };

/** Admin role only (#72): everyone else sees the app's not-found page, the API answers 404. */
export default function AdminPage() {
  return (
    <main>
      <span className="overline">Admin</span>
      <h1>Manage users.</h1>
      <p className="subtitle">
        Create accounts, hand over the temporary password out of band, deactivate or reset when
        needed. Nobody here can see anyone else&rsquo;s workouts, you included.
      </p>
      <AdminUsers />
    </main>
  );
}

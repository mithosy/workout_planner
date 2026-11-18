import { LocationsManager } from "./locations-manager";

export const metadata = { title: "Locations — Workout Plan Anywhere" };

export default function LocationsPage() {
  return (
    <main>
      <h1>Locations &amp; equipment</h1>
      <p className="subtitle">Tell the planner what you have where. Bodyweight is always available.</p>
      <LocationsManager />
    </main>
  );
}

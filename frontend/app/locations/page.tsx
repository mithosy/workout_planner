import { LocationsManager } from "./locations-manager";

export const metadata = { title: "Locations — Workout Plan Anywhere" };

export default function LocationsPage() {
  return (
    <main>
      <h1>Where you train.</h1>
      <p className="subtitle">
        The planner only picks what you can do there. Bodyweight always counts.
      </p>
      <LocationsManager />
    </main>
  );
}

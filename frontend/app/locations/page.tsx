import Link from "next/link";
import { LocationsManager } from "./locations-manager";

export const metadata = { title: "Locations — AI Workout Planner" };

export default function LocationsPage() {
  return (
    <main>
      <p className="crumbs">
        <Link href="/">← Home</Link>
      </p>
      <h1>Locations &amp; equipment</h1>
      <p className="subtitle">Tell the planner what you have where. Bodyweight is always available.</p>
      <LocationsManager />
    </main>
  );
}

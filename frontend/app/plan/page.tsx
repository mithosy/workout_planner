import Link from "next/link";
import { PlanForm } from "./plan-form";

export const metadata = { title: "Generate a workout — AI Workout Planner" };

export default function PlanPage() {
  return (
    <main>
      <p className="crumbs">
        <Link href="/">← Home</Link> · <Link href="/locations">Locations</Link>
      </p>
      <h1>Generate a workout</h1>
      <p className="subtitle">
        Rules-based plan from your equipment, time and level. Passing the checks means
        rule-compliant, not medical advice.
      </p>
      <PlanForm />
    </main>
  );
}

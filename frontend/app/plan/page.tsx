import { PlanForm } from "./plan-form";

export const metadata = { title: "Generate a workout — AI Workout Planner" };

export default function PlanPage() {
  return (
    <main>
      <h1>Generate a workout</h1>
      <p className="subtitle">
        Rules-based plan from your equipment, time and level. Passing the checks means
        rule-compliant, not medical advice.
      </p>
      <PlanForm />
    </main>
  );
}

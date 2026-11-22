import { TodayDashboard } from "./today-dashboard";

/** Today: the dashboard from the design handoff. "Start workout" leads to the plan form. */
export default function HomePage() {
  return (
    <main className="today">
      <TodayDashboard />
    </main>
  );
}

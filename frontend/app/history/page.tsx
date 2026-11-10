import { HistoryList } from "./history-list";

export const metadata = { title: "Recent history — AI Workout Planner" };

export default function HistoryPage() {
  return (
    <main>
      <h1>Recent history</h1>
      <p className="subtitle">
        Your progress and last completed workouts. The planner uses the three most recent to vary
        the next plan.
      </p>
      <HistoryList />
    </main>
  );
}

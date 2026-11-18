import { HistoryList } from "./history-list";

export const metadata = { title: "Progress — Workout Plan Anywhere" };

export default function HistoryPage() {
  return (
    <main>
      <span className="overline">Your progress</span>
      <h1>See what&rsquo;s changing.</h1>
      <p className="subtitle">
        Totals, weekly activity and your last completed workouts. The planner uses the three most
        recent to vary the next plan.
      </p>
      <HistoryList />
    </main>
  );
}

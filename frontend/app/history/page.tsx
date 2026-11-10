import Link from "next/link";
import { HistoryList } from "./history-list";

export const metadata = { title: "Recent history — AI Workout Planner" };

export default function HistoryPage() {
  return (
    <main>
      <p className="crumbs">
        <Link href="/">← Home</Link> · <Link href="/plan">Generate</Link>
      </p>
      <h1>Recent history</h1>
      <p className="subtitle">
        Your progress and last completed workouts. The planner uses the three most recent to vary
        the next plan.
      </p>
      <HistoryList />
    </main>
  );
}

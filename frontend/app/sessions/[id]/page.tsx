import Link from "next/link";
import { SessionLogger } from "./session-logger";

export const metadata = { title: "Log your workout — AI Workout Planner" };

export default async function SessionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const sessionId = Number(id);
  return (
    <main>
      <p className="crumbs">
        <Link href="/">← Home</Link> · <Link href="/plan">Generate</Link> ·{" "}
        <Link href="/history">History</Link>
      </p>
      <h1>Log your workout</h1>
      <p className="subtitle">Record what you actually did; saved sets survive a refresh.</p>
      {Number.isInteger(sessionId) && sessionId > 0 ? (
        <SessionLogger id={sessionId} />
      ) : (
        <p className="error">Invalid session id.</p>
      )}
    </main>
  );
}

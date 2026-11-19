import { BackLink } from "@/components/back-link";
import { SessionLogger } from "./session-logger";

export const metadata = { title: "Log your workout — Workout Plan Anywhere" };

export default async function SessionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const sessionId = Number(id);
  return (
    <main>
      <BackLink fallback="/history" />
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

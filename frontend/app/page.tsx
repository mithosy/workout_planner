import { BackendStatus } from "./backend-status";

export default function HomePage() {
  return (
    <main>
      <h1>AI Workout Planner</h1>
      <p className="subtitle">Workout plan anywhere — lean MVP skeleton</p>

      <section className="card" aria-labelledby="backend-heading">
        <h2 id="backend-heading">Backend</h2>
        <BackendStatus />
      </section>

      <section className="card" aria-labelledby="journey-heading">
        <h2 id="journey-heading">MVP journey</h2>
        <ol className="journey">
          <li className="todo">Choose a location and tick its equipment (issue #2)</li>
          <li className="todo">Pick time, experience level and exclusions; generate a workout (issue #3)</li>
          <li className="todo">Optional AI reranking with rules fallback (issue #4)</li>
          <li className="todo">Log sets and see recent history (issue #5)</li>
        </ol>
      </section>
    </main>
  );
}

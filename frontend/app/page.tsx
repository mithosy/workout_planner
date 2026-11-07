import Link from "next/link";
import { BackendStatus } from "./backend-status";
import { CatalogSummary } from "./catalog-summary";

export default function HomePage() {
  return (
    <main>
      <h1>AI Workout Planner</h1>
      <p className="subtitle">Workout plan anywhere — lean MVP</p>

      <section className="card" aria-labelledby="journey-heading">
        <h2 id="journey-heading">MVP journey</h2>
        <ol className="journey">
          <li>
            <Link href="/locations">Choose a location and tick its equipment</Link>
          </li>
          <li>
            <Link href="/plan">Pick time, experience level and exclusions; generate a workout</Link>
          </li>
          <li>
            <Link href="/plan">Optionally let an AI model order the exercises; rules always win</Link>
          </li>
          <li>
            <Link href="/history">Log sets during the workout and review recent history</Link>
          </li>
        </ol>
      </section>

      <section className="card" aria-labelledby="catalog-heading">
        <h2 id="catalog-heading">Exercise catalog</h2>
        <CatalogSummary />
      </section>

      <section className="card" aria-labelledby="backend-heading">
        <h2 id="backend-heading">Backend</h2>
        <BackendStatus />
      </section>
    </main>
  );
}

import { BackendStatus } from "./backend-status";
import { CatalogSummary } from "./catalog-summary";
import { HomeGlance } from "./home-glance";
import { PlanForm } from "./plan/plan-form";

/** Home follows the original plan's flow: choose today's place → time → generate → start. */
export default function HomePage() {
  return (
    <main>
      <h1>Workout Plan Anywhere</h1>
      <p className="subtitle">Pick where you are and how long you have. Start in a minute.</p>

      <PlanForm compact />
      <HomeGlance />

      <details className="card about">
        <summary>About this build</summary>
        <h2 id="catalog-heading">Exercise catalog</h2>
        <CatalogSummary />
        <h2 id="backend-heading">Backend</h2>
        <BackendStatus />
      </details>
    </main>
  );
}

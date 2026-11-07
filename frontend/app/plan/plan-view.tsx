import type { GenerateResponse } from "@/lib/api";

const mins = (s: number) => `${Math.round((s / 60) * 10) / 10} min`;

type Props = {
  result: GenerateResponse;
  canStart?: boolean;
  starting?: boolean;
  startError?: string | null;
  onStart?: () => void;
};

export function PlanView({ result, canStart = false, starting = false, startError, onStart }: Props) {
  const modeNote =
    result.requested_mode === result.actual_mode
      ? `mode: ${result.actual_mode}`
      : `requested ${result.requested_mode}, used ${result.actual_mode}`;

  if (result.status === "no_plan" || !result.plan) {
    return (
      <section className="card no-plan" aria-live="polite">
        <h2>No feasible workout</h2>
        <p>{result.no_plan?.message}</p>
        {result.no_plan?.minimum_minutes && (
          <p className="muted">Try at least {result.no_plan.minimum_minutes} minutes.</p>
        )}
        <details>
          <summary>Why</summary>
          <ul>
            {result.explanation.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </details>
        <p className="muted">{modeNote}</p>
      </section>
    );
  }

  const { plan } = result;
  return (
    <section className="card" aria-live="polite">
      <h2>
        Your workout{" "}
        <span className="status status-ok">
          {plan.estimated_minutes} / {plan.minutes_budget} min
        </span>
      </h2>
      <p className="muted">
        {modeNote} · rule-compliant: {result.validator.passed ? "yes" : "no"} · level {plan.level}
        {result.history_sessions_used > 0 &&
          ` · varied against your last ${result.history_sessions_used} session${
            result.history_sessions_used === 1 ? "" : "s"
          }`}
      </p>

      {onStart && (
        <div className="row">
          <button type="button" className="btn" disabled={!canStart || starting} onClick={onStart}>
            {starting ? "Starting…" : "Start this workout"}
          </button>
          {!canStart && <span className="muted">Sign in above to log sets.</span>}
          {startError && (
            <span className="error" role="alert">
              {startError}
            </span>
          )}
        </div>
      )}

      <div className="exercise">
        <strong>Warm-up — {plan.warm_up.minutes} min</strong>
        <p>{plan.warm_up.suggestion}</p>
      </div>

      <ol className="exercise-list">
        {plan.exercises.map((ex, i) => (
          <li key={ex.exercise_id} className="exercise">
            <strong>
              {i + 1}. {ex.name}
            </strong>
            <p>
              {ex.sets} × {ex.reps !== null ? `${ex.reps} reps` : `${ex.hold_seconds}s hold`} · rest{" "}
              {ex.rest_seconds}s · ≈{mins(ex.estimated_seconds)}
              {ex.equipment.length ? ` · ${ex.equipment.join(", ")}` : " · no equipment"}
            </p>
            <p className="muted">Why: {ex.reason}</p>
            <details>
              <summary>How to do it</summary>
              <ol>
                {ex.instructions.map((step, j) => (
                  <li key={j}>{step}</li>
                ))}
              </ol>
            </details>
          </li>
        ))}
      </ol>

      <dl>
        <dt>Warm-up</dt>
        <dd>{mins(plan.time.warm_up_seconds)}</dd>
        <dt>Work</dt>
        <dd>{mins(plan.time.work_seconds)}</dd>
        <dt>Rest</dt>
        <dd>{mins(plan.time.rest_seconds)}</dd>
        <dt>Transitions</dt>
        <dd>{mins(plan.time.transition_seconds)}</dd>
        <dt>Total</dt>
        <dd>{mins(plan.time.total_seconds)} of {mins(plan.time.budget_seconds)}</dd>
      </dl>
      <details>
        <summary>How this was chosen</summary>
        <ul>
          {result.explanation.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}

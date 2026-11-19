import { ExerciseFigure } from "@/components/exercise-figure";
import type { AiInfo, GenerateResponse } from "@/lib/api";
import { EXERCISE_MEDIA_SOURCE } from "@/lib/exercise-media";
import { youtubeGuideUrl } from "@/lib/links";

const mins = (s: number) => `${Math.round((s / 60) * 10) / 10} min`;

type Props = {
  result: GenerateResponse;
  canStart?: boolean;
  starting?: boolean;
  startError?: string | null;
  onStart?: () => void;
};

export function PlanView({ result, canStart = false, starting = false, startError, onStart }: Props) {
  // tolerate a backend that predates #4 (no `ai` block) instead of crashing the page
  const ai: AiInfo = result.ai ?? {
    status: "not_requested",
    provider: null,
    model: null,
    prompt_version: null,
    fallback_reason: null,
    latency_ms: null,
    returned_ids: 0,
    dropped_ids: [],
    rationale: null,
  };
  const modeNote =
    result.actual_mode === "hybrid"
      ? `mode: AI reranking (${ai.provider}, ${ai.model}), validated by the rules`
      : result.actual_mode === "rules_fallback"
        ? `mode: fallback to rules — AI unavailable (${ai.fallback_reason ?? "unknown"})`
        : result.requested_mode === "hybrid"
          ? "mode: rules (backend without AI support)"
          : "mode: rules only";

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
        <p className="muted">
          <span className={`status ${result.actual_mode === "rules_fallback" ? "status-warn" : "status-ok"}`}>
            {result.actual_mode.replace("_", " ")}
          </span>{" "}
          {modeNote}
        </p>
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
        <span className={`status ${result.actual_mode === "rules_fallback" ? "status-warn" : "status-ok"}`}>
          {result.actual_mode.replace("_", " ")}
        </span>{" "}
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

      {ai.status === "used" && ai.rationale && (
        <p className="muted">AI rationale: {ai.rationale}</p>
      )}
      {ai.dropped_ids.length > 0 && (
        <p className="muted">
          The model proposed {ai.dropped_ids.length} id(s) outside the feasible list; they were
          dropped by the rules.
        </p>
      )}

      <div className="exercise">
        <strong>Warm-up — {plan.warm_up.minutes} min</strong>
        <p>{plan.warm_up.suggestion}</p>
      </div>

      <ol className="exercise-list">
        {plan.exercises.map((ex, i) => (
          <li key={ex.exercise_id} className="exercise">
            <div className="exercise-head">
              <ExerciseFigure id={ex.exercise_id} name={ex.name} size="small" />
              <strong>
                {i + 1}. {ex.name}
              </strong>
            </div>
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
            <a
              className="guide-link"
              href={youtubeGuideUrl(ex.name)}
              target="_blank"
              rel="noopener noreferrer"
            >
              Guide on YouTube ↗
            </a>
          </li>
        ))}
      </ol>
      <p className="muted media-credit">
        Photos:{" "}
        <a href={EXERCISE_MEDIA_SOURCE.url} target="_blank" rel="noopener noreferrer">
          {EXERCISE_MEDIA_SOURCE.name}
        </a>
        , the catalog&rsquo;s source, shipped with the app.
      </p>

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

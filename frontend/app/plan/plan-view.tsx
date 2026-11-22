"use client";

import { BodyMap } from "@/components/body-map";
import { ExerciseFigure } from "@/components/exercise-figure";
import { CheckIcon, PlayIcon, ShuffleIcon, SparkIcon } from "@/components/icons";
import type { AiInfo, CatalogExercise, GenerateResponse, PlannedExercise } from "@/lib/api";
import { youtubeGuideUrl } from "@/lib/links";

const mins = (s: number) => `${Math.round((s / 60) * 10) / 10} min`;
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

type Props = {
  result: GenerateResponse;
  /** The catalog, for muscles and names the plan itself does not carry. */
  catalog?: CatalogExercise[];
  canStart?: boolean;
  starting?: boolean;
  startError?: string | null;
  onStart?: () => void;
  onReshuffle?: () => void;
  reshuffling?: boolean;
};

const NO_AI: AiInfo = {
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

/** The two chips of the time card: the rules verdict and, in plain words, who ordered the plan. */
function ModeChips({ result }: { result: GenerateResponse }) {
  const ordering =
    result.actual_mode === "hybrid"
      ? { text: "Ordered by AI", ai: true }
      : result.actual_mode === "rules_fallback"
        ? { text: "Ordered by the rules · AI not available", ai: false }
        : result.requested_mode === "hybrid"
          ? { text: "Ordered by the rules · AI not set up", ai: false }
          : { text: "Ordered by the rules", ai: false };
  return (
    <div className="mode-chips">
      <span className={`mode-chip ${result.validator.passed ? "mode-chip-ok" : "mode-chip-warn"}`}>
        <CheckIcon />
        {result.validator.passed ? "Rules checked" : "Rules check failed"}
      </span>
      <span className={`mode-chip ${ordering.ai ? "mode-chip-ai" : ""}`}>
        {ordering.ai && <SparkIcon />}
        {ordering.text}
      </span>
    </div>
  );
}

const isCardio = (ex: PlannedExercise) => ex.duration_seconds != null;
function prescription(ex: PlannedExercise): string {
  if (isCardio(ex)) return `${Math.round((ex.duration_seconds ?? 0) / 60)} min`;
  return ex.reps !== null ? `${ex.sets} × ${ex.reps}` : `${ex.sets} × ${ex.hold_seconds}s`;
}
function prescriptionUnit(ex: PlannedExercise): string {
  if (isCardio(ex)) return "steady pace";
  return ex.reps !== null ? "sets × reps" : "sets × hold";
}

export function PlanView({
  result,
  catalog = [],
  canStart = false,
  starting = false,
  startError,
  onStart,
  onReshuffle,
  reshuffling = false,
}: Props) {
  const ai: AiInfo = result.ai ?? NO_AI; // tolerate a backend that predates #4
  const byId = new Map(catalog.map((c) => [c.id, c]));
  const technical = [
    `Requested ${result.requested_mode}, ran ${result.actual_mode.replace("_", " ")}`,
    ai.provider && ai.model ? `${ai.provider} · ${ai.model}` : null,
    ai.fallback_reason ? `AI unavailable: ${ai.fallback_reason}` : null,
    ai.dropped_ids.length
      ? `${plural(ai.dropped_ids.length, "AI suggestion")} outside the feasible list dropped by the rules`
      : null,
    `Rule check: ${result.validator.passed ? "passed" : "failed"}`,
  ].filter(Boolean) as string[];

  if (result.status === "no_plan" || !result.plan) {
    return (
      <section className="card no-plan" aria-live="polite">
        <span className="overline">Your plan</span>
        <h2 className="plan-title">No feasible workout.</h2>
        <p>{result.no_plan?.message}</p>
        {result.no_plan?.minimum_minutes && (
          <p className="muted">Try at least {result.no_plan.minimum_minutes} minutes.</p>
        )}
        <ModeChips result={result} />
        <details className="plan-details">
          <summary>Why</summary>
          <ul>
            {result.explanation.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
            {technical.map((line) => (
              <li key={line} className="muted">
                {line}
              </li>
            ))}
          </ul>
        </details>
      </section>
    );
  }

  const { plan } = result;
  const strength = plan.exercises.filter((e) => !isCardio(e));
  const cardioBlock = plan.exercises.find(isCardio);
  const sets = strength.map((e) => e.sets);
  const setsText =
    plan.kind === "cardio" && cardioBlock
      ? `${Math.round((cardioBlock.duration_seconds ?? 0) / 60)} min steady`
      : Math.min(...sets) === Math.max(...sets)
        ? `${sets[0]} sets each${cardioBlock ? " + cardio" : ""}`
        : `${Math.min(...sets)}–${Math.max(...sets)} sets${cardioBlock ? " + cardio" : ""}`;

  // time card: five segments of the budget, in seconds
  const t = plan.time;
  const spare = Math.max(0, t.budget_seconds - t.total_seconds);
  const segments = [
    { key: "warm", label: "Warm-up", seconds: t.warm_up_seconds },
    { key: "work", label: "Work", seconds: t.work_seconds },
    { key: "rest", label: "Rest", seconds: t.rest_seconds },
    { key: "move", label: "Moving between", seconds: t.transition_seconds },
    { key: "spare", label: "Spare", seconds: spare },
  ];
  const minutesOf = (s: number) => Math.round(s / 60);

  // body map: how many chosen exercises target each primary muscle
  const counts: Record<string, number> = {};
  for (const ex of plan.exercises) {
    for (const m of byId.get(ex.exercise_id)?.primary_muscles ?? []) counts[m] = (counts[m] ?? 0) + 1;
  }
  const muscles = Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const warmUp = plan.warm_up.exercise_id ? byId.get(plan.warm_up.exercise_id) : undefined;

  return (
    <section className="plan-result" aria-live="polite">
      <header className="plan-head">
        <span className="overline">Your plan</span>
        <h2 className="plan-title">{plan.kind === "cardio" ? "Your cardio session." : "Your workout."}</h2>
        <p className="muted">
          {plan.kind === "cardio" ? cardioBlock?.name : plural(plan.exercises.length, "exercise")} ·{" "}
          {setsText} · {plan.level}
        </p>
      </header>

      <section className="card time-card" aria-labelledby="time-card-heading">
        <div className="row-between">
          <span className="label" id="time-card-heading">
            Time
          </span>
          <span className="muted">
            <strong className="time-big">{plan.estimated_minutes}</strong> of {plan.minutes_budget} min
          </span>
        </div>
        <div
          className="time-bar"
          role="img"
          aria-label={`${plan.estimated_minutes} of ${plan.minutes_budget} minutes planned: ${segments
            .map((s) => `${minutesOf(s.seconds)} ${s.label.toLowerCase()}`)
            .join(", ")}`}
        >
          {segments.map((s) => (
            <span key={s.key} className={`time-seg time-seg-${s.key}`} style={{ flexGrow: s.seconds }} />
          ))}
        </div>
        <ul className="time-legend">
          {segments.map((s) => (
            <li key={s.key}>
              <span className={`time-dot time-seg-${s.key}`} aria-hidden="true" />
              {s.label} {minutesOf(s.seconds)}
            </li>
          ))}
        </ul>
        <ModeChips result={result} />
        {ai.status === "used" && ai.rationale && <p className="muted ai-why">Why this order: {ai.rationale}</p>}
      </section>

      <section className="rec body-card" aria-labelledby="body-heading">
        <span className="overline" id="body-heading">
          Today works
        </span>
        <div className="body-row">
          <BodyMap counts={counts} className="body-map" />
          <ul className="muscle-list">
            {muscles.length === 0 && <li className="muted">Muscle details not available</li>}
            {muscles.slice(0, 5).map(([m, n], i) => (
              <li key={m}>
                <span>{m}</span>
                <strong>{i === 0 ? plural(n, "exercise") : n}</strong>
              </li>
            ))}
          </ul>
        </div>
        <p>
          Main muscles of the exercises chosen
          {result.history_sessions_used > 0 &&
            `; varied against your last ${plural(result.history_sessions_used, "session")}`}
          .
        </p>
      </section>

      {onStart && (
        <>
          <button type="button" className="btn btn-primary plan-start" disabled={!canStart || starting} onClick={onStart}>
            <PlayIcon />
            {starting ? "Starting…" : "Start this workout"}
          </button>
          {startError && (
            <p className="error" role="alert">
              {startError}
            </p>
          )}
        </>
      )}
      {onReshuffle && (
        <button type="button" className="btn btn-quiet reshuffle" disabled={reshuffling} onClick={onReshuffle}>
          <ShuffleIcon />
          {reshuffling ? "Building another…" : "Not quite right? Reshuffle"}
        </button>
      )}

      <section className="warmup-card" aria-label="Warm-up">
        {warmUp && <ExerciseFigure id={warmUp.id} name={warmUp.name} size="thumb" />}
        <div className="warmup-text">
          <span className="overline">Warm-up · {plan.warm_up.minutes} min</span>
          <strong>{warmUp ? warmUp.name : "Easy movement"}</strong>
          <span className="muted">{plan.warm_up.suggestion}</span>
        </div>
      </section>

      <ol className="exercise-list plan-list">
        {plan.exercises.map((ex, i) => {
          const cat = byId.get(ex.exercise_id);
          const gear = ex.equipment.length ? ex.equipment.join(", ") : "no equipment";
          return (
            <li key={ex.exercise_id} className="exercise ex-card">
              <div className="ex-top">
                <ExerciseFigure id={ex.exercise_id} name={ex.name} size="small" />
                <div className="ex-title">
                  <span className="overline">
                    {i + 1} of {plan.exercises.length}
                  </span>
                  <strong>{ex.name}</strong>
                  <div className="ex-tags">
                    {(cat?.primary_muscles ?? []).slice(0, 2).map((m) => (
                      <span key={m} className="tag">
                        {m}
                      </span>
                    ))}
                    <span className="tag tag-muted">{gear}</span>
                  </div>
                </div>
              </div>
              <p className="muted ex-why">{ex.reason}</p>
              <div className="ex-cells">
                <div>
                  <strong>{prescription(ex)}</strong>
                  <span>{prescriptionUnit(ex)}</span>
                </div>
                {isCardio(ex) ? (
                  <div>
                    <strong>{plan.kind === "cardio" ? "session" : "finisher"}</strong>
                    <span>cardio block</span>
                  </div>
                ) : ex.load ? (
                  <div>
                    <strong>{ex.load.weight_kg !== null ? `${ex.load.weight_kg} kg` : "your pick"}</strong>
                    <span>{ex.load.source === "ai" ? "AI suggests" : "suggested"}</span>
                  </div>
                ) : (
                  <div>
                    <strong>{ex.rest_seconds} s</strong>
                    <span>rest</span>
                  </div>
                )}
                <div>
                  <strong>≈{mins(ex.estimated_seconds)}</strong>
                  <span>in total</span>
                </div>
              </div>
              {ex.load && <p className="muted ex-load">{ex.load.basis}</p>}
              <div className="ex-links">
                <details className="ex-howto">
                  <summary>How to do it</summary>
                  <ol>
                    {ex.instructions.map((step, j) => (
                      <li key={j}>{step}</li>
                    ))}
                  </ol>
                </details>
                <a className="guide-link" href={youtubeGuideUrl(ex.name)} target="_blank" rel="noopener noreferrer">
                  Guide on YouTube ↗
                </a>
              </div>
            </li>
          );
        })}
      </ol>

      <details className="plan-details">
        <summary>How this was chosen</summary>
        <ul>
          {result.explanation.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
        <p className="muted">{technical.join(" · ")}</p>
        <dl>
          <dt>Warm-up</dt>
          <dd>{mins(t.warm_up_seconds)}</dd>
          <dt>Work</dt>
          <dd>{mins(t.work_seconds)}</dd>
          <dt>Rest</dt>
          <dd>{mins(t.rest_seconds)}</dd>
          <dt>Moving between</dt>
          <dd>{mins(t.transition_seconds)}</dd>
          <dt>Total</dt>
          <dd>
            {mins(t.total_seconds)} of {mins(t.budget_seconds)}
          </dd>
        </dl>
      </details>
    </section>
  );
}

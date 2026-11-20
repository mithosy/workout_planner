"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { canRead, useAuth } from "@/components/auth-context";
import { ExerciseFigure } from "@/components/exercise-figure";
import {
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  PauseIcon,
  PlayIcon,
  SkipBackIcon,
  SkipForwardIcon,
} from "@/components/icons";
import {
  ApiError,
  completeSession,
  discardSession,
  finishExercise,
  getSession,
  logSet,
  setExerciseNote,
  type SessionExercise,
  type SetLog,
  type WorkoutSession,
} from "@/lib/api";
import { youtubeGuideUrl } from "@/lib/links";

function describe(err: unknown): string {
  if (err instanceof ApiError) return err.status === 401 ? "Sign in to log workouts." : err.message;
  return err instanceof Error ? err.message : "Something went wrong";
}

const EFFORTS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] as const;
const FEELINGS = ["Too easy", "About right", "Too hard"] as const;
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const clock = (ms: number, ceil = false) => {
  const s = Math.max(0, (ceil ? Math.ceil : Math.floor)(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
const planText = (ex: SessionExercise) =>
  `${ex.sets} × ${ex.reps !== null ? `${ex.reps} reps` : `${ex.hold_seconds}s hold`}`;
const setText = (l: SetLog) =>
  [
    l.reps !== null ? `${l.reps} reps` : `${l.hold_seconds}s hold`,
    l.weight_kg !== null ? `${l.weight_kg} kg` : null,
    l.effort !== null ? `effort ${l.effort}/10` : null,
  ]
    .filter(Boolean)
    .join(" · ");
const timeText = (l: SetLog) =>
  l.active_seconds === null
    ? "timing not recorded"
    : `${clock(l.active_seconds * 1000)} active · ${clock((l.rest_seconds ?? 0) * 1000)} rest`;

// ---------------------------------------------------------------------------------------------
// Timer model for one exercise (design handoff §Exercise player): per-set active and rest time,
// paused time never counted, Back erases the previous set, only timed sets are saved.
// ---------------------------------------------------------------------------------------------
type SetTime = { workMs: number; restMs: number };
type Clock = "ready" | "work" | "work-paused" | "rest" | "rest-paused";
type Timer = { setIndex: number; logs: SetTime[]; clock: Clock; runningAt: number };
const FRESH: Timer = { setIndex: 0, logs: [], clock: "ready", runningAt: 0 };

function settled(t: Timer, restLimitMs: number, now = Date.now()): SetTime[] {
  const logs = t.logs.map((l) => ({ ...l }));
  if ((t.clock === "work" || t.clock === "rest") && t.runningAt) {
    const i = t.clock === "rest" ? t.setIndex - 1 : t.setIndex;
    while (logs.length <= i) logs.push({ workMs: 0, restMs: 0 });
    const delta = Math.max(0, now - t.runningAt);
    if (t.clock === "rest") logs[i].restMs = Math.min(restLimitMs, logs[i].restMs + delta);
    else logs[i].workMs += delta;
  }
  return logs;
}

// ---------------------------------------------------------------------------------------------

type View = { kind: "overview" } | { kind: "player"; id: number } | { kind: "review"; id: number; logs: SetTime[] } | { kind: "done"; id: number };

export function SessionLogger({ id }: { id: number }) {
  const router = useRouter();
  const { auth } = useAuth();
  const allowed = canRead(auth);
  const [session, setSession] = useState<WorkoutSession | null>(null);
  const [view, setView] = useState<View>({ kind: "overview" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!allowed) return;
    let active = true;
    getSession(id)
      .then((data) => {
        if (!active) return;
        setError(null);
        setSession(data);
      })
      .catch((err: unknown) => {
        if (active) setError(describe(err));
      });
    return () => {
      active = false;
    };
  }, [id, allowed]);

  const editable = session?.status === "started";
  const logged = session?.exercises.reduce((n, ex) => n + ex.set_logs.length, 0) ?? 0;
  const done = session?.exercises.filter((ex) => ex.completed_at !== null).length ?? 0;
  const current = session?.exercises.find((ex) => view.kind !== "overview" && ex.id === view.id) ?? null;

  const reload = async () => setSession(await getSession(id));

  if (auth?.gate_enabled && !auth.authenticated) {
    return <p className="muted">This workout is personal: sign in (top right) to log it.</p>;
  }
  if (error && !session) {
    return (
      <p className="error" role="alert">
        {error}
      </p>
    );
  }
  if (!session) return <p className="muted">Loading…</p>;

  // ---- exercise player -------------------------------------------------------------------
  if (current && editable && view.kind === "player") {
    return (
      <Player
        session={session}
        exercise={current}
        onBack={() => setView({ kind: "overview" })}
        onFinish={(logs) => setView({ kind: "review", id: current.id, logs })}
      />
    );
  }
  if (current && editable && view.kind === "review") {
    return (
      <Review
        session={session}
        exercise={current}
        logs={view.logs}
        onBack={() => setView({ kind: "player", id: current.id })}
        onSaved={async () => {
          await reload();
          setView({ kind: "overview" });
        }}
      />
    );
  }
  if (current && view.kind === "done") {
    return (
      <section className="card">
        <span className="overline">{editable ? "Finished exercise" : "Logged exercise"}</span>
        <h2 className="plan-title">{current.name}</h2>
        <ExerciseFigure id={current.exercise_id} name={current.name} size="large" />
        <ul className="done-sets">
          {current.set_logs.map((l) => (
            <li key={l.id}>
              <strong>Set {l.set_number}</strong>
              <span>{setText(l)}</span>
              <span className="muted">{timeText(l)}</span>
            </li>
          ))}
        </ul>
        {current.note && <p className="note">How it felt: {current.note}</p>}
        <div className="row">
          <button type="button" className="btn btn-quiet" onClick={() => setView({ kind: "overview" })}>
            Back to session
          </button>
          {editable && (
            <button type="button" className="btn btn-quiet" onClick={() => setView({ kind: "player", id: current.id })}>
              Redo this exercise
            </button>
          )}
        </div>
      </section>
    );
  }

  // ---- overview ------------------------------------------------------------------------------
  return (
    <>
      <header className="plan-head">
        <span className="overline">
          {editable ? "Session in progress" : "Completed workout"} · {session.location_name}
        </span>
        <h2 className="plan-title">Your workout.</h2>
        <p className="muted">
          {done} of {plural(session.exercises.length, "exercise")} completed · {session.minutes} min ·{" "}
          {session.level}{" "}
          <span className={`status ${editable ? "status-warn" : "status-ok"}`}>
            {editable ? "in progress" : "completed"}
          </span>
        </p>
      </header>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {editable && (
        <p className="muted">Open any exercise, in whatever order suits the equipment around you.</p>
      )}

      <ol className="session-list">
        {session.exercises.map((ex) => {
          const finished = ex.completed_at !== null;
          const status = finished
            ? `Completed · ${plural(ex.set_logs.length, "set")}`
            : ex.set_logs.length
              ? `${plural(ex.set_logs.length, "set")} logged · not finished`
              : "Not yet";
          const open = () => setView(finished || !editable ? { kind: "done", id: ex.id } : { kind: "player", id: ex.id });
          return (
            <li key={ex.id}>
              <button type="button" className={`session-row ${finished ? "is-done" : ""}`} onClick={open}>
                <ExerciseFigure id={ex.exercise_id} name={ex.name} size="thumb" loop={false} />
                <span className="session-text">
                  <strong>
                    {ex.position}. {ex.name}
                  </strong>
                  <span className="muted">{planText(ex)}</span>
                  <span className={finished ? "session-status is-done" : "session-status"}>
                    {finished && <CheckIcon />}
                    {status}
                  </span>
                </span>
                <ChevronRightIcon className="history-chevron" />
              </button>
            </li>
          );
        })}
      </ol>

      {editable ? (
        <div className="session-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || logged === 0}
            onClick={async () => {
              setBusy(true);
              setError(null);
              try {
                setSession(await completeSession(session.id));
              } catch (err) {
                setError(describe(err));
              } finally {
                setBusy(false);
              }
            }}
          >
            <CheckIcon />
            Finish workout
          </button>
          {logged === 0 && <p className="muted center">Log at least one set to finish.</p>}
          <button
            type="button"
            className="btn btn-quiet btn-danger"
            disabled={busy}
            onClick={async () => {
              if (!window.confirm("Discard this workout and its logged sets?")) return;
              setBusy(true);
              try {
                await discardSession(session.id);
                router.push("/plan");
              } catch (err) {
                setError(describe(err));
                setBusy(false);
              }
            }}
          >
            Discard this workout
          </button>
        </div>
      ) : (
        <>
          <section className="card">
            <h3>What you logged</h3>
            {session.exercises.map((ex) => (
              <div key={ex.id} className="done-block">
                <strong>
                  {ex.position}. {ex.name}
                </strong>
                <ul className="done-sets">
                  {ex.set_logs.length === 0 && <li className="muted">No sets logged</li>}
                  {ex.set_logs.map((l) => (
                    <li key={l.id}>
                      <strong>Set {l.set_number}</strong>
                      <span>{setText(l)}</span>
                      <span className="muted">{timeText(l)}</span>
                    </li>
                  ))}
                </ul>
                {ex.note && <p className="note">How it felt: {ex.note}</p>}
              </div>
            ))}
          </section>
          <p className="muted">
            Completed {session.completed_at && new Date(session.completed_at).toLocaleString()}.{" "}
            <Link href="/history">See progress</Link> · <Link href="/plan">Plan the next one</Link>
          </p>
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------------------------

function Player({
  session,
  exercise,
  onBack,
  onFinish,
}: {
  session: WorkoutSession;
  exercise: SessionExercise;
  onBack: () => void;
  onFinish: (logs: SetTime[]) => void;
}) {
  const restLimit = exercise.rest_seconds * 1000;
  const [t, setT] = useState<Timer>(FRESH);
  const [, setTick] = useState(0);

  // one tick a quarter second while something runs; rest ends by itself
  useEffect(() => {
    if (t.clock !== "work" && t.clock !== "rest") return;
    const timer = window.setInterval(() => {
      setT((prev) => {
        if (prev.clock === "rest") {
          const logs = settled(prev, restLimit);
          if ((logs[prev.setIndex - 1]?.restMs ?? 0) >= restLimit) {
            return { ...prev, logs, clock: "ready", runningAt: 0 };
          }
        }
        return prev;
      });
      setTick((n) => n + 1);
    }, 250);
    return () => window.clearInterval(timer);
  }, [t.clock, restLimit]);

  const logs = settled(t, restLimit);
  const resting = t.clock.startsWith("rest");
  const running = t.clock === "work" || t.clock === "rest";
  const currentWork = logs[t.setIndex]?.workMs ?? 0;
  const restLeft = Math.max(0, restLimit - (logs[t.setIndex - 1]?.restMs ?? 0));
  const timed = logs.filter((l) => l.workMs > 0);
  const totalActive = logs.reduce((n, l) => n + l.workMs, 0);
  const lastSet = t.setIndex === exercise.sets - 1;

  const settle = (prev: Timer): Timer => ({ ...prev, logs: settled(prev, restLimit), runningAt: 0 });
  const toggle = () =>
    setT((prev) => {
      if (prev.clock === "work" || prev.clock === "rest") {
        return { ...settle(prev), clock: prev.clock === "work" ? "work-paused" : "rest-paused" };
      }
      return { ...prev, clock: prev.clock === "rest-paused" ? "rest" : "work", runningAt: Date.now() };
    });
  const next = () => setT((prev) => ({ ...settle(prev), setIndex: prev.setIndex + 1, clock: "rest", runningAt: Date.now() }));
  const back = () =>
    setT((prev) => {
      const s = settle(prev);
      const target = prev.setIndex - 1;
      return { ...s, logs: s.logs.slice(0, target), setIndex: target, clock: "ready" };
    });
  const finish = () => {
    const s = settle(t);
    onFinish(s.logs);
  };
  const leave = () => {
    onBack();
  };

  const label = resting
    ? `Rest before set ${t.setIndex + 1}${running ? "" : " · paused"}`
    : t.clock === "ready"
      ? t.setIndex > 0
        ? `Rest done · ready for set ${t.setIndex + 1}`
        : "Ready when you are"
      : running
        ? "Set time · recording"
        : "Set time · paused";
  const primary = running ? "Pause" : resting ? "Resume rest" : t.clock === "work-paused" ? "Resume set" : "Start set";

  return (
    <section className="player" aria-live="polite">
      <div className="row-between">
        <button type="button" className="back-link" onClick={leave}>
          <ChevronLeftIcon />
          Session
        </button>
        <span className="muted player-elapsed">{clock(totalActive)} active</span>
      </div>
      <span className="overline">
        Exercise {exercise.position} of {session.exercises.length}
      </span>
      <h2 className="plan-title">{exercise.name}</h2>
      <p className="muted">{exercise.reason}</p>

      <ExerciseFigure id={exercise.exercise_id} name={exercise.name} size="large" />

      <div className="ex-cells player-cells">
        <div>
          <strong>
            {t.setIndex + 1}
            <span className="cell-of"> / {exercise.sets}</span>
          </strong>
          <span>set</span>
        </div>
        <div>
          <strong>{exercise.reps !== null ? exercise.reps : `${exercise.hold_seconds}s`}</strong>
          <span>{exercise.reps !== null ? "reps per set" : "hold per set"}</span>
        </div>
        {exercise.load ? (
          <div>
            <strong>{exercise.load.weight_kg !== null ? `${exercise.load.weight_kg} kg` : "your pick"}</strong>
            <span>{exercise.load.source === "ai" ? "AI suggests" : "suggested load"}</span>
          </div>
        ) : (
          <div>
            <strong>{exercise.rest_seconds} s</strong>
            <span>rest</span>
          </div>
        )}
      </div>
      {exercise.load && <p className="muted small center player-basis">{exercise.load.basis}</p>}

      <div className="player-clock-block">
        <p className="player-label">{label}</p>
        <div className="player-clock">{resting ? clock(restLeft, true) : clock(currentWork)}</div>
      </div>

      <div className="player-controls">
        <button type="button" className="btn btn-primary" onClick={toggle}>
          {running ? <PauseIcon /> : <PlayIcon />}
          {primary}
        </button>
        <button type="button" className="btn btn-quiet ctl" disabled={t.setIndex === 0} onClick={back}>
          <SkipBackIcon />
          Back
        </button>
        <button type="button" className="btn btn-quiet ctl" disabled={resting || lastSet || currentWork === 0} onClick={next}>
          Next set
          <SkipForwardIcon />
        </button>
        <button type="button" className="btn btn-quiet ctl wide" disabled={timed.length === 0} onClick={finish}>
          <CheckIcon />
          Finish exercise
        </button>
      </div>
      <p className="muted center small">
        {resting
          ? "Rest is recorded separately. The next set starts when you press Start."
          : `Next starts a ${exercise.rest_seconds}-second rest. Back clears the previous set so you can redo it.`}
      </p>
      <a className="guide-link center" href={youtubeGuideUrl(exercise.name)} target="_blank" rel="noopener noreferrer">
        Guide on YouTube ↗
      </a>
    </section>
  );
}

// ---------------------------------------------------------------------------------------------

type Draft = { value: string; weight: string; effort: string };

function Review({
  session,
  exercise,
  logs,
  onBack,
  onSaved,
}: {
  session: WorkoutSession;
  exercise: SessionExercise;
  logs: SetTime[];
  onBack: () => void;
  onSaved: () => Promise<void>;
}) {
  const isHold = exercise.reps === null;
  const planned = isHold ? (exercise.hold_seconds ?? 30) : (exercise.reps ?? 10);
  const timed = logs.map((l, i) => ({ ...l, setNumber: i + 1 })).filter((l) => l.workMs > 0);
  const [drafts, setDrafts] = useState<Draft[]>(() =>
    timed.map((l) => {
      const existing = exercise.set_logs.find((s) => s.set_number === l.setNumber);
      return {
        value: String(existing ? (isHold ? existing.hold_seconds : existing.reps) : planned),
        weight: existing?.weight_kg?.toString() ?? exercise.load?.weight_kg?.toString() ?? "",
        effort: existing?.effort?.toString() ?? "",
      };
    }),
  );
  const [note, setNote] = useState(exercise.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const edit = (i: number, patch: Partial<Draft>) =>
    setDrafts((d) => d.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  return (
    <form
      className="review"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          for (const [i, l] of timed.entries()) {
            const n = Number(drafts[i].value);
            await logSet(session.id, exercise.id, {
              set_number: l.setNumber,
              reps: isHold ? null : n,
              hold_seconds: isHold ? n : null,
              weight_kg: drafts[i].weight === "" ? null : Number(drafts[i].weight),
              effort: drafts[i].effort === "" ? null : Number(drafts[i].effort),
              active_seconds: Math.round(l.workMs / 1000),
              rest_seconds: Math.round(l.restMs / 1000),
            });
          }
          const trimmed = note.trim().replace(/\s+/g, " ");
          if (trimmed !== (exercise.note ?? "")) await setExerciseNote(session.id, exercise.id, trimmed);
          await finishExercise(session.id, exercise.id);
          await onSaved();
        } catch (err) {
          setError(describe(err));
          setBusy(false);
        }
      }}
    >
      <button type="button" className="back-link" onClick={onBack}>
        <ChevronLeftIcon />
        Exercise
      </button>
      <span className="overline">Exercise finished</span>
      <h2 className="plan-title">Nice work.</h2>
      <p className="muted">{exercise.name}</p>

      <section className="card">
        <span className="overline">Your recorded sets</span>
        <h3 className="review-count">
          {timed.length} of {exercise.sets} sets recorded
        </h3>
        <ul className="review-sets">
          {timed.map((l, i) => {
            const prefix = `review-${exercise.id}-${l.setNumber}`;
            return (
              <li key={l.setNumber} className="review-set">
                <div className="row-between">
                  <strong>Set {l.setNumber}</strong>
                  <span className="muted">
                    {clock(l.workMs)} active · {clock(l.restMs)} rest
                  </span>
                </div>
                <div className="review-fields">
                  <div>
                    <label htmlFor={`${prefix}-value`}>{isHold ? "Seconds" : "Reps"}</label>
                    <input
                      id={`${prefix}-value`}
                      type="number"
                      inputMode="numeric"
                      min={1}
                      max={isHold ? 600 : 100}
                      required
                      value={drafts[i].value}
                      onChange={(e) => edit(i, { value: e.target.value })}
                    />
                  </div>
                  <div>
                    <label htmlFor={`${prefix}-weight`}>Weight kg</label>
                    <input
                      id={`${prefix}-weight`}
                      type="number"
                      inputMode="decimal"
                      min={0.5}
                      max={500}
                      step={0.5}
                      placeholder="—"
                      value={drafts[i].weight}
                      onChange={(e) => edit(i, { weight: e.target.value })}
                    />
                  </div>
                  <div>
                    <label htmlFor={`${prefix}-effort`}>Effort</label>
                    <select id={`${prefix}-effort`} value={drafts[i].effort} onChange={(e) => edit(i, { effort: e.target.value })}>
                      <option value="">—</option>
                      {EFFORTS.map((n) => (
                        <option key={n} value={n}>
                          {n}/10
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
        <p className="muted small">Only sets you timed are saved. Correct the numbers to what you actually did.</p>
      </section>

      <section className="card">
        <h3 className="review-count">How did it feel?</h3>
        <div className="chips">
          {FEELINGS.map((f) => (
            <button
              key={f}
              type="button"
              className={`chip ${note === f ? "chip-on" : ""}`}
              aria-pressed={note === f}
              onClick={() => setNote(f)}
            >
              {f}
            </button>
          ))}
        </div>
        <label htmlFor={`note-${exercise.id}`}>How did it feel? (optional)</label>
        <input
          id={`note-${exercise.id}`}
          type="text"
          maxLength={280}
          placeholder="e.g. felt strong, last set was hard"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </section>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="btn btn-primary" disabled={busy}>
        <CheckIcon />
        {busy ? "Saving…" : "Save & back to session"}
      </button>
    </form>
  );
}

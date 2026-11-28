"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { canRead, useAuth } from "@/components/auth-context";
import { BackLink } from "@/components/back-link";
import { ExerciseFigure } from "@/components/exercise-figure";
import {
  ChartIcon,
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  PauseIcon,
  PlayIcon,
  PlusIcon,
  SkipBackIcon,
  SkipForwardIcon,
} from "@/components/icons";
import {
  ApiError,
  completeSession,
  discardSession,
  finishExercise,
  getCatalog,
  getSession,
  logSet,
  setExerciseNote,
  type CatalogExercise,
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
const isWarmUp = (ex: SessionExercise) => ex.role === "warm_up";
/** A cardio block (#54): one timed block, prescribed and logged in minutes. */
const isCardio = (ex: SessionExercise) => ex.role === "cardio";
/** The warm-up and a cardio block are timed blocks, not sets. */
const isBlock = (ex: SessionExercise) => isWarmUp(ex) || isCardio(ex);
const warmMinutes = (ex: SessionExercise) => Math.max(1, Math.round((ex.hold_seconds ?? 0) / 60));
const cardioMinutes = (ex: SessionExercise) =>
  Math.max(1, Math.round((ex.duration_seconds ?? 0) / 60));
const blockMinutes = (ex: SessionExercise) => (isCardio(ex) ? cardioMinutes(ex) : warmMinutes(ex));
const planText = (ex: SessionExercise) =>
  isWarmUp(ex)
    ? `${warmMinutes(ex)} min · easy pace`
    : isCardio(ex)
      ? `${cardioMinutes(ex)} min · steady pace`
      : `${ex.sets} × ${ex.reps !== null ? `${ex.reps} reps` : `${ex.hold_seconds}s hold`}`;
const setText = (l: SetLog) =>
  [
    l.duration_seconds != null
      ? `${Math.round(l.duration_seconds / 60)} min`
      : l.reps !== null
        ? `${l.reps} reps`
        : `${l.hold_seconds}s hold`,
    l.weight_kg !== null ? `${l.weight_kg} kg` : null,
    l.effort !== null ? `effort ${l.effort}/10` : null,
  ]
    .filter(Boolean)
    .join(" · ");
const timeText = (l: SetLog) =>
  l.active_seconds === null
    ? "timing not recorded"
    : `${clock(l.active_seconds * 1000)} active · ${clock((l.rest_seconds ?? 0) * 1000)} rest`;
/** "Today at 10:17 PM", "Yesterday at 7:02 AM", else "Fri 28 Nov at 10:17 PM" (issue #81). */
const whenText = (iso: string) => {
  const d = new Date(iso);
  const time = d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  const midnight = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((midnight(new Date()) - midnight(d)) / 86_400_000);
  const day =
    days === 0
      ? "Today"
      : days === 1
        ? "Yesterday"
        : d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
  return `${day} at ${time}`;
};
/** "Last time 10 kg × 10/10/10 reps, effort 6/10 · one step up" → its two halves. */
const splitBasis = (basis: string): [string, string | null] => {
  const i = basis.lastIndexOf(" · ");
  return i === -1 ? [basis, null] : [basis.slice(0, i), basis.slice(i + 3)];
};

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

type View =
  | { kind: "overview" }
  | { kind: "player"; id: number }
  | { kind: "review"; id: number; logs: SetTime[] }
  | { kind: "done"; id: number };

/** One top bar for the player and the review: back · "Exercise i of N" · elapsed. */
function TopBar({
  back,
  onBack,
  middle,
  right,
}: {
  back: string;
  onBack: () => void;
  middle: string;
  right: string;
}) {
  return (
    <div className="player-top">
      <button type="button" className="back-link" onClick={onBack}>
        <ChevronLeftIcon />
        {back}
      </button>
      <span className="overline">{middle}</span>
      <span className="muted player-elapsed">{right}</span>
    </div>
  );
}

export function SessionLogger({ id }: { id: number }) {
  const router = useRouter();
  const { auth } = useAuth();
  const allowed = canRead(auth);
  const [session, setSession] = useState<WorkoutSession | null>(null);
  const [catalog, setCatalog] = useState<Map<string, CatalogExercise>>(new Map());
  const [view, setView] = useState<View>({ kind: "overview" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!allowed) return;
    let active = true;
    Promise.all([getSession(id), getCatalog()])
      .then(([data, cat]) => {
        if (!active) return;
        setError(null);
        setSession(data);
        setCatalog(new Map(cat.exercises.map((e) => [e.id, e])));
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
  /** Sum of the timed sets' active seconds, or null when no set was timed (closing block). */
  const timedSets = session?.exercises.flatMap((ex) => ex.set_logs.filter((l) => l.active_seconds !== null)) ?? [];
  const activeSeconds = timedSets.length ? timedSets.reduce((n, l) => n + (l.active_seconds ?? 0), 0) : null;
  const current = session?.exercises.find((ex) => view.kind !== "overview" && ex.id === view.id) ?? null;
  const mains = session?.exercises.filter((ex) => !isWarmUp(ex)) ?? [];
  /** "Warm-up" or "Exercise 2 of 4", counting main exercises only. */
  const headingOf = (ex: SessionExercise) =>
    isWarmUp(ex) ? "Warm-up" : `Exercise ${mains.findIndex((m) => m.id === ex.id) + 1} of ${mains.length}`;
  /** "Warm-up · Star Jump" or "2. Dumbbell Row" for lists. */
  const titleOf = (ex: SessionExercise) =>
    isWarmUp(ex) ? `Warm-up · ${ex.name}` : `${mains.findIndex((m) => m.id === ex.id) + 1}. ${ex.name}`;

  const reload = async () => setSession(await getSession(id));

  if (auth && !auth.authenticated) {
    return <p className="muted">This workout is personal: sign in to log it.</p>;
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
        heading={headingOf(current)}
        exercise={current}
        instructions={catalog.get(current.exercise_id)?.instructions ?? []}
        onBack={() => setView({ kind: "overview" })}
        onFinish={(logs) => setView({ kind: "review", id: current.id, logs })}
      />
    );
  }
  if (current && editable && view.kind === "review") {
    return (
      <Review
        session={session}
        heading={headingOf(current)}
        exercise={current}
        logs={view.logs}
        onBack={() => setView({ kind: "player", id: current.id })}
        onDiscard={() => setView({ kind: "overview" })}
        onSaved={async () => {
          await reload();
          setView({ kind: "overview" });
        }}
      />
    );
  }
  if (current && view.kind === "done") {
    return (
      <section className="player">
        <TopBar
          back="Session"
          onBack={() => setView({ kind: "overview" })}
          middle={headingOf(current)}
          right={editable ? "finished" : "logged"}
        />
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
        {editable && (
          <button type="button" className="btn btn-quiet" onClick={() => setView({ kind: "player", id: current.id })}>
            Redo this exercise
          </button>
        )}
      </section>
    );
  }

  // ---- overview ------------------------------------------------------------------------------
  return (
    <>
      <BackLink fallback="/history" />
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
                  <strong>{titleOf(ex)}</strong>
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
                <strong>{titleOf(ex)}</strong>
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
          <section className="session-done" aria-labelledby="session-done-title">
            <div className="session-done-head">
              <span className="overline">Workout complete</span>
              <h3 id="session-done-title" className="session-done-title">
                That&rsquo;s a wrap.
              </h3>
              <p>
                {session.completed_at ? whenText(session.completed_at) : "Just now"} · {session.location_name}
              </p>
            </div>
            <dl className="session-done-stats">
              <div>
                <dt>Exercises</dt>
                <dd>{done === session.exercises.length ? done : `${done} of ${session.exercises.length}`}</dd>
              </div>
              <div>
                <dt>Sets logged</dt>
                <dd>{logged}</dd>
              </div>
              <div>
                <dt>Active time</dt>
                <dd>{activeSeconds === null ? "—" : clock(activeSeconds * 1000)}</dd>
              </div>
            </dl>
            <div className="session-done-actions">
              <Link href="/plan" className="btn session-done-primary">
                <PlusIcon />
                Plan the next one
              </Link>
              <Link href="/history" className="btn session-done-quiet">
                <ChartIcon />
                See progress
              </Link>
            </div>
          </section>
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------------------------

function Player({
  heading,
  exercise,
  instructions,
  onBack,
  onFinish,
}: {
  heading: string;
  exercise: SessionExercise;
  instructions: string[];
  onBack: () => void;
  onFinish: (logs: SetTime[]) => void;
}) {
  const restLimit = exercise.rest_seconds * 1000;
  const [t, setT] = useState<Timer>(FRESH);
  const [, setTick] = useState(0);
  const [showHow, setShowHow] = useState(false);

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
  const finish = () => onFinish(settle(t).logs);

  const label = resting
    ? `Rest before set ${t.setIndex + 1} · ${exercise.rest_seconds} s${running ? "" : " · paused"}`
    : t.clock === "ready"
      ? t.setIndex > 0
        ? `Rest done · ready for set ${t.setIndex + 1}`
        : "Ready when you are"
      : running
        ? `${isBlock(exercise) ? "Block" : "Set"} time · recording`
        : `${isBlock(exercise) ? "Block" : "Set"} time · paused`;
  const word = isBlock(exercise) ? "block" : "set";
  const primary = running
    ? "Pause"
    : resting
      ? "Resume rest"
      : t.clock === "work-paused"
        ? `Resume ${word}`
        : `Start ${word}`;
  const [lastTime, verdict] = exercise.load ? splitBasis(exercise.load.basis) : [null, null];

  return (
    <section className="player" aria-live="polite">
      <TopBar
        back="Session"
        onBack={onBack}
        middle={heading}
        right={`${clock(totalActive)} active`}
      />
      <div>
        <h2 className="plan-title">{exercise.name}</h2>
        <p className="muted player-line">
          {planText(exercise)}
          {!isBlock(exercise) && ` · ${exercise.rest_seconds} s rest`}
          {instructions.length > 0 && (
            <>
              {" · "}
              <button type="button" className="link-button" aria-expanded={showHow} onClick={() => setShowHow((s) => !s)}>
                How to do it
              </button>
            </>
          )}
          <span className="nowrap">
            {" · "}
            <a className="guide-link" href={youtubeGuideUrl(exercise.name)} target="_blank" rel="noopener noreferrer">
              YouTube ↗
            </a>
          </span>
        </p>
        {showHow && (
          <ol className="player-howto">
            {instructions.map((step, i) => (
              <li key={i}>{step}</li>
            ))}
          </ol>
        )}
      </div>

      <div className="player-photo">
        <ExerciseFigure id={exercise.exercise_id} name={exercise.name} size="large" />
        {lastTime && exercise.load?.change !== "start" && <span className="photo-cap">{lastTime}</span>}
      </div>

      <div className="player-cells">
        <div>
          <strong>
            {t.setIndex + 1}
            <span className="cell-of"> / {exercise.sets}</span>
          </strong>
          <span>{isBlock(exercise) ? "block" : "set"}</span>
        </div>
        <div>
          <strong>
            {isBlock(exercise)
              ? `${blockMinutes(exercise)} min`
              : exercise.reps !== null
                ? exercise.reps
                : `${exercise.hold_seconds}s`}
          </strong>
          <span>{isBlock(exercise) ? "target" : exercise.reps !== null ? "reps" : "hold"}</span>
        </div>
        {isBlock(exercise) ? (
          <div>
            <strong>{isCardio(exercise) ? "steady" : "easy"}</strong>
            <span>{isCardio(exercise) ? "pace" : "effort"}</span>
          </div>
        ) : exercise.load ? (
          <div className="cell-load">
            <strong>{exercise.load.weight_kg !== null ? `${exercise.load.weight_kg} kg` : "your pick"}</strong>
            <span>
              {exercise.load.change === "start"
                ? "first time here"
                : `${exercise.load.source === "ai" ? "AI suggests" : "suggested"}${verdict ? ` · ${verdict}` : ""}`}
            </span>
          </div>
        ) : (
          <div>
            <strong>{exercise.rest_seconds} s</strong>
            <span>rest</span>
          </div>
        )}
      </div>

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
          Back a set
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
        {isWarmUp(exercise)
          ? "Move easily until the target, then press Finish."
          : isCardio(exercise)
            ? "Keep a steady pace; pause if you must. Press Finish when you stop and log the minutes."
            : resting
            ? "Rest is recorded separately. Press Start when you are ready."
            : `Next set starts a ${exercise.rest_seconds} s rest. Back a set clears the previous one.`}
      </p>
    </section>
  );
}

// ---------------------------------------------------------------------------------------------

type Draft = { value: string; weight: string; effort: string };

function Review({
  session,
  heading,
  exercise,
  logs,
  onBack,
  onDiscard,
  onSaved,
}: {
  session: WorkoutSession;
  heading: string;
  exercise: SessionExercise;
  logs: SetTime[];
  onBack: () => void;
  onDiscard: () => void;
  onSaved: () => Promise<void>;
}) {
  const cardio = isCardio(exercise);
  const isHold = !cardio && exercise.reps === null;
  const unit = cardio ? "Minutes" : isHold ? "Seconds" : "Reps";
  const planned = cardio
    ? cardioMinutes(exercise)
    : isHold
      ? (exercise.hold_seconds ?? 30)
      : (exercise.reps ?? 10);
  const timed = logs.map((l, i) => ({ ...l, setNumber: i + 1 })).filter((l) => l.workMs > 0);
  const totalActive = logs.reduce((n, l) => n + l.workMs, 0);
  const suggested = exercise.load?.weight_kg;
  const [drafts, setDrafts] = useState<Draft[]>(() =>
    timed.map((l) => {
      const existing = exercise.set_logs.find((s) => s.set_number === l.setNumber);
      // a cardio block is prefilled with the minutes actually timed, else the planned minutes
      const measured = cardio ? Math.max(1, Math.round(l.workMs / 60000)) : null;
      return {
        value: String(
          existing
            ? cardio
              ? Math.round((existing.duration_seconds ?? 0) / 60)
              : isHold
                ? existing.hold_seconds
                : existing.reps
            : (measured ?? planned),
        ),
        weight: existing?.weight_kg?.toString() ?? suggested?.toString() ?? "",
        effort: existing?.effort?.toString() ?? "",
      };
    }),
  );
  const [note, setNote] = useState(exercise.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const edit = (i: number, patch: Partial<Draft>) =>
    setDrafts((d) => d.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const feeling = FEELINGS.find((f) => f === note) ?? null;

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
              reps: cardio || isHold ? null : n,
              hold_seconds: isHold ? n : null,
              duration_seconds: cardio ? n * 60 : null,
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
      <TopBar
        back="Exercise"
        onBack={onBack}
        middle={heading}
        right={`${clock(totalActive)} active`}
      />
      <div className="review-head">
        <span className="badge-ok" aria-hidden="true">
          <CheckIcon />
        </span>
        <div>
          <h2 className="plan-title">Nice work.</h2>
          <p className="muted">
            {exercise.name} · {timed.length} of {exercise.sets} {isBlock(exercise) ? "blocks" : "sets"} recorded
          </p>
        </div>
      </div>

      <section className="card review-table" aria-label="Recorded sets">
        <div className="review-row review-cols" aria-hidden="true">
          <span />
          <span>{unit}</span>
          <span>Weight kg</span>
          <span>Effort</span>
        </div>
        {timed.map((l, i) => {
          const prefix = `review-${exercise.id}-${l.setNumber}`;
          return (
            <div key={l.setNumber} className="review-row review-set">
              <div className="review-setno">
                <strong>Set {l.setNumber}</strong>
                <span className="muted">
                  {clock(l.workMs)} · {l.restMs > 0 ? clock(l.restMs) : "—"}
                </span>
              </div>
              <input
                id={`${prefix}-value`}
                aria-label={`${unit}, set ${l.setNumber}`}
                type="number"
                inputMode="numeric"
                min={1}
                max={cardio ? 120 : isHold ? 600 : 100}
                required
                value={drafts[i].value}
                onChange={(e) => edit(i, { value: e.target.value })}
              />
              {isBlock(exercise) ? (
                <span className="muted center">—</span>
              ) : (
                <input
                  id={`${prefix}-weight`}
                  aria-label={`Weight kg, set ${l.setNumber}`}
                  type="number"
                  inputMode="decimal"
                  min={0.5}
                  max={500}
                  step={0.5}
                  placeholder="—"
                  value={drafts[i].weight}
                  onChange={(e) => edit(i, { weight: e.target.value })}
                />
              )}
              <select
                id={`${prefix}-effort`}
                aria-label={`Effort, set ${l.setNumber}`}
                value={drafts[i].effort}
                onChange={(e) => edit(i, { effort: e.target.value })}
              >
                <option value="">—</option>
                {EFFORTS.map((n) => (
                  <option key={n} value={n}>
                    {n}/10
                  </option>
                ))}
              </select>
            </div>
          );
        })}
        <p className="muted small review-foot">
          {suggested != null ? `Weight prefilled with the ${suggested} kg suggestion. ` : ""}
          {cardio
            ? "Minutes are prefilled with what you timed; correct them if you stopped the clock late."
            : "Times under each set are active · rest. Only timed sets are saved."}
        </p>
      </section>

      <section className="card review-feel">
        <span className="label">How did it feel?</span>
        <div className="feel-chips">
          {FEELINGS.map((f) => (
            <button
              key={f}
              type="button"
              className={`feel-chip ${feeling === f ? "is-on" : ""}`}
              aria-pressed={feeling === f}
              onClick={() => setNote(f)}
            >
              {f}
            </button>
          ))}
        </div>
        <label htmlFor={`note-${exercise.id}`} className="muted small">
          Add a note (optional)
        </label>
        <input
          id={`note-${exercise.id}`}
          type="text"
          maxLength={280}
          placeholder="e.g. last set was hard"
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
        {busy ? "Saving…" : "Save and back to session"}
      </button>
      <button type="button" className="btn btn-quiet review-discard" disabled={busy} onClick={onDiscard}>
        Discard these sets
      </button>
    </form>
  );
}

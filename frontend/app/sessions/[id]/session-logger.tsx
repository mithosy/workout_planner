"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AccessGate } from "@/components/access-gate";
import {
  ApiError,
  completeSession,
  discardSession,
  getAuthStatus,
  getSession,
  logSet,
  setExerciseNote,
  type AuthStatus,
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

function SetRow({
  sessionId,
  exercise,
  setNumber,
  existing,
  editable,
  onSaved,
}: {
  sessionId: number;
  exercise: SessionExercise;
  setNumber: number;
  existing: SetLog | undefined;
  editable: boolean;
  onSaved: (log: SetLog) => void;
}) {
  const isHold = exercise.reps === null;
  const planned = isHold ? (exercise.hold_seconds ?? 30) : (exercise.reps ?? 10);
  const [value, setValue] = useState<string>(
    String(existing ? (isHold ? existing.hold_seconds : existing.reps) : planned),
  );
  const [weight, setWeight] = useState<string>(existing?.weight_kg?.toString() ?? "");
  const [effort, setEffort] = useState<string>(existing?.effort?.toString() ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const prefix = `set-${exercise.id}-${setNumber}`;

  if (!editable) {
    return (
      <li className="set-done">
        Set {setNumber}:{" "}
        {existing
          ? `${isHold ? `${existing.hold_seconds}s hold` : `${existing.reps} reps`}` +
            (existing.weight_kg !== null ? ` · ${existing.weight_kg} kg` : "") +
            (existing.effort !== null ? ` · effort ${existing.effort}/10` : "")
          : "not logged"}
      </li>
    );
  }

  return (
    <li>
      <form
        className="set-row"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            const n = Number(value);
            const log = await logSet(sessionId, exercise.id, {
              set_number: setNumber,
              reps: isHold ? null : n,
              hold_seconds: isHold ? n : null,
              weight_kg: weight === "" ? null : Number(weight),
              effort: effort === "" ? null : Number(effort),
            });
            onSaved(log);
          } catch (err) {
            setError(describe(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <span className="set-num">
          Set {setNumber}
          {existing && <span className="saved"> ✓</span>}
        </span>
        <div>
          <label htmlFor={`${prefix}-value`}>{isHold ? "Seconds" : "Reps"}</label>
          <input
            id={`${prefix}-value`}
            type="number"
            inputMode="numeric"
            min={1}
            max={isHold ? 600 : 100}
            required
            value={value}
            onChange={(e) => setValue(e.target.value)}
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
            value={weight}
            onChange={(e) => setWeight(e.target.value)}
          />
        </div>
        <div>
          <label htmlFor={`${prefix}-effort`}>Effort</label>
          <select
            id={`${prefix}-effort`}
            value={effort}
            onChange={(e) => setEffort(e.target.value)}
          >
            <option value="">—</option>
            {EFFORTS.map((n) => (
              <option key={n} value={n}>
                {n}/10
              </option>
            ))}
          </select>
        </div>
        <button type="submit" className="btn save" disabled={busy}>
          {busy ? "Saving…" : existing ? "Update" : "Save set"}
        </button>
        {error && (
          <p className="error set-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </li>
  );
}

/** Optional "how it felt" note for one exercise (issue #17). */
function NoteField({
  sessionId,
  exercise,
  editable,
  onSaved,
}: {
  sessionId: number;
  exercise: SessionExercise;
  editable: boolean;
  onSaved: (note: string | null) => void;
}) {
  const [value, setValue] = useState(exercise.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const saved = (exercise.note ?? "") === value.trim().replace(/\s+/g, " ");
  const id = `note-${exercise.id}`;

  if (!editable) {
    return exercise.note ? <p className="note">How it felt: {exercise.note}</p> : null;
  }
  return (
    <form
      className="note-form"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          const res = await setExerciseNote(sessionId, exercise.id, value);
          setValue(res.note ?? "");
          onSaved(res.note);
        } catch (err) {
          setError(describe(err));
        } finally {
          setBusy(false);
        }
      }}
    >
      <label htmlFor={id}>How did it feel? (optional)</label>
      <div className="row">
        <input
          id={id}
          type="text"
          maxLength={280}
          placeholder="e.g. felt strong, last set was hard"
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <button type="submit" className="btn btn-quiet" disabled={busy || saved}>
          {busy ? "Saving…" : "Save note"}
        </button>
        {saved && exercise.note && <span className="saved">Note saved ✓</span>}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

export function SessionLogger({ id }: { id: number }) {
  const router = useRouter();
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [session, setSession] = useState<WorkoutSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let active = true;
    getAuthStatus()
      .then(async (status) => {
        const data = !status.gate_enabled || status.authenticated ? await getSession(id) : null;
        if (!active) return;
        setError(null);
        setAuth(status);
        if (data) setSession(data);
      })
      .catch((err: unknown) => {
        if (active) setError(describe(err));
      });
    return () => {
      active = false;
    };
  }, [id, reloadKey]);

  const onSaved = (exerciseId: number, log: SetLog) =>
    setSession((s) =>
      s
        ? {
            ...s,
            exercises: s.exercises.map((ex) =>
              ex.id === exerciseId
                ? {
                    ...ex,
                    set_logs: [
                      ...ex.set_logs.filter((l) => l.set_number !== log.set_number),
                      log,
                    ].sort((a, b) => a.set_number - b.set_number),
                  }
                : ex,
            ),
          }
        : s,
    );

  const editable = session?.status === "started";
  const logged = session?.exercises.reduce((n, ex) => n + ex.set_logs.length, 0) ?? 0;

  return (
    <>
      {auth?.gate_enabled && !auth.authenticated && (
        <section className="card">
          <h2>Access</h2>
          <AccessGate
            status={auth}
            onChange={(next) => {
              setAuth(next);
              setReloadKey((k) => k + 1);
            }}
          />
        </section>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!session && !error && auth && (auth.authenticated || !auth.gate_enabled) && (
        <p className="muted">Loading…</p>
      )}
      {session && (
        <section className="card" aria-live="polite">
          <h2>
            {session.location_name} · {session.minutes} min · {session.level}{" "}
            <span className={`status ${editable ? "status-warn" : "status-ok"}`}>
              {session.status}
            </span>
          </h2>
          <p className="muted">
            Started {new Date(session.started_at).toLocaleString()} · {logged} set
            {logged === 1 ? "" : "s"} logged
          </p>

          <ol className="exercise-list">
            {session.exercises.map((ex) => (
              <li key={ex.id} className="exercise">
                <strong>
                  {ex.position}. {ex.name}
                </strong>
                <p className="muted">
                  Plan: {ex.sets} ×{" "}
                  {ex.reps !== null ? `${ex.reps} reps` : `${ex.hold_seconds}s hold`} ·{" "}
                  <a
                    className="guide-link"
                    href={youtubeGuideUrl(ex.name)}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Guide on YouTube ↗
                  </a>
                </p>
                <ul className="set-list">
                  {Array.from({ length: ex.sets }, (_, i) => i + 1).map((n) => (
                    <SetRow
                      key={`${ex.id}-${n}-${editable ? "edit" : "done"}`}
                      sessionId={session.id}
                      exercise={ex}
                      setNumber={n}
                      existing={ex.set_logs.find((l) => l.set_number === n)}
                      editable={editable}
                      onSaved={(log) => onSaved(ex.id, log)}
                    />
                  ))}
                </ul>
                <NoteField
                  key={`note-${ex.id}-${editable ? "edit" : "done"}`}
                  sessionId={session.id}
                  exercise={ex}
                  editable={editable}
                  onSaved={(note) =>
                    setSession((s) =>
                      s
                        ? {
                            ...s,
                            exercises: s.exercises.map((x) => (x.id === ex.id ? { ...x, note } : x)),
                          }
                        : s,
                    )
                  }
                />
              </li>
            ))}
          </ol>

          {editable ? (
            <div className="row">
              <button
                type="button"
                className="btn"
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
                Finish workout
              </button>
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
                Discard
              </button>
              {logged === 0 && <span className="muted">Log at least one set to finish.</span>}
            </div>
          ) : (
            <p>
              Completed {session.completed_at && new Date(session.completed_at).toLocaleString()}.{" "}
              <Link href="/history">See recent history</Link> · <Link href="/plan">Plan the next one</Link>
            </p>
          )}
        </section>
      )}
    </>
  );
}

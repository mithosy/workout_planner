"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AccessGate } from "@/components/access-gate";
import {
  ApiError,
  generateWorkout,
  getAuthStatus,
  getCatalog,
  LEVELS,
  listLocations,
  RESTRICTION_TAGS,
  sessionFromPlan,
  startSession,
  TIME_PRESETS,
  type AuthStatus,
  type CatalogExercise,
  type GenerateResponse,
  type Location,
  type Mode,
  type RestrictionTag,
  type UserLevel,
} from "@/lib/api";
import { PlanView } from "./plan-view";

const PREFS_KEY = "awp.plan-prefs";
type Prefs = { locationId?: number; minutes?: number; level?: UserLevel };

function readPrefs(): Prefs {
  try {
    return JSON.parse(window.localStorage.getItem(PREFS_KEY) ?? "{}") as Prefs;
  } catch {
    return {}; // private mode or blocked storage: the form simply starts from its defaults
  }
}
function writePrefs(prefs: Prefs): void {
  try {
    window.localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch {
    /* a convenience only */
  }
}

/** `compact` is the home-screen quick start: location cards, time, level, and the rest of the
 *  options folded under "More options". The full form lives on /plan. */
export function PlanForm({ compact = false }: { compact?: boolean }) {
  const router = useRouter();
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [locations, setLocations] = useState<Location[] | null>(null);
  const [catalog, setCatalog] = useState<CatalogExercise[]>([]);
  const [locationId, setLocationId] = useState<number | null>(null);
  const [minutes, setMinutes] = useState<number>(30);
  const [level, setLevel] = useState<UserLevel>("beginner");
  const [mode, setMode] = useState<Mode>("rules");
  const [tags, setTags] = useState<RestrictionTag[]>([]);
  const [excluded, setExcluded] = useState<string[]>([]);
  const [showExcluded, setShowExcluded] = useState(false);
  const [result, setResult] = useState<GenerateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([listLocations(), getCatalog(), getAuthStatus()])
      .then(([locs, cat, a]) => {
        setLocations(locs);
        setCatalog(cat.exercises);
        setAuth(a);
        // start from the last choices (fewer decisions before a workout)
        const prefs = readPrefs();
        const remembered = locs.find((l) => l.id === prefs.locationId);
        if (locs.length > 0) setLocationId((remembered ?? locs[0]).id);
        if ((TIME_PRESETS as readonly number[]).includes(prefs.minutes ?? -1)) {
          setMinutes(prefs.minutes as number);
        }
        if (prefs.level && (LEVELS as readonly string[]).includes(prefs.level)) {
          setLevel(prefs.level);
        }
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : String(err)));
  }, []);

  const canStart = auth !== null && (!auth.gate_enabled || auth.authenticated);

  async function start() {
    if (!result || locationId === null) return;
    const body = sessionFromPlan(locationId, level, result);
    if (!body) return;
    setStarting(true);
    setStartError(null);
    try {
      const s = await startSession(body);
      router.push(`/sessions/${s.id}`);
    } catch (err) {
      setStartError(
        err instanceof ApiError
          ? err.status === 401
            ? "Sign in to log workouts."
            : err.message
          : "Could not start the workout",
      );
      setStarting(false);
    }
  }

  const toggle = <T,>(list: T[], item: T) =>
    list.includes(item) ? list.filter((x) => x !== item) : [...list, item];

  const advanced = (
    <>
      <fieldset className="equipment">
        <legend>Planner</legend>
        {(["rules", "hybrid"] as const).map((m) => (
          <label key={m} className={`chip ${mode === m ? "chip-on" : ""}`} htmlFor={`mode-${m}`}>
            <input
              id={`mode-${m}`}
              type="radio"
              name="mode"
              checked={mode === m}
              onChange={() => setMode(m)}
            />
            {m === "rules" ? "rules only" : "AI reranking (hybrid)"}
          </label>
        ))}
        <p className="muted mode-help">
          Hybrid lets an AI model order the already-feasible exercises; every plan still passes
          the same rule checks, and the rules planner is used when the AI is unavailable.
        </p>
      </fieldset>

      <fieldset className="equipment">
        <legend>Avoid movements (optional)</legend>
        {RESTRICTION_TAGS.map((t) => (
          <label key={t} className={`chip ${tags.includes(t) ? "chip-on" : ""}`} htmlFor={`tag-${t}`}>
            <input
              id={`tag-${t}`}
              type="checkbox"
              checked={tags.includes(t)}
              onChange={() => setTags(toggle(tags, t))}
            />
            {t.replace("_", " ")}
          </label>
        ))}
      </fieldset>

      <button type="button" className="btn btn-quiet" onClick={() => setShowExcluded((s) => !s)}>
        {showExcluded ? "Hide" : "Exclude specific exercises"}
        {excluded.length ? ` (${excluded.length})` : ""}
      </button>
      {showExcluded && (
        <fieldset className="equipment exclude-list">
          <legend>Excluded exercises</legend>
          {catalog.map((ex) => (
            <label
              key={ex.id}
              className={`chip ${excluded.includes(ex.id) ? "chip-on" : ""}`}
              htmlFor={`ex-${ex.id}`}
            >
              <input
                id={`ex-${ex.id}`}
                type="checkbox"
                checked={excluded.includes(ex.id)}
                onChange={() => setExcluded(toggle(excluded, ex.id))}
              />
              {ex.name}
            </label>
          ))}
        </fieldset>
      )}
    </>
  );

  return (
    <>
      {auth?.gate_enabled && (
        <section className="card">
          <h2>Access</h2>
          <AccessGate status={auth} onChange={setAuth} />
          {!auth.authenticated && (
            <p className="muted">Generating is open; sign in to start and log a workout.</p>
          )}
        </section>
      )}
      <form
        className="card"
        onSubmit={async (e) => {
          e.preventDefault();
          if (locationId === null) return;
          setBusy(true);
          setError(null);
          writePrefs({ locationId, minutes, level });
          try {
            setResult(
              await generateWorkout({
                location_id: locationId,
                minutes,
                level,
                excluded_tags: tags,
                excluded_exercise_ids: excluded,
                mode,
              }),
            );
          } catch (err) {
            setError(err instanceof ApiError ? err.message : "Could not generate a workout");
          } finally {
            setBusy(false);
          }
        }}
      >
        <h2>{compact ? "Today's workout" : "Settings"}</h2>

        {!compact && <label htmlFor="location">Location</label>}
        {locations === null ? (
          <p className="muted">Loading…</p>
        ) : locations.length === 0 ? (
          <p className="muted">
            No locations yet — <Link href="/locations">add one</Link> first.
          </p>
        ) : compact ? (
          <fieldset className="equipment location-cards">
            <legend>Choose today&apos;s location</legend>
            {locations.map((l) => (
              <label
                key={l.id}
                className={`loc-card ${locationId === l.id ? "chip-on" : ""}`}
                htmlFor={`loc-${l.id}`}
              >
                <input
                  id={`loc-${l.id}`}
                  type="radio"
                  name="location"
                  checked={locationId === l.id}
                  onChange={() => setLocationId(l.id)}
                />
                <span>
                  <strong>{l.name}</strong>
                  <span className="muted">
                    bodyweight{l.equipment.length ? `, ${l.equipment.join(", ")}` : ""}
                  </span>
                </span>
              </label>
            ))}
          </fieldset>
        ) : (
          <select
            id="location"
            value={locationId ?? ""}
            onChange={(e) => setLocationId(Number(e.target.value))}
          >
            {locations.map((l) => (
              <option key={l.id} value={l.id}>
                {l.name} — bodyweight{l.equipment.length ? `, ${l.equipment.join(", ")}` : ""}
              </option>
            ))}
          </select>
        )}

        <fieldset className="equipment">
          <legend>{compact ? "How much time do you have today?" : "Time"}</legend>
          {TIME_PRESETS.map((m) => (
            <label key={m} className={`chip ${minutes === m ? "chip-on" : ""}`} htmlFor={`min-${m}`}>
              <input
                id={`min-${m}`}
                type="radio"
                name="minutes"
                checked={minutes === m}
                onChange={() => setMinutes(m)}
              />
              {m} min
            </label>
          ))}
        </fieldset>

        <fieldset className="equipment">
          <legend>Experience</legend>
          {LEVELS.map((lv) => (
            <label key={lv} className={`chip ${level === lv ? "chip-on" : ""}`} htmlFor={`lvl-${lv}`}>
              <input
                id={`lvl-${lv}`}
                type="radio"
                name="level"
                checked={level === lv}
                onChange={() => setLevel(lv)}
              />
              {lv}
            </label>
          ))}
        </fieldset>

        {compact ? (
          <details className="more-options">
            <summary>More options</summary>
            {advanced}
          </details>
        ) : (
          advanced
        )}

        <div className="row">
          <button type="submit" className="btn" disabled={busy || locationId === null}>
            {busy ? "Generating…" : "Generate workout"}
          </button>
        </div>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </form>

      {result && (
        <PlanView
          result={result}
          canStart={canStart}
          starting={starting}
          startError={startError}
          onStart={start}
        />
      )}
    </>
  );
}

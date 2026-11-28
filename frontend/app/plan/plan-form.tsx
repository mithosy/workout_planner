"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { canRead, useAuth } from "@/components/auth-context";
import { ExcludeSheet } from "@/components/exclude-sheet";
import { CheckIcon, CloseIcon } from "@/components/icons";
import { LocationCover } from "@/components/location-cover";
import {
  ApiError,
  generateWorkout,
  getCatalog,
  listLocations,
  sessionFromPlan,
  startSession,
  type CatalogExercise,
  type GenerateResponse,
  type Goal,
  type Location,
  type RestrictionTag,
  type UserLevel,
} from "@/lib/api";
import { feasibleWith, gearSentence, gearSummary } from "@/lib/equipment";
import { readPlanPrefs as readPrefs, writePlanPrefs as writePrefs } from "@/lib/plan-prefs";
import { useProfile } from "@/lib/profile";
import { PlanView } from "./plan-view";

const MIN_MINUTES = 15;
const MAX_MINUTES = 60;
const STEP_MINUTES = 5;

/** Plain words for the catalog's restriction tags, one to one. */
const EASY_ON: { tag: RestrictionTag; label: string }[] = [
  { tag: "jump", label: "No jumping" },
  { tag: "floor", label: "No floor work" },
  { tag: "overhead", label: "Nothing overhead" },
  { tag: "rotation", label: "No twisting" },
  { tag: "bent_over", label: "No bending forward" },
  { tag: "spinal_flexion", label: "No crunching or curling" },
  { tag: "single_leg", label: "No balancing on one leg" },
  { tag: "inverted", label: "Nothing upside down" },
];

/** What the planner could pick at this location for this level (same test as the backend). */
export function feasibleAt(ex: CatalogExercise, location: Location, level: UserLevel): boolean {
  return feasibleWith(ex, location.equipment, level);
}

export function PlanForm() {
  const router = useRouter();
  const { auth } = useAuth();
  const profile = useProfile();
  const level = profile.level;
  const mode = profile.ai ? "hybrid" : "rules";

  const [locations, setLocations] = useState<Location[] | null>(null);
  const [catalog, setCatalog] = useState<CatalogExercise[]>([]);
  const [locationId, setLocationId] = useState<number | null>(null);
  const [minutes, setMinutes] = useState<number>(30);
  // #54: a cardio session is one timed block; a strength session may end with a cardio finisher
  const [goal, setGoal] = useState<Goal>("general_strength");
  const [finisher, setFinisher] = useState(true);
  const [tags, setTags] = useState<RestrictionTag[]>([]);
  const [excluded, setExcluded] = useState<string[]>([]);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [result, setResult] = useState<GenerateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([listLocations(), getCatalog()])
      .then(([locs, cat]) => {
        setLocations(locs);
        setCatalog(cat.exercises);
        // start from the last choices (fewer decisions before a workout)
        const prefs = readPrefs();
        const remembered = locs.find((l) => l.id === prefs.locationId);
        if (locs.length > 0) setLocationId((remembered ?? locs[0]).id);
        const m = prefs.minutes;
        if (typeof m === "number" && m >= MIN_MINUTES && m <= MAX_MINUTES && m % STEP_MINUTES === 0) {
          setMinutes(m);
        }
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : String(err)));
  }, []);

  const location = locations?.find((l) => l.id === locationId) ?? null;
  const eligible = useMemo(
    () => (location ? catalog.filter((ex) => feasibleAt(ex, location, level)) : []),
    [catalog, location, level],
  );
  // picks that no longer fit the location or level are simply not sent
  const skipped = excluded.filter((id) => eligible.some((ex) => ex.id === id));
  // cardio is offered only where the location has a cardio option at this level (#54)
  const cardioOptions = eligible.filter((ex) => ex.pattern === "cardio").length;
  const effectiveGoal: Goal = cardioOptions > 0 ? goal : "general_strength";
  const nameOf = (id: string) => catalog.find((ex) => ex.id === id)?.name ?? id;
  const canStart = canRead(auth);

  const toggle = <T,>(list: T[], item: T) =>
    list.includes(item) ? list.filter((x) => x !== item) : [...list, item];

  async function build(seed?: number) {
    if (locationId === null) return;
    setBusy(true);
    setError(null);
    writePrefs({ locationId, minutes });
    try {
      setResult(
        await generateWorkout({
          location_id: locationId,
          minutes,
          level,
          goal: effectiveGoal,
          cardio_block: finisher,
          excluded_tags: tags,
          excluded_exercise_ids: skipped,
          mode,
          ...(seed === undefined ? {} : { seed }),
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not build a workout");
    } finally {
      setBusy(false);
    }
  }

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

  return (
    <>
      <form
        className="card plan-form"
        onSubmit={(e) => {
          e.preventDefault();
          void build();
        }}
      >
        <span className="overline">Today&rsquo;s session</span>
        <h2 className="plan-title">Dial it in.</h2>
        <p className="muted">Make it your kind of day.</p>

        {locations === null ? (
          <p className="muted">Loading…</p>
        ) : locations.length === 0 ? (
          <p className="muted">
            No locations yet — <Link href="/locations">add one</Link> first.
          </p>
        ) : (
          <fieldset className="equipment location-cards">
            <legend>Where are you?</legend>
            {locations.map((l) => {
              const on = locationId === l.id;
              const gear = gearSummary(l.equipment);
              return (
                <label key={l.id} className={`loc-card ${on ? "chip-on" : ""}`} htmlFor={`loc-${l.id}`}>
                  <input
                    id={`loc-${l.id}`}
                    className="sr-only"
                    type="radio"
                    name="location"
                    checked={on}
                    onChange={() => setLocationId(l.id)}
                  />
                  <LocationCover location={l} size={48} />
                  <span className="loc-card-text">
                    <strong>{l.name}</strong>
                    <span className="loc-card-gear">
                      <span className="muted">{gear.shown}</span>
                      {gear.more > 0 && (
                        <span className="loc-card-more">
                          +{gear.more}
                          <span className="sr-only"> more</span>
                        </span>
                      )}
                    </span>
                  </span>
                  {on && (
                    <span className="loc-card-check" aria-hidden="true">
                      <CheckIcon />
                    </span>
                  )}
                </label>
              );
            })}
            {location && (
              <p className="muted loc-card-kit">
                {location.name}: {gearSentence(location.equipment)}
              </p>
            )}
          </fieldset>
        )}

        <div className="slider-block">
          <div className="row-between">
            <label htmlFor="minutes" className="label">
              Time available
            </label>
            <span className="metric metric-inline" aria-hidden="true">
              {minutes}
              <span> min</span>
            </span>
          </div>
          <input
            id="minutes"
            type="range"
            min={MIN_MINUTES}
            max={MAX_MINUTES}
            step={STEP_MINUTES}
            value={minutes}
            aria-valuetext={`${minutes} minutes`}
            onChange={(e) => setMinutes(Number(e.target.value))}
          />
          <div className="slider-scale" aria-hidden="true">
            <span>15</span>
            <span>30</span>
            <span>45</span>
            <span>60</span>
          </div>
        </div>

        {cardioOptions > 0 && (
          <fieldset className="equipment session-kind">
            <legend>What kind of session?</legend>
            <div className="chips">
              {(
                [
                  ["general_strength", "Strength"],
                  ["cardio", "Cardio"],
                ] as const
              ).map(([value, label]) => (
                <label
                  key={value}
                  className={`chip ${goal === value ? "chip-on" : ""}`}
                  htmlFor={`goal-${value}`}
                >
                  <input
                    id={`goal-${value}`}
                    type="radio"
                    name="goal"
                    checked={goal === value}
                    onChange={() => setGoal(value)}
                  />
                  {label}
                </label>
              ))}
            </div>
            {goal === "cardio" ? (
              <p className="muted small">
                One steady block on the cardio kit here, after the warm-up, for the time you have.
              </p>
            ) : (
              <label className="check-row" htmlFor="cardio-finisher">
                <input
                  id="cardio-finisher"
                  type="checkbox"
                  checked={finisher}
                  onChange={(e) => setFinisher(e.target.checked)}
                />
                Finish with 5–10 minutes of cardio when time allows (30 min or more)
              </label>
            )}
          </fieldset>
        )}

        <p className="muted plan-level">
          Planning as <strong>{level}</strong>
          {profile.ai ? ", AI ordering when available" : ", rules only"} ·{" "}
          <Link href="/profile">change in your profile</Link>
        </p>

        <details className="easy-on">
          <summary>
            Anything to go easy on today?
            {tags.length > 0 && <span className="muted"> · {tags.length} chosen</span>}
          </summary>
          <div className="chips">
            {EASY_ON.map(({ tag, label }) => (
              <label key={tag} className={`chip ${tags.includes(tag) ? "chip-on" : ""}`} htmlFor={`tag-${tag}`}>
                <input
                  id={`tag-${tag}`}
                  type="checkbox"
                  checked={tags.includes(tag)}
                  onChange={() => setTags(toggle(tags, tag))}
                />
                {label}
              </label>
            ))}
          </div>
        </details>

        <div className="not-today">
          <div className="row-between">
            <span className="label">Not today</span>
            <button
              type="button"
              className="btn btn-quiet btn-small"
              aria-haspopup="dialog"
              aria-expanded={sheetOpen}
              aria-controls="exclude-sheet"
              disabled={!location}
              onClick={() => setSheetOpen(true)}
            >
              Skip some exercises
            </button>
          </div>
          {skipped.length > 0 ? (
            <ul className="pick-chips" aria-label="Skipped exercises">
              {skipped.map((id) => (
                <li key={id}>
                  <button
                    type="button"
                    className="pick-chip"
                    aria-label={`Remove ${nameOf(id)} from the skipped list`}
                    onClick={() => setExcluded(toggle(excluded, id))}
                  >
                    {nameOf(id)}
                    <CloseIcon />
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">
              Nothing skipped. Everything you can do{location ? ` at ${location.name}` : ""} is in
              play.
            </p>
          )}
        </div>

        <button type="submit" className="btn btn-primary" disabled={busy || locationId === null}>
          {busy ? "Building…" : "Build my workout"}
        </button>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </form>

      {location && (
        <ExcludeSheet
          open={sheetOpen}
          onClose={() => setSheetOpen(false)}
          exercises={eligible}
          selected={skipped}
          onToggle={(id) => setExcluded(toggle(excluded, id))}
          locationName={location.name}
        />
      )}

      {result && (
        <PlanView
          result={result}
          catalog={catalog}
          canStart={canStart}
          starting={starting}
          startError={startError}
          onStart={start}
          onReshuffle={() => void build(1 + Math.floor(Math.random() * 1_000_000))}
          reshuffling={busy}
        />
      )}
    </>
  );
}

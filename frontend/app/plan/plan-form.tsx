"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { canRead, useAuth } from "@/components/auth-context";
import { ExcludeSheet } from "@/components/exclude-sheet";
import {
  CheckIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  CloseIcon,
  LockIcon,
} from "@/components/icons";
import { FixedChip, LimitRow, PreviewChip } from "@/components/limit-chips";
import { LocationCover } from "@/components/location-cover";
import {
  ApiError,
  generateWorkout,
  getCatalog,
  listLocations,
  sessionFromPlan,
  startSession,
  type BodyAreaOption,
  type CatalogExercise,
  type GenerateResponse,
  type Goal,
  type Location,
  type RestrictionTag,
  type UserLevel,
} from "@/lib/api";
import { feasibleWith, gearSentence, gearSummary } from "@/lib/equipment";
import { EASY_ON, limitsSummary, tagLabel } from "@/lib/limits";
import { readPlanPrefs as readPrefs, writePlanPrefs as writePrefs } from "@/lib/plan-prefs";
import { useProfile } from "@/lib/profile";
import { PlanView } from "./plan-view";

const MIN_MINUTES = 15;
const MAX_MINUTES = 60;
const STEP_MINUTES = 5;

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
  const [bodyAreas, setBodyAreas] = useState<BodyAreaOption[]>([]);
  const [locationId, setLocationId] = useState<number | null>(null);
  const [minutes, setMinutes] = useState<number>(30);
  // #54: a cardio session is one timed block; a strength session may end with a cardio finisher
  const [goal, setGoal] = useState<Goal>("general_strength");
  const [finisher, setFinisher] = useState(true);
  // #87: today's limits; the profile's "always" limits are merged in by the server
  const [tags, setTags] = useState<RestrictionTag[]>([]);
  const [areas, setAreas] = useState<string[]>([]);
  const [excluded, setExcluded] = useState<string[]>([]);
  const [limitsOpen, setLimitsOpen] = useState(false);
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
        setBodyAreas(cat.body_areas);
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
  // picks that no longer fit the location or level are simply not sent; what the profile
  // already skips for every workout is not a pick of the day
  const skipped = excluded.filter(
    (id) => eligible.some((ex) => ex.id === id) && !profile.alwaysExerciseIds.includes(id),
  );
  const todayTags = tags.filter((t) => !profile.alwaysTags.includes(t));
  const todayAreas = areas.filter((a) => !profile.alwaysBodyAreas.includes(a));
  const todayCount = todayTags.length + todayAreas.length + skipped.length;
  const alwaysCount =
    profile.alwaysTags.length + profile.alwaysBodyAreas.length + profile.alwaysExerciseIds.length;
  const areaLabel = (id: string) => bodyAreas.find((a) => a.id === id)?.label ?? id;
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
          excluded_tags: todayTags,
          excluded_body_areas: todayAreas,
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

        <section className="limits" aria-labelledby="limits-heading">
          <button
            type="button"
            className="limits-toggle"
            aria-expanded={limitsOpen}
            aria-controls="limits-body"
            onClick={() => setLimitsOpen((o) => !o)}
          >
            <span id="limits-heading" className="limits-title">
              {limitsOpen ? <ChevronDownIcon /> : <ChevronRightIcon />}
              Anything to go easy on today?
            </span>
            {todayCount + alwaysCount > 0 && (
              <span className="muted limits-count">{limitsSummary(todayCount, alwaysCount)}</span>
            )}
          </button>

          {limitsOpen ? (
            <div id="limits-body" className="limits-body">
              <LimitRow
                label="Movements"
                idPrefix="tag"
                options={EASY_ON.map(({ tag, label }) => ({ id: tag, label }))}
                selected={todayTags}
                fixed={profile.alwaysTags}
                onToggle={(id) => setTags(toggle(tags, id as RestrictionTag))}
              />
              <LimitRow
                label="Body areas to rest"
                idPrefix="area"
                options={bodyAreas.map(({ id, label }) => ({ id, label }))}
                selected={todayAreas}
                fixed={profile.alwaysBodyAreas}
                onToggle={(id) => setAreas(toggle(areas, id))}
                hint="Skips every exercise that works the area as its main muscle."
              />
              <div className="limit-row">
                <div className="row-between">
                  <span className="limit-row-label">Exercises</span>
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
                {(skipped.length > 0 || profile.alwaysExerciseIds.length > 0) && (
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
                    {profile.alwaysExerciseIds.map((id) => (
                      <li key={id}>
                        <FixedChip label={nameOf(id)} />
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <p className="muted small limits-note">
                <LockIcon />
                {alwaysCount > 0 ? (
                  <span>
                    Dashed items apply to every workout ·{" "}
                    <Link href="/profile">edit in your profile</Link>
                  </span>
                ) : (
                  <span>
                    Limits for every workout live in{" "}
                    <Link href="/profile">your profile</Link>
                  </span>
                )}
              </p>
            </div>
          ) : (
            todayCount + alwaysCount > 0 && (
              <div id="limits-body" className="limits-preview" aria-label="Chosen limits">
                {todayTags.map((t) => (
                  <PreviewChip key={t} label={tagLabel(t)} kind="today" />
                ))}
                {todayAreas.map((a) => (
                  <PreviewChip key={a} label={areaLabel(a)} kind="today" />
                ))}
                {skipped.map((id) => (
                  <PreviewChip key={id} label={nameOf(id)} kind="pick" />
                ))}
                {profile.alwaysTags.map((t) => (
                  <PreviewChip key={t} label={tagLabel(t)} kind="fixed" />
                ))}
                {profile.alwaysBodyAreas.map((a) => (
                  <PreviewChip key={a} label={areaLabel(a)} kind="fixed" />
                ))}
                {profile.alwaysExerciseIds.map((id) => (
                  <PreviewChip key={id} label={nameOf(id)} kind="fixed" />
                ))}
              </div>
            )
          )}
        </section>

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
          locked={profile.alwaysExerciseIds}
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

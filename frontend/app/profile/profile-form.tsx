"use client";

import { useEffect, useMemo, useState } from "react";
import { Avatar } from "@/components/avatar";
import { ExcludeSheet } from "@/components/exclude-sheet";
import { ChevronDownIcon, ChevronRightIcon, CloseIcon, InfoIcon } from "@/components/icons";
import { LimitRow } from "@/components/limit-chips";
import {
  ApiError,
  getCatalog,
  LEVELS,
  listLocations,
  type BodyAreaOption,
  type CatalogExercise,
  type Location,
  type RestrictionTag,
} from "@/lib/api";
import { availability, EASY_ON, limitCount, type Limits } from "@/lib/limits";
import { readPlanPrefs } from "@/lib/plan-prefs";
import {
  GOALS,
  NAME_MAX,
  photoFromFile,
  useProfileState,
  writeProfile,
  type Goal,
  type Profile,
} from "@/lib/profile";

/** The collapsed state of the "Limits for every workout" card, per device (#87). */
export const LIMITS_CARD_KEY = "awp.profile-limits-collapsed";

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(LIMITS_CARD_KEY) === "1";
  } catch {
    return false;
  }
}

function writeCollapsed(collapsed: boolean): void {
  try {
    window.localStorage.setItem(LIMITS_CARD_KEY, collapsed ? "1" : "0");
  } catch {
    /* a convenience only */
  }
}

export function ProfileForm() {
  const { profile, loaded } = useProfileState();
  if (!loaded) return <p className="muted">Loading your profile…</p>;
  return <Fields key="loaded" initial={profile} />;
}

function Fields({ initial }: { initial: Profile }) {
  const [name, setName] = useState(initial.name);
  const [goal, setGoal] = useState<Goal>(initial.goal);
  const [level, setLevel] = useState(initial.level);
  const [photo, setPhoto] = useState<string | null>(initial.photo);
  const [ai, setAi] = useState(initial.ai);
  // #87: limits for every workout
  const [alwaysTags, setAlwaysTags] = useState<RestrictionTag[]>(initial.alwaysTags);
  const [alwaysAreas, setAlwaysAreas] = useState<string[]>(initial.alwaysBodyAreas);
  const [alwaysIds, setAlwaysIds] = useState<string[]>(initial.alwaysExerciseIds);
  // mounted on the client only (after the profile loaded), so the stored state can be read here
  const [limitsOpen, setLimitsOpen] = useState(() => !readCollapsed());
  const [sheetOpen, setSheetOpen] = useState(false);
  const [catalog, setCatalog] = useState<CatalogExercise[]>([]);
  const [bodyAreas, setBodyAreas] = useState<BodyAreaOption[]>([]);
  const [locations, setLocations] = useState<Location[] | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const preview: Profile = {
    name,
    goal,
    level,
    photo,
    ai,
    alwaysTags,
    alwaysBodyAreas: alwaysAreas,
    alwaysExerciseIds: alwaysIds,
  };
  const limits: Limits = { tags: alwaysTags, bodyAreas: alwaysAreas, exerciseIds: alwaysIds };
  const count = limitCount(limits);

  useEffect(() => {
    Promise.all([getCatalog(), listLocations()])
      .then(([cat, locs]) => {
        setCatalog(cat.exercises);
        setBodyAreas(cat.body_areas);
        setLocations(locs);
      })
      .catch(() => setLocations([])); // the band is informational; the form still works
  }, []);

  // the band speaks about the location used last (the plan form remembers it), else the first
  const bandLocation = useMemo(() => {
    if (!locations?.length) return null;
    const remembered = readPlanPrefs().locationId;
    return locations.find((l) => l.id === remembered) ?? locations[0];
  }, [locations]);
  const available = useMemo(
    () =>
      bandLocation
        ? availability(catalog, bandLocation.equipment, level, limits, bodyAreas)
        : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `limits` is rebuilt every render
    [catalog, bandLocation, level, alwaysTags, alwaysAreas, alwaysIds, bodyAreas],
  );
  const nameOf = (id: string) => catalog.find((ex) => ex.id === id)?.name ?? id;
  const toggle = <T,>(list: T[], item: T) =>
    list.includes(item) ? list.filter((x) => x !== item) : [...list, item];

  return (
    <>
      <form
        className="profile-form"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            const kept = await writeProfile({
              ...preview,
              name: name.trim().replace(/\s+/g, " "),
            });
            setName(kept.name);
            setPhoto(kept.photo); // the server re-encodes the photo
            setAlwaysTags(kept.alwaysTags);
            setAlwaysAreas(kept.alwaysBodyAreas);
            setAlwaysIds(kept.alwaysExerciseIds);
            setSaved(true);
          } catch (err) {
            setError(err instanceof ApiError ? err.message : "Could not save your profile");
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="card">
          <div className="profile-photo">
            <Avatar profile={preview} size={72} />
            <div>
              <label htmlFor="profile-photo">Photo</label>
              <input
                id="profile-photo"
                type="file"
                accept="image/*"
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  if (!file) return;
                  setError(null);
                  try {
                    setPhoto(await photoFromFile(file));
                    setSaved(false);
                  } catch {
                    setError("That image could not be used. Try a JPEG or PNG.");
                  }
                }}
              />
              {photo && (
                <button
                  type="button"
                  className="btn btn-quiet btn-small"
                  onClick={() => {
                    setPhoto(null);
                    setSaved(false);
                  }}
                >
                  Remove photo
                </button>
              )}
            </div>
          </div>

          <label htmlFor="profile-name">Name</label>
          <input
            id="profile-name"
            type="text"
            value={name}
            maxLength={NAME_MAX}
            autoComplete="name"
            placeholder="How should we greet you?"
            onChange={(e) => {
              setName(e.target.value);
              setSaved(false);
            }}
          />

          <label htmlFor="profile-goal">Main goal</label>
          <select
            id="profile-goal"
            value={goal}
            onChange={(e) => {
              setGoal(e.target.value as Goal);
              setSaved(false);
            }}
          >
            {(Object.keys(GOALS) as Goal[]).map((g) => (
              <option key={g} value={g}>
                {GOALS[g]}
              </option>
            ))}
          </select>
          <p className="muted">
            A longer-term direction, separate from any one day&rsquo;s focus. Shown on your
            profile for now; suggestions will use it later.
          </p>

          <fieldset className="equipment">
            <legend>Default experience level</legend>
            {LEVELS.map((l) => (
              <label key={l} className={`chip ${level === l ? "chip-on" : ""}`}>
                <input
                  type="radio"
                  name="level"
                  value={l}
                  checked={level === l}
                  onChange={() => {
                    setLevel(l);
                    setSaved(false);
                  }}
                />
                {l}
              </label>
            ))}
          </fieldset>
          <p className="muted">
            Used whenever you plan a workout; change it here when you progress.
          </p>

          <label className={`chip ${ai ? "chip-on" : ""}`} htmlFor="profile-ai">
            <input
              id="profile-ai"
              type="checkbox"
              checked={ai}
              onChange={(e) => {
                setAi(e.target.checked);
                setSaved(false);
              }}
            />
            Let AI order my exercises when available
          </label>
          <p className="muted">
            The rules planner always checks the result and takes over when no AI provider is
            configured. Off means rules only, every time.
          </p>
        </div>

        <section className="card limits-card" aria-labelledby="always-heading">
          <button
            type="button"
            className="limits-toggle"
            aria-expanded={limitsOpen}
            aria-controls="always-body"
            onClick={() => {
              setLimitsOpen(!limitsOpen);
              writeCollapsed(limitsOpen);
            }}
          >
            <h2 id="always-heading" className="limits-title">
              {limitsOpen ? <ChevronDownIcon /> : <ChevronRightIcon />}
              Limits for every workout
            </h2>
            {count > 0 && <span className="muted limits-count">{count} set</span>}
          </button>

          {limitsOpen && (
            <div id="always-body" className="limits-body">
              <p className="muted">
                For an injury or a long-term issue. Every plan you build leaves these out, at any
                location. On the day you can add more, not remove these.
              </p>
              <LimitRow
                label="Movements"
                idPrefix="always-tag"
                options={EASY_ON.map(({ tag, label }) => ({ id: tag, label }))}
                selected={alwaysTags}
                onToggle={(id) => {
                  setAlwaysTags(toggle(alwaysTags, id as RestrictionTag));
                  setSaved(false);
                }}
              />
              <LimitRow
                label="Body areas to rest"
                idPrefix="always-area"
                options={bodyAreas.map(({ id, label }) => ({ id, label }))}
                selected={alwaysAreas}
                onToggle={(id) => {
                  setAlwaysAreas(toggle(alwaysAreas, id));
                  setSaved(false);
                }}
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
                    disabled={catalog.length === 0}
                    onClick={() => setSheetOpen(true)}
                  >
                    Choose exercises
                  </button>
                </div>
                {alwaysIds.length > 0 && (
                  <ul className="pick-chips" aria-label="Exercises always skipped">
                    {alwaysIds.map((id) => (
                      <li key={id}>
                        <button
                          type="button"
                          className="pick-chip"
                          aria-label={`Remove ${nameOf(id)} from the always-skipped list`}
                          onClick={() => {
                            setAlwaysIds(toggle(alwaysIds, id));
                            setSaved(false);
                          }}
                        >
                          {nameOf(id)}
                          <CloseIcon />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <p className="muted small limit-hint">
                  Searches the whole catalog, not one location.
                </p>
              </div>
              {count > 0 && (
                <div className="limits-band" role="status">
                  <InfoIcon />
                  <span>
                    {available && bandLocation ? (
                      <>
                        With these limits, {available.kept} of {available.total} exercises at{" "}
                        {bandLocation.name} stay available for {level === "intermediate" ? "an" : "a"}{" "}
                        {level} plan.
                      </>
                    ) : locations && locations.length === 0 ? (
                      <>Add a location to see how many exercises stay available with these limits.</>
                    ) : (
                      <>Counting what stays available…</>
                    )}{" "}
                    If a location has too few left, the plan form says so instead of forcing a
                    workout.
                  </span>
                </div>
              )}
            </div>
          )}
        </section>

        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="row">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? "Saving…" : "Save profile"}
          </button>
          {saved && (
            <span className="saved" role="status">
              Saved ✓
            </span>
          )}
        </div>
      </form>

      <ExcludeSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        exercises={catalog}
        selected={alwaysIds}
        onToggle={(id) => {
          setAlwaysIds(toggle(alwaysIds, id));
          setSaved(false);
        }}
        title="Choose exercises"
        intro="Searches the whole catalog, not one location. Tick anything to leave out of every workout."
      />
    </>
  );
}

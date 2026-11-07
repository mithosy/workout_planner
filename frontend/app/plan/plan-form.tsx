"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ApiError,
  generateWorkout,
  getCatalog,
  LEVELS,
  listLocations,
  RESTRICTION_TAGS,
  TIME_PRESETS,
  type CatalogExercise,
  type GenerateResponse,
  type Location,
  type RestrictionTag,
  type UserLevel,
} from "@/lib/api";
import { PlanView } from "./plan-view";

export function PlanForm() {
  const [locations, setLocations] = useState<Location[] | null>(null);
  const [catalog, setCatalog] = useState<CatalogExercise[]>([]);
  const [locationId, setLocationId] = useState<number | null>(null);
  const [minutes, setMinutes] = useState<number>(30);
  const [level, setLevel] = useState<UserLevel>("beginner");
  const [tags, setTags] = useState<RestrictionTag[]>([]);
  const [excluded, setExcluded] = useState<string[]>([]);
  const [showExcluded, setShowExcluded] = useState(false);
  const [result, setResult] = useState<GenerateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([listLocations(), getCatalog()])
      .then(([locs, cat]) => {
        setLocations(locs);
        setCatalog(cat.exercises);
        if (locs.length > 0) setLocationId(locs[0].id);
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : String(err)));
  }, []);

  const toggle = <T,>(list: T[], item: T) =>
    list.includes(item) ? list.filter((x) => x !== item) : [...list, item];

  return (
    <>
      <form
        className="card"
        onSubmit={async (e) => {
          e.preventDefault();
          if (locationId === null) return;
          setBusy(true);
          setError(null);
          try {
            setResult(
              await generateWorkout({
                location_id: locationId,
                minutes,
                level,
                excluded_tags: tags,
                excluded_exercise_ids: excluded,
                mode: "rules",
              }),
            );
          } catch (err) {
            setError(err instanceof ApiError ? err.message : "Could not generate a workout");
          } finally {
            setBusy(false);
          }
        }}
      >
        <h2>Settings</h2>

        <label htmlFor="location">Location</label>
        {locations === null ? (
          <p className="muted">Loading…</p>
        ) : locations.length === 0 ? (
          <p className="muted">
            No locations yet — <Link href="/locations">add one</Link> first.
          </p>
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
          <legend>Time</legend>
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

      {result && <PlanView result={result} />}
    </>
  );
}

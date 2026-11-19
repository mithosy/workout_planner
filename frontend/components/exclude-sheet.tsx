"use client";

import { useEffect, useRef, useState } from "react";
import type { CatalogExercise } from "@/lib/api";
import { EXERCISE_MEDIA_SOURCE } from "@/lib/exercise-media";
import { ExerciseFigure } from "./exercise-figure";
import { CloseIcon } from "./icons";

type Props = {
  open: boolean;
  onClose: () => void;
  /** Already limited to what the chosen location and level allow. */
  exercises: CatalogExercise[];
  selected: string[];
  onToggle: (id: string) => void;
  locationName: string;
};

const gearOf = (ex: CatalogExercise) =>
  ex.equipment.filter((e) => e !== "bodyweight").join(", ") || "bodyweight";

/** Bottom sheet for skipping exercises: search, photo thumbnails, one checkbox per row. */
export function ExcludeSheet({ open, onClose, exercises, selected, onToggle, locationName }: Props) {
  const [query, setQuery] = useState("");
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const q = query.trim().toLowerCase();
  const shown = exercises.filter(
    (ex) =>
      !q ||
      ex.name.toLowerCase().includes(q) ||
      ex.pattern.includes(q) ||
      ex.primary_muscles.some((m) => m.toLowerCase().includes(q)),
  );

  return (
    <>
      <div className={`drawer-backdrop ${open ? "open" : ""}`} onClick={onClose} aria-hidden="true" />
      <section
        id="exclude-sheet"
        className={`sheet ${open ? "open" : ""}`}
        role="dialog"
        aria-modal={open}
        aria-label="Skip some exercises"
        inert={!open}
      >
        <div className="sheet-head">
          <div>
            <h2>Skip some exercises</h2>
            <p className="muted">
              What you can do at {locationName}. Tick anything you don&rsquo;t want today.
            </p>
          </div>
          <button ref={closeRef} type="button" className="icon-btn" aria-label="Close" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>
        <input
          type="search"
          className="sheet-search"
          placeholder="Search by name or muscle"
          aria-label="Search exercises"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <ul className="sheet-list">
          {shown.map((ex) => (
            <li key={ex.id}>
              <label className="sheet-row">
                <input
                  type="checkbox"
                  aria-label={`Skip ${ex.name}`}
                  checked={selected.includes(ex.id)}
                  onChange={() => onToggle(ex.id)}
                />
                <ExerciseFigure id={ex.id} name={ex.name} size="thumb" loop={false} />
                <span className="sheet-text">
                  <strong>{ex.name}</strong>
                  <span className="muted">
                    {gearOf(ex)} · {ex.primary_muscles.join(", ") || ex.pattern}
                  </span>
                </span>
              </label>
            </li>
          ))}
          {shown.length === 0 && <li className="muted">Nothing matches.</li>}
        </ul>
        <div className="sheet-foot">
          <span className="muted">
            {selected.length} skipped · Photos:{" "}
            <a href={EXERCISE_MEDIA_SOURCE.url} target="_blank" rel="noopener noreferrer">
              {EXERCISE_MEDIA_SOURCE.name}
            </a>
          </span>
          <button type="button" className="btn btn-small" onClick={onClose}>
            Done
          </button>
        </div>
      </section>
    </>
  );
}

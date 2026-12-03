"use client";

import { useEffect, useRef, useState } from "react";
import type { CatalogExercise } from "@/lib/api";
import { ExerciseFigure } from "./exercise-figure";
import { CloseIcon } from "./icons";

type Props = {
  open: boolean;
  onClose: () => void;
  /** Already limited to what the chosen location and level allow. */
  exercises: CatalogExercise[];
  selected: string[];
  onToggle: (id: string) => void;
  /** Named in the intro: "What you can do at …". Omit for the whole-catalog sheet (#87). */
  locationName?: string;
  /** #87: ids the profile always skips — shown ticked and locked, never toggled here. */
  locked?: string[];
  title?: string;
  intro?: string;
};

const gearOf = (ex: CatalogExercise) =>
  ex.equipment.filter((e) => e !== "bodyweight").join(", ") || "bodyweight";

/** Bottom sheet for skipping exercises: search, photo thumbnails, one checkbox per row. */
export function ExcludeSheet({
  open,
  onClose,
  exercises,
  selected,
  onToggle,
  locationName,
  locked = [],
  title = "Skip some exercises",
  intro,
}: Props) {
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
        aria-label={title}
        inert={!open}
      >
        <div className="sheet-head">
          <div>
            <h2>{title}</h2>
            <p className="muted">
              {intro ??
                `What you can do at ${locationName ?? "this location"}. Tick anything you don’t want today.`}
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
          {shown.map((ex) => {
            const isLocked = locked.includes(ex.id);
            return (
              <li key={ex.id}>
                <label className={`sheet-row ${isLocked ? "is-locked" : ""}`}>
                  <input
                    type="checkbox"
                    aria-label={isLocked ? `${ex.name} is always skipped` : `Skip ${ex.name}`}
                    checked={isLocked || selected.includes(ex.id)}
                    disabled={isLocked}
                    onChange={() => onToggle(ex.id)}
                  />
                  <ExerciseFigure id={ex.id} name={ex.name} size="thumb" loop={false} />
                  <span className="sheet-text">
                    <strong>{ex.name}</strong>
                    <span className="muted">
                      {isLocked
                        ? "Always skipped · set in your profile"
                        : `${gearOf(ex)} · ${ex.primary_muscles.join(", ") || ex.pattern}`}
                    </span>
                  </span>
                </label>
              </li>
            );
          })}
          {shown.length === 0 && <li className="muted">Nothing matches.</li>}
        </ul>
        <div className="sheet-foot">
          <span className="muted">{selected.length} skipped</span>
          <button type="button" className="btn btn-small" onClick={onClose}>
            Done
          </button>
        </div>
      </section>
    </>
  );
}

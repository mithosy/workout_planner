"use client";

import { LockIcon } from "./icons";

/**
 * Chips for the Limits rows (#87), shared by the plan form and the profile. Every chip is the
 * same height whether it is a tickable label, a dashed fixed span or a button, so the rows line
 * up (`box-sizing: border-box` on the chip classes).
 */

type Option = { id: string; label: string };

type RowProps = {
  label: string;
  /** Every option in display order; the ones in `fixed` render dashed and cannot be unticked. */
  options: Option[];
  selected: string[];
  fixed?: string[];
  onToggle: (id: string) => void;
  idPrefix: string;
  hint?: string;
  /** An "always" tail on fixed chips (the plan form); the profile's own chips are plain. */
  fixedTail?: boolean;
};

export function LimitRow({
  label,
  options,
  selected,
  fixed = [],
  onToggle,
  idPrefix,
  hint,
  fixedTail = true,
}: RowProps) {
  return (
    <div className="limit-row">
      <span className="limit-row-label">{label}</span>
      <div className="chips limit-chips">
        {options.map((o) =>
          fixed.includes(o.id) ? (
            <FixedChip key={o.id} label={o.label} tail={fixedTail} />
          ) : (
            <label
              key={o.id}
              className={`chip ${selected.includes(o.id) ? "chip-on" : ""}`}
              htmlFor={`${idPrefix}-${o.id}`}
            >
              <input
                id={`${idPrefix}-${o.id}`}
                type="checkbox"
                checked={selected.includes(o.id)}
                onChange={() => onToggle(o.id)}
              />
              {o.label}
            </label>
          ),
        )}
      </div>
      {hint && <p className="muted small limit-hint">{hint}</p>}
    </div>
  );
}

/** A limit set in the profile: dashed, locked, not tickable on the day. */
export function FixedChip({ label, tail = true }: { label: string; tail?: boolean }) {
  return (
    <span className="chip chip-fixed" title="Set in your profile">
      <LockIcon />
      {label}
      {tail && <span className="chip-always">· always</span>}
    </span>
  );
}

/** The compact chip of the collapsed preview. */
export function PreviewChip({
  label,
  kind,
}: {
  label: string;
  kind: "today" | "pick" | "fixed";
}) {
  return (
    <span className={`preview-chip is-${kind}`}>
      {kind === "fixed" && <LockIcon />}
      {label}
    </span>
  );
}

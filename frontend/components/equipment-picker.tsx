"use client";

import { SELECTABLE_EQUIPMENT, type Equipment } from "@/lib/api";

type Props = { value: Equipment[]; onChange: (next: Equipment[]) => void; idPrefix: string };

export function EquipmentPicker({ value, onChange, idPrefix }: Props) {
  return (
    <fieldset className="equipment">
      <legend>Equipment</legend>
      <span className="chip chip-fixed" title="Always available">
        bodyweight
      </span>
      {SELECTABLE_EQUIPMENT.map((item) => {
        const id = `${idPrefix}-${item}`;
        const checked = value.includes(item);
        return (
          <label key={item} htmlFor={id} className={`chip ${checked ? "chip-on" : ""}`}>
            <input
              id={id}
              type="checkbox"
              checked={checked}
              onChange={(e) =>
                onChange(
                  e.target.checked ? [...value, item] : value.filter((v) => v !== item),
                )
              }
            />
            {item}
          </label>
        );
      })}
    </fieldset>
  );
}

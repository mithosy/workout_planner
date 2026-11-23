"use client";

import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  CARDIO_EQUIPMENT,
  CONDITIONING_EQUIPMENT,
  MACHINE_EQUIPMENT,
  SELECTABLE_EQUIPMENT,
  locationPhotoUrl,
  type CatalogExercise,
  type Equipment,
  type LocationInput,
  type LocationPhoto,
  type PhotoSource,
  type RecognitionInfo,
  type SavedBox,
  type UserLevel,
} from "@/lib/api";
import { plural } from "@/lib/dashboard";
import {
  EQUIPMENT_LABEL,
  PENDING_EQUIPMENT,
  countFeasible,
  mergeEquipment,
} from "@/lib/equipment";
import { CameraIcon, CheckIcon, CloseIcon, SearchIcon } from "./icons";
import { PhotoStrip, PhotoViewer, type GalleryItem } from "./location-photos";
import { PhotoRecognition, type KeptPhoto } from "./photo-recognition";

/** A photo waiting in the sheet; uploaded when the location is saved (#62). */
export type StagedPhoto = {
  key: string;
  file: File;
  url: string;
  source: PhotoSource;
  captionItems: Equipment[];
  detections: SavedBox[];
  width: number;
  height: number;
};

export type SaveExtras = {
  staged: StagedPhoto[];
  /** The staged photo to make the cover once uploaded, if the user chose one. */
  stagedCoverKey: string | null;
};

type Props = {
  open: boolean;
  /** Changes every time the sheet opens, so the fields reset to `initial`. */
  session: number;
  mode: "add" | "edit";
  initial: { name: string; equipment: Equipment[] };
  /** Workouts logged at the location being edited; a used location cannot be deleted. */
  workouts: number;
  catalog: CatalogExercise[];
  level: UserLevel;
  canWrite: boolean;
  /** Photo recognition status (#50); `null` until loaded or when the endpoint failed. */
  recognition: RecognitionInfo | null;
  /** The location being edited and its stored photos (#62); none in add mode. */
  locationId: number | null;
  photos: LocationPhoto[];
  onClose: () => void;
  onSave: (input: LocationInput, extras: SaveExtras) => Promise<void>;
  onDelete: () => Promise<void>;
  onSetCover: (photoId: number) => Promise<void>;
  onDeletePhoto: (photoId: number) => Promise<void>;
};

function describe(err: unknown): string {
  if (err instanceof ApiError) return err.status === 401 ? "Sign in to save changes." : err.message;
  return err instanceof Error ? err.message : "Something went wrong";
}

let stagedSeq = 0;

/**
 * Bottom sheet for adding or editing a location (issue #43): name, the picked equipment as
 * removable chips, a search over the equipment list, one row per item with the exercises it
 * unlocks given the other picks, and a live total of what the planner could choose from.
 * Since #62 it also holds the location's photos: a strip of thumbnails, an Add tile, and the
 * photos kept from "Identify equipment from photo", staged until Save.
 */
export function LocationSheet(props: Props) {
  const { open, session, mode, initial, workouts, catalog, level, canWrite, onClose } = props;
  const { recognition, locationId, photos } = props;
  const [prevSession, setPrevSession] = useState(session);
  const [name, setName] = useState(initial.name);
  const [picked, setPicked] = useState<Equipment[]>(initial.equipment);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // photo mode (#50) replaces the search list until the user adds the suggestions or cancels
  const [photoMode, setPhotoMode] = useState(false);
  const [staged, setStaged] = useState<StagedPhoto[]>([]);
  const [stagedCoverKey, setStagedCoverKey] = useState<string | null>(null);
  const [viewer, setViewer] = useState<number | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const stagedRef = useRef<StagedPhoto[]>([]);
  useEffect(() => {
    stagedRef.current = staged;
  }, [staged]);

  // A new opening resets the fields (state adjusted during render, not in an effect).
  if (session !== prevSession) {
    setPrevSession(session);
    setName(initial.name);
    setPicked(initial.equipment);
    setQuery("");
    setError(null);
    setBusy(false);
    setPhotoMode(false);
    for (const s of staged) URL.revokeObjectURL(s.url);
    setStaged([]);
    setStagedCoverKey(null);
    setViewer(null);
  }

  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  // object URLs of staged photos are released when the sheet unmounts
  useEffect(
    () => () => {
      for (const s of stagedRef.current) URL.revokeObjectURL(s.url);
    },
    [],
  );

  const q = query.trim().toLowerCase();
  const matches = (label: string) => !q || label.toLowerCase().includes(q);
  const toggle = (item: Equipment) =>
    setPicked((p) => (p.includes(item) ? p.filter((x) => x !== item) : [...p, item]));

  const total = countFeasible(catalog, picked, level);
  const known = SELECTABLE_EQUIPMENT.filter((item) => matches(EQUIPMENT_LABEL[item])).map(
    (item) => {
      const others = picked.filter((x) => x !== item);
      const gain =
        countFeasible(catalog, [...others, item], level) - countFeasible(catalog, others, level);
      return {
        item,
        label: EQUIPMENT_LABEL[item],
        on: picked.includes(item),
        gain,
      };
    },
  );
  const kit = known.filter(
    (row) =>
      !MACHINE_EQUIPMENT.includes(row.item) &&
      !CONDITIONING_EQUIPMENT.includes(row.item) &&
      !CARDIO_EQUIPMENT.includes(row.item),
  );
  const conditioning = known.filter((row) => CONDITIONING_EQUIPMENT.includes(row.item));
  const machines = known.filter((row) => MACHINE_EQUIPMENT.includes(row.item));
  const cardio = known.filter((row) => CARDIO_EQUIPMENT.includes(row.item));
  const pending = PENDING_EQUIPMENT.filter(matches);
  const title = mode === "add" ? "Add a location" : "Edit location";
  const photoReady = recognition?.configured ?? false;

  // ---- the gallery: stored photos first, then what is staged in this sheet (#62) ----
  const storedItems: GalleryItem[] = photos.map((p) => ({
    key: `p-${p.id}`,
    url: locationPhotoUrl(p.location_id, p.id, "full"),
    thumbUrl: locationPhotoUrl(p.location_id, p.id, "thumb"),
    source: p.source,
    captionItems: p.caption_items,
    detections: p.detections,
    width: p.width,
    height: p.height,
    createdAt: p.created_at,
    isCover: stagedCoverKey === null && p.is_cover,
    staged: false,
  }));
  const stagedItems: GalleryItem[] = staged.map((s, i) => ({
    key: s.key,
    url: s.url,
    thumbUrl: s.url,
    source: s.source,
    captionItems: s.captionItems,
    detections: s.detections,
    width: s.width,
    height: s.height,
    createdAt: null,
    // the first photo of a location without any becomes its cover on the server
    isCover: stagedCoverKey === s.key || (stagedCoverKey === null && photos.length === 0 && i === 0),
    staged: true,
  }));
  const gallery = [...storedItems, ...stagedItems];

  function stage(file: File, meta: Omit<StagedPhoto, "key" | "file" | "url">) {
    const key = `s-${++stagedSeq}`;
    const url = URL.createObjectURL(file);
    setStaged((list) => [...list, { key, file, url, ...meta }]);
    if (!meta.width || !meta.height) {
      const probe = new Image();
      probe.onload = () =>
        setStaged((list) =>
          list.map((s) =>
            s.key === key ? { ...s, width: probe.naturalWidth, height: probe.naturalHeight } : s,
          ),
        );
      probe.src = url;
    }
  }
  function addUpload(file: File) {
    stage(file, { source: "upload", captionItems: [], detections: [], width: 0, height: 0 });
  }
  function keepRecognised(kept: KeptPhoto) {
    stage(kept.file, {
      source: "recognition",
      captionItems: kept.captionItems,
      detections: kept.detections,
      width: kept.width,
      height: kept.height,
    });
  }
  function unstage(key: string) {
    setStaged((list) => {
      const gone = list.find((s) => s.key === key);
      if (gone) URL.revokeObjectURL(gone.url);
      return list.filter((s) => s.key !== key);
    });
    if (stagedCoverKey === key) setStagedCoverKey(null);
  }

  async function run(action: () => Promise<void>) {
    setError(null);
    setBusy(true);
    try {
      await action();
    } catch (err) {
      setError(describe(err));
    } finally {
      setBusy(false);
    }
  }

  async function setCover(item: GalleryItem) {
    if (item.staged) {
      setStagedCoverKey(item.key);
      return;
    }
    setStagedCoverKey(null);
    await run(() => props.onSetCover(Number(item.key.slice(2))));
  }
  async function deletePhoto(item: GalleryItem) {
    const at = gallery.findIndex((g) => g.key === item.key);
    if (item.staged) unstage(item.key);
    else await run(() => props.onDeletePhoto(Number(item.key.slice(2))));
    const remaining = gallery.length - 1;
    setViewer(remaining <= 0 ? null : Math.min(at, remaining - 1));
  }

  return (
    <>
      <div
        className={`drawer-backdrop ${open ? "open" : ""}`}
        onClick={onClose}
        aria-hidden="true"
      />
      <section
        className={`sheet loc-sheet ${open ? "open" : ""}`}
        role="dialog"
        aria-modal={open}
        aria-label={title}
        inert={!open || viewer !== null}
      >
        <div className="sheet-head">
          <h2>{title}</h2>
          <button
            ref={closeRef}
            type="button"
            className="icon-btn"
            aria-label="Close"
            onClick={onClose}
          >
            <CloseIcon />
          </button>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            run(() =>
              props.onSave({ name: name.trim(), equipment: picked }, { staged, stagedCoverKey }),
            );
          }}
        >
          {/* photo mode borrows the name field's and the footer's room for the photo (#50) */}
          {!photoMode && (
            <div>
              <label htmlFor="loc-name">Name</label>
              <input
                id="loc-name"
                className="name-input"
                value={name}
                placeholder="Home, Gym, Hotel room…"
                maxLength={80}
                required
                onChange={(e) => setName(e.target.value)}
              />
            </div>
          )}

          {!photoMode && (
            <PhotoStrip
              items={gallery}
              canWrite={canWrite}
              onAdd={addUpload}
              onOpen={(i) => setViewer(i)}
            />
          )}

          <div className="loc-sheet-row">
            <span className="label">What is there?</span>
            <span className="muted">Bodyweight is always in</span>
          </div>

          {!photoMode && (
            <div className="loc-sheet-row photo-row">
              <button
                type="button"
                className="btn btn-quiet btn-small photo-btn"
                disabled={!photoReady}
                onClick={() => setPhotoMode(true)}
              >
                <CameraIcon />
                Identify equipment from photo
              </button>
              <span className="muted small">
                {photoReady
                  ? "Sends the photo to Roboflow, then keeps it in this location’s gallery. You confirm what is added."
                  : recognition
                    ? "Photo recognition is not set up on this server."
                    : "Photo recognition is unavailable."}
              </span>
            </div>
          )}

          <div className="picked-chips" aria-live="polite">
            {picked.length === 0 ? (
              <span className="muted">Nothing picked yet — bodyweight only</span>
            ) : (
              picked.map((item) => (
                <button
                  key={item}
                  type="button"
                  className="picked-chip"
                  aria-label={`Remove ${EQUIPMENT_LABEL[item]}`}
                  onClick={() => toggle(item)}
                >
                  {EQUIPMENT_LABEL[item]}
                  <CloseIcon />
                </button>
              ))
            )}
          </div>

          {photoMode ? (
            <PhotoRecognition
              info={recognition}
              picked={picked}
              catalog={catalog}
              level={level}
              locationName={name}
              onApply={(items, kept) => {
                // merge, never remove: what was there stays, duplicates are dropped
                setPicked((p) => mergeEquipment(p, items));
                if (kept) keepRecognised(kept);
                setPhotoMode(false);
              }}
              onCancel={() => setPhotoMode(false)}
            />
          ) : (
            <>
              <div className="loc-search">
                <SearchIcon />
                <input
                  type="search"
                  className="sheet-search"
                  placeholder="Search equipment, e.g. kettlebell"
                  aria-label="Search equipment"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
                {q && (
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label="Clear search"
                    onClick={() => setQuery("")}
                  >
                    <CloseIcon />
                  </button>
                )}
              </div>

              <div className="loc-options">
                {kit.length > 0 && <span className="overline">Free weights and small kit</span>}
                {kit.map(({ item, label, on, gain }) => (
                  <label
                    key={item}
                    htmlFor={`eq-${item}`}
                    className={`eq-row ${on ? "is-on" : ""}`}
                  >
                    <span>
                      <input
                        id={`eq-${item}`}
                        type="checkbox"
                        checked={on}
                        onChange={() => toggle(item)}
                      />
                      {label}
                    </span>
                    <span className="eq-gain">+{gain} exercises</span>
                  </label>
                ))}
                {conditioning.length > 0 && (
                  <span className="overline">Conditioning and strongman kit</span>
                )}
                {conditioning.map(({ item, label, on, gain }) => (
                  <label
                    key={item}
                    htmlFor={`eq-${item}`}
                    className={`eq-row ${on ? "is-on" : ""}`}
                  >
                    <span>
                      <input
                        id={`eq-${item}`}
                        type="checkbox"
                        checked={on}
                        onChange={() => toggle(item)}
                      />
                      {label}
                    </span>
                    <span className="eq-gain">+{gain} exercises</span>
                  </label>
                ))}
                {machines.length > 0 && <span className="overline">Machines</span>}
                {machines.length > 0 && (
                  <p className="muted small">
                    A cable crossover station has two pulleys; tick &ldquo;Cable station&rdquo;
                    too so the one-pulley exercises count.
                  </p>
                )}
                {machines.map(({ item, label, on, gain }) => (
                  <label
                    key={item}
                    htmlFor={`eq-${item}`}
                    className={`eq-row ${on ? "is-on" : ""}`}
                  >
                    <span>
                      <input
                        id={`eq-${item}`}
                        type="checkbox"
                        checked={on}
                        onChange={() => toggle(item)}
                      />
                      {label}
                    </span>
                    <span className="eq-gain">+{gain} exercises</span>
                  </label>
                ))}
                {cardio.length > 0 && <span className="overline">Cardio</span>}
                {cardio.length > 0 && (
                  <p className="muted small">
                    Cardio entries are timed, not counted in sets; a bicycle or skates also need
                    &ldquo;Outdoors&rdquo;.
                  </p>
                )}
                {cardio.map(({ item, label, on, gain }) => (
                  <label
                    key={item}
                    htmlFor={`eq-${item}`}
                    className={`eq-row ${on ? "is-on" : ""}`}
                  >
                    <span>
                      <input
                        id={`eq-${item}`}
                        type="checkbox"
                        checked={on}
                        onChange={() => toggle(item)}
                      />
                      {label}
                    </span>
                    <span className="eq-gain">+{gain} exercises</span>
                  </label>
                ))}
                {pending.length > 0 && (
                  <>
                    <span className="overline">Not imported yet</span>
                    <p className="muted small">
                      In the source dataset, not in this build&rsquo;s catalog. Picking one would
                      change nothing until the import grows.
                    </p>
                    {pending.map((label) => (
                      <div key={label} className="eq-row eq-pending">
                        <span>{label}</span>
                        <span>0 exercises</span>
                      </div>
                    ))}
                  </>
                )}
                {known.length === 0 && pending.length === 0 && (
                  <p className="muted">
                    No equipment matches &ldquo;{query.trim()}&rdquo;. Clear the search to see the
                    whole list.
                  </p>
                )}
              </div>
            </>
          )}

          {!photoMode && (
            <>
              <div className="loc-total">
                <span>The planner can pick from</span>
                <strong>
                  {total} <span>exercises at your level</span>
                </strong>
              </div>

              {error && (
                <p className="error" role="alert">
                  {error}
                </p>
              )}

              <button
                type="submit"
                className="btn btn-primary"
                disabled={!canWrite || busy || !name.trim()}
              >
                <CheckIcon />
                {busy && staged.length > 0
                  ? `Saving ${plural(staged.length, "photo")}…`
                  : mode === "add"
                    ? "Add location"
                    : "Save changes"}
              </button>

              {mode === "edit" && (
                <div className="loc-delete">
                  <button
                    type="button"
                    className="link-danger"
                    disabled={!canWrite || busy || workouts > 0}
                    onClick={() => {
                      if (window.confirm(`Delete "${initial.name}"?`)) run(props.onDelete);
                    }}
                  >
                    Delete this location
                  </button>
                  <span>
                    {workouts > 0
                      ? `${plural(workouts, "workout")} logged here keep it in Progress.`
                      : "No workouts logged here."}
                  </span>
                </div>
              )}
            </>
          )}
        </form>
      </section>

      {open && viewer !== null && gallery[viewer] && (
        <PhotoViewer
          items={gallery}
          index={viewer}
          locationName={name.trim() || (locationId === null ? "New location" : "Location")}
          canWrite={canWrite}
          onIndex={setViewer}
          onClose={() => setViewer(null)}
          onSetCover={(item) => void setCover(item)}
          onDelete={(item) => void deletePhoto(item)}
        />
      )}
    </>
  );
}

"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { canRead, useAuth } from "@/components/auth-context";
import { PlayIcon, PlusIcon } from "@/components/icons";
import { LocationCover } from "@/components/location-cover";
import { LocationSheet, type SaveExtras } from "@/components/location-sheet";
import {
  ApiError,
  createLocation,
  deleteLocation,
  deleteLocationPhoto,
  getCatalog,
  getRecognitionInfo,
  listHistory,
  listLocationPhotos,
  listLocations,
  SELECTABLE_EQUIPMENT,
  setLocationCover,
  updateLocation,
  uploadLocationPhoto,
  type CatalogExercise,
  type Equipment,
  type HistoryItem,
  type Location,
  type LocationInput,
  type LocationPhoto,
  type RecognitionInfo,
  type UserLevel,
} from "@/lib/api";
import { plural, recommendLocation, sameDay } from "@/lib/dashboard";
import { bestAddition, countFeasible, gearWords } from "@/lib/equipment";
import { readPlanPrefs, writePlanPrefs } from "@/lib/plan-prefs";
import { useProfile } from "@/lib/profile";

/** The history endpoint's cap with a window; per-location counts stop there and say so. */
const HISTORY_MAX = 200;
/** Below this many feasible exercises the card says plans will be short and names the best add. */
const LOW_COUNT = 12;
const PRESETS = ["Home", "Gym", "Hotel room", "Park"];
/** Subject of the low-count hint, one per selectable item. */
const ADD_WORDS: Partial<Record<Equipment, string>> = {
  mat: "A mat",
  bench: "A bench",
  dumbbells: "Dumbbells",
  kettlebells: "Kettlebells",
  barbell: "A barbell",
  bands: "Resistance bands",
  pull_up_bar: "A pull-up bar",
  medicine_ball: "A medicine ball",
  exercise_ball: "An exercise ball",
  ez_curl_bar: "An E-Z curl bar",
  foam_roller: "A foam roller",
  lat_pulldown_machine: "A lat pulldown machine",
  seated_row_machine: "A seated row machine",
  leg_press_machine: "A leg press",
  leg_extension_machine: "A leg extension machine",
  leg_curl_machine: "A lying leg curl machine",
  seated_leg_curl_machine: "A seated leg curl machine",
  chest_press_machine: "A chest press machine",
  chest_fly_machine: "A chest fly machine",
  shoulder_press_machine: "A shoulder press machine",
  arm_curl_machine: "An arm curl machine",
  seated_dip_machine: "A seated dip machine",
  dip_station: "A dip station",
  smith_machine: "A Smith machine",
  weight_plate: "A weight plate",
  chains: "Lifting chains",
  trap_bar: "A trap bar",
  suspension_trainer: "A suspension trainer",
  gymnastic_rings: "Gymnastic rings",
  battle_rope: "A battle rope",
  climbing_rope: "A climbing rope",
  sled: "A sled",
  plyo_box: "A plyo box",
  cones: "Cones or hurdles",
  towel: "A towel",
  ab_roller: "An ab roller",
  wrist_roller: "A wrist roller",
  balance_board: "A balance board",
  heavy_bag: "A heavy bag",
  dip_belt: "A dip belt",
  neck_harness: "A neck harness",
  atlas_stone: "An atlas stone",
  axle_bar: "An axle bar",
  keg: "A keg",
  strongman_log: "A strongman log",
  sandbag: "A sandbag",
  tire: "A tyre",
  sledgehammer: "A sledgehammer",
  yoke: "A yoke",
  rickshaw_frame: "A rickshaw frame",
  cable_station: "A cable station",
  cable_crossover_station: "A cable crossover station",
  hack_squat_machine: "A hack squat machine",
  standing_calf_raise_machine: "A standing calf raise machine",
  seated_calf_raise_machine: "A seated calf raise machine",
  ab_crunch_machine: "An ab crunch machine",
  triceps_extension_machine: "A triceps extension machine",
  incline_chest_press_machine: "An incline chest press machine",
  decline_chest_press_machine: "A decline chest press machine",
  high_row_machine: "A high row machine",
  lever_row_machine: "A lever row machine",
  t_bar_row_machine: "A T-bar row machine",
  rear_delt_fly_machine: "A rear delt fly machine",
  standing_leg_curl_machine: "A standing leg curl machine",
  leverage_shrug_machine: "A leverage shrug machine",
  glute_ham_developer: "A glute-ham developer",
  back_extension_bench: "A back extension bench",
  stationary_bike: "A stationary bike",
  treadmill: "A treadmill",
  elliptical: "An elliptical trainer",
  rowing_machine: "A rowing machine",
  stair_climber: "A stair climber",
  jump_rope: "A jump rope",
  bicycle: "A bicycle",
  skates: "Skates",
  outdoors: "Room outdoors",
};

type Sheet = { mode: "add"; name?: string } | { mode: "edit"; location: Location };

function describe(err: unknown): string {
  if (err instanceof ApiError) {
    return err.status === 401 ? "Sign in to save changes." : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong";
}

const shortDate = (iso: string, now: Date) => {
  const d = new Date(iso);
  if (sameDay(d, now)) return "Today";
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
};

/**
 * Locations tab (issue #43): one card per location built around what the app does with it —
 * what the planner can pick there, what was logged there, and a way to plan there — plus the
 * add/edit sheet with searchable equipment. Counts come from the catalog and the history the
 * app already fetches; nothing is computed on the server.
 */
export function LocationsManager() {
  const router = useRouter();
  const { auth } = useAuth();
  const profile = useProfile();
  const allowed = canRead(auth);
  const [locations, setLocations] = useState<Location[] | null>(null);
  const [catalog, setCatalog] = useState<CatalogExercise[]>([]);
  const [history, setHistory] = useState<HistoryItem[] | null>(null);
  const [recognition, setRecognition] = useState<RecognitionInfo | null>(null);
  const [now, setNow] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sheet, setSheet] = useState<Sheet>({ mode: "add" });
  const [sheetOpen, setSheetOpen] = useState(false);
  const [sheetSession, setSheetSession] = useState(0);
  // the gallery of the location being edited (#62); empty in add mode or when it cannot be read
  const [photos, setPhotos] = useState<LocationPhoto[]>([]);

  useEffect(() => {
    const to = new Date();
    to.setDate(to.getDate() + 1);
    const window = { from: "2000-01-01T00:00:00.000Z", to: to.toISOString() };
    Promise.all([
      listLocations(),
      getCatalog(),
      allowed ? listHistory(HISTORY_MAX, window) : Promise.resolve(null),
      // photo recognition is optional: a failure here only hides the photo button (#50)
      getRecognitionInfo().catch(() => null),
    ])
      .then(([locs, cat, hist, rec]) => {
        setLocations(locs);
        setCatalog(cat.exercises);
        setHistory(hist);
        setRecognition(rec);
        setNow(new Date());
      })
      .catch((err) => setError(describe(err)));
  }, [allowed]);

  const canWrite = auth?.authenticated ?? false;
  const level: UserLevel = profile.level;

  async function loadPhotos(locationId: number) {
    setPhotos(allowed ? await listLocationPhotos(locationId).catch(() => []) : []);
  }
  function openSheet(next: Sheet) {
    setSheet(next);
    setSheetOpen(true);
    setSheetSession((s) => s + 1);
    setPhotos([]);
    if (next.mode === "edit") void loadPhotos(next.location.id);
  }
  async function refresh() {
    setLocations(await listLocations());
  }
  async function save(input: LocationInput, extras: SaveExtras) {
    const saved =
      sheet.mode === "edit"
        ? await updateLocation(sheet.location.id, input)
        : await createLocation(input);
    // the staged photos go up one by one once the location exists (#62)
    let failed: string | null = null;
    for (const s of extras.staged) {
      try {
        const photo = await uploadLocationPhoto(saved.id, s.file, {
          source: s.source,
          caption_items: s.captionItems,
          detections: s.detections,
        });
        if (extras.stagedCoverKey === s.key) await setLocationCover(saved.id, photo.id);
      } catch (err) {
        failed = describe(err);
        break;
      }
    }
    await refresh();
    if (failed) {
      // the location itself is saved; keep the sheet open on it so the user sees what happened
      setSheet({ mode: "edit", location: (await listLocations()).find((l) => l.id === saved.id)! });
      await loadPhotos(saved.id);
      throw new Error(`The location was saved, but a photo could not be added: ${failed}`);
    }
    setSheetOpen(false);
  }
  async function remove() {
    if (sheet.mode !== "edit") return;
    await deleteLocation(sheet.location.id);
    await refresh();
    setSheetOpen(false);
  }
  async function setCover(photoId: number) {
    if (sheet.mode !== "edit") return;
    await setLocationCover(sheet.location.id, photoId);
    await Promise.all([loadPhotos(sheet.location.id), refresh()]);
  }
  async function removePhoto(photoId: number) {
    if (sheet.mode !== "edit") return;
    await deleteLocationPhoto(sheet.location.id, photoId);
    await Promise.all([loadPhotos(sheet.location.id), refresh()]);
  }
  function planHere(loc: Location) {
    writePlanPrefs({ ...readPlanPrefs(), locationId: loc.id });
    router.push("/plan");
  }

  const loggedAt = (loc: Location) => (history ?? []).filter((h) => h.location_name === loc.name);
  const last = history?.[0] ?? null;
  const rec = locations && locations.length > 1 ? recommendLocation(locations, last) : null;
  const sheetInitial =
    sheet.mode === "edit"
      ? { name: sheet.location.name, equipment: sheet.location.equipment }
      : { name: sheet.name ?? "", equipment: [] as Equipment[] };
  const sheetWorkouts = sheet.mode === "edit" ? loggedAt(sheet.location).length : 0;

  return (
    <>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {locations === null ? (
        <p className="muted">Loading…</p>
      ) : locations.length === 0 ? (
        <FirstRun
          catalog={catalog}
          level={level}
          onPreset={(name) => openSheet({ mode: "add", name })}
        />
      ) : (
        <div className="loc-list">
          {locations.map((loc) => {
            const count = countFeasible(catalog, loc.equipment, level);
            const logged = loggedAt(loc);
            const better = count < LOW_COUNT ? bestAddition(catalog, loc.equipment, level) : null;
            const suggested = rec?.location.id === loc.id;
            return (
              <section key={loc.id} className="loc" aria-labelledby={`loc-${loc.id}`}>
                <div className="loc-head">
                  <LocationCover location={loc} />
                  <div className="loc-title">
                    {suggested && <span className="loc-badge">Suggested next</span>}
                    <h2 id={`loc-${loc.id}`}>{loc.name}</h2>
                    <p className="muted">{gearWords(loc.equipment)}</p>
                    <p className="muted loc-photos">
                      {loc.photo_count > 0 ? (
                        plural(loc.photo_count, "photo")
                      ) : canWrite ? (
                        <button
                          type="button"
                          className="link-button"
                          onClick={() => openSheet({ mode: "edit", location: loc })}
                        >
                          Add a photo
                        </button>
                      ) : (
                        "No photo yet"
                      )}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="link-button"
                    aria-label={`Edit ${loc.name}`}
                    onClick={() => openSheet({ mode: "edit", location: loc })}
                  >
                    Edit
                  </button>
                </div>
                <div className="loc-cells">
                  <div>
                    <strong className={count < LOW_COUNT ? "is-low" : ""}>{count}</strong>
                    <span>exercises at your level</span>
                  </div>
                  <div>
                    <strong>
                      {history
                        ? `${logged.length}${history.length >= HISTORY_MAX ? "+" : ""}`
                        : "—"}
                    </strong>
                    <span>{logged.length === 1 ? "workout" : "workouts"}</span>
                  </div>
                  <div>
                    <strong>
                      {logged[0] && now ? shortDate(logged[0].completed_at, now) : "—"}
                    </strong>
                    <span>last workout</span>
                  </div>
                </div>
                {better && (
                  <p className="loc-hint">
                    Short plans here. {ADD_WORDS[better.item]} would make it {better.count}{" "}
                    exercises.
                  </p>
                )}
                <button
                  type="button"
                  className={`plan-here ${suggested || locations.length === 1 ? "is-primary" : ""}`}
                  onClick={() => planHere(loc)}
                >
                  <PlayIcon />
                  Plan a workout here
                </button>
              </section>
            );
          })}
        </div>
      )}

      {locations !== null && (
        <button
          type="button"
          className="loc-add"
          disabled={!canWrite}
          onClick={() => openSheet({ mode: "add" })}
        >
          <PlusIcon />
          Add a location
        </button>
      )}
      {!canWrite && auth?.gate_enabled && (
        <p className="muted loc-note">Sign in (top right) to add or change locations.</p>
      )}

      <LocationSheet
        open={sheetOpen}
        session={sheetSession}
        mode={sheet.mode}
        initial={sheetInitial}
        workouts={sheetWorkouts}
        catalog={catalog}
        level={level}
        canWrite={canWrite}
        recognition={recognition}
        locationId={sheet.mode === "edit" ? sheet.location.id : null}
        photos={sheet.mode === "edit" ? photos : []}
        onClose={() => setSheetOpen(false)}
        onSave={save}
        onDelete={remove}
        onSetCover={setCover}
        onDeletePhoto={removePhoto}
      />
    </>
  );
}

function FirstRun({
  catalog,
  level,
  onPreset,
}: {
  catalog: CatalogExercise[];
  level: UserLevel;
  onPreset: (name: string) => void;
}) {
  const rows: { label: string; equipment: Equipment[] }[] = [
    { label: "Bodyweight", equipment: [] },
    { label: "+ Mat", equipment: ["mat"] },
    { label: "+ Dumbbells", equipment: ["dumbbells"] },
    { label: "+ Resistance bands", equipment: ["bands"] },
    { label: "+ Pull-up bar", equipment: ["pull_up_bar"] },
    { label: "Everything", equipment: [...SELECTABLE_EQUIPMENT] },
  ];
  const counts = rows.map((r) => countFeasible(catalog, r.equipment, level));
  const max = Math.max(1, ...counts);
  return (
    <>
      <section className="rec first-run" aria-labelledby="first-title">
        <span className="overline">First step</span>
        <h2 id="first-title">Add one place you train and what is there.</h2>
        <p>
          Every plan starts from a location. Add a second one later and Today will suggest between
          them.
        </p>
        <div className="presets">
          {PRESETS.map((name) => (
            <button key={name} type="button" className="preset" onClick={() => onPreset(name)}>
              {name}
            </button>
          ))}
        </div>
      </section>
      <section className="unlock" aria-labelledby="unlock-title">
        <h2 id="unlock-title">What equipment unlocks at your level</h2>
        {rows.map((r, i) => (
          <div key={r.label} className="unlock-row">
            <span>{r.label}</span>
            <span className="unlock-bar" aria-hidden="true">
              <span style={{ width: `${(counts[i] / max) * 100}%` }} />
            </span>
            <strong>{counts[i]}</strong>
          </div>
        ))}
        <p className="muted small">
          {plural(catalog.length, "exercise")} in the catalog; counts are for the {level} level. The
          same numbers update live in the add sheet as you tick equipment.
        </p>
      </section>
    </>
  );
}

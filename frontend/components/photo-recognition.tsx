"use client";

import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  recognizeEquipment,
  type CatalogExercise,
  type Equipment,
  type ProviderRun,
  type RecognitionInfo,
  type RecognizeResponse,
  type SavedBox,
  type UserLevel,
} from "@/lib/api";
import { EQUIPMENT_LABEL, countFeasible } from "@/lib/equipment";
import { CameraIcon, CheckIcon, CloseIcon } from "./icons";

type Props = {
  /** `null` while unknown or when the status endpoint failed; `configured: false` without a key. */
  info: RecognitionInfo | null;
  /** What the sheet already has; suggestions already there are shown but not re-added. */
  picked: Equipment[];
  catalog: CatalogExercise[];
  level: UserLevel;
  /** Name of the location, for the "keep this photo" row (#62); empty while unnamed. */
  locationName: string;
  /**
   * The user confirmed these; the sheet merges them (never removes anything). `keep` is the
   * photo to file in the location's gallery (#62), or null when the tick was removed.
   */
  onApply: (items: Equipment[], keep: KeptPhoto | null) => void;
  onCancel: () => void;
};

/** What the sheet stages for the gallery when the user keeps a recognised photo (#62). */
export type KeptPhoto = {
  file: File;
  width: number;
  height: number;
  detections: SavedBox[];
  captionItems: Equipment[];
};

type Status =
  { kind: "idle" } | { kind: "loading" } | { kind: "done" } | { kind: "error"; message: string };

const pct = (c: number) => `${Math.round(c * 100)}%`;

const VENDOR: Record<string, string> = {
  claude: "Anthropic",
  openai: "OpenAI",
  roboflow: "Roboflow",
};
const vendor = (name: string) => VENDOR[name] ?? name;

/** "OpenAI (vision model gpt-6-luna) and Roboflow" — who the photo goes to, from the status (#77). */
export function recognitionParties(info: RecognitionInfo): string {
  const parties: string[] = [];
  if (info.vision && (info.mode === "vision" || info.mode === "both"))
    parties.push(`${info.vision.vendor} (vision model ${info.vision.model_id})`);
  if (info.roboflow && (info.mode === "roboflow" || info.mode === "both"))
    parties.push("Roboflow");
  return parties.join(" and ") || "the configured provider";
}

/** The notes line: "OpenAI gpt-6-luna (vision) + Roboflow detector", failures named as such. */
function describeProviders(runs: ProviderRun[]): string {
  return runs
    .map((p) => {
      const role = p.name === "roboflow" ? "detector" : "vision";
      const who = `${vendor(p.name)} ${p.model_id} (${role})`;
      return p.failed ? `${who}: no answer` : who;
    })
    .join(" + ");
}

function describe(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 401) return "Sign in to use photo recognition.";
    return err.message;
  }
  if (err instanceof TypeError)
    return "Could not reach the server. Check the connection and try again.";
  return err instanceof Error ? err.message : "Something went wrong";
}

/**
 * "Identify equipment from photo" (issue #50): one photo → the detected machines as editable
 * suggestions. Nothing here touches the location: `onApply` hands the confirmed items back to
 * the sheet, which still needs its own Save. Direct matches are pre-ticked but can be removed;
 * ambiguous labels ask a question; unsupported and unknown labels are listed and add nothing.
 */
export function PhotoRecognition(props: Props) {
  const { info, picked, catalog, level, locationName, onApply, onCancel } = props;
  const [preview, setPreview] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>({ kind: "idle" });
  const [result, setResult] = useState<RecognizeResponse | null>(null);
  const [ticked, setTicked] = useState<Equipment[]>([]);
  const [answers, setAnswers] = useState<Record<number, Equipment | "skip">>({});
  // #62: the photo is kept in the location's gallery unless the user unticks it
  const [keep, setKeep] = useState(true);
  const fileRef = useRef<File | null>(null);
  // the object URL of the chosen file: released when replaced (in `choose`) or on unmount. Kept
  // in a ref rather than an effect keyed on the URL, which StrictMode would revoke on mount.
  const urlRef = useRef<string | null>(null);
  useEffect(
    () => () => {
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    },
    [],
  );

  const configured = info?.configured ?? false;

  async function choose(file: File | undefined) {
    if (!file) return;
    fileRef.current = file;
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    urlRef.current = URL.createObjectURL(file);
    setPreview(urlRef.current);
    setResult(null);
    setStatus({ kind: "loading" });
    try {
      const res = await recognizeEquipment(file);
      setResult(res);
      // pre-tick what the map resolves directly, except what the location already has
      setTicked(res.suggestions.map((s) => s.equipment).filter((e) => !picked.includes(e)));
      setAnswers({});
      setStatus({ kind: "done" });
    } catch (err) {
      setStatus({ kind: "error", message: describe(err) });
    }
  }

  const chosen: Equipment[] = [
    ...ticked,
    ...Object.values(answers).filter((a): a is Equipment => a !== "skip"),
  ].filter((e, i, arr) => !picked.includes(e) && arr.indexOf(e) === i);
  const base = countFeasible(catalog, picked, level);
  const gain = (item: Equipment) => countFeasible(catalog, [...picked, item], level) - base;
  const toggle = (item: Equipment) =>
    setTicked((t) => (t.includes(item) ? t.filter((x) => x !== item) : [...t, item]));

  const pending = result
    ? result.ambiguous.filter((a) => answers[a.detection_id] === undefined).length
    : 0;
  // detection ids that have a box on the photo (the vision model may name an item without one)
  const placed = (ids: number[]) =>
    ids.filter((id) => result?.detections.some((d) => d.id === id && d.box));
  const kept = (): KeptPhoto | null => {
    if (!keep || !result || !fileRef.current) return null;
    return {
      file: fileRef.current,
      width: result.image.width,
      height: result.image.height,
      // only placed items are kept as boxes; the vision model may name one without a place
      detections: result.detections.flatMap((d) =>
        d.box
          ? [
              {
                id: d.id,
                label: d.label,
                kind: d.kind,
                confidence: d.confidence,
                x: d.box.x,
                y: d.box.y,
                width: d.box.width,
                height: d.box.height,
              },
            ]
          : [],
      ),
      captionItems: chosen,
    };
  };

  return (
    <section className="photo-panel" aria-labelledby="photo-title">
      <div className="photo-head">
        <h3 id="photo-title">
          <CameraIcon />
          Identify from photo
        </h3>
        <button type="button" className="icon-btn" aria-label="Back to the list" onClick={onCancel}>
          <CloseIcon />
        </button>
      </div>

      {!configured ? (
        <p className="muted small">
          {info
            ? "Photo recognition is not set up on this server (no AI or Roboflow key). Pick the equipment by hand from the list."
            : "Photo recognition is unavailable right now. Pick the equipment by hand from the list."}
        </p>
      ) : (
        <>
          <p className="muted small">{info?.privacy_note}</p>
          <label
            className={`btn btn-quiet photo-pick ${status.kind === "loading" ? "is-busy" : ""}`}
          >
            <CameraIcon />
            {result || status.kind === "error" ? "Another photo" : "Take or choose a photo"}
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              capture="environment"
              aria-label="Equipment photo"
              disabled={status.kind === "loading"}
              onChange={(e) => {
                void choose(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
        </>
      )}

      {preview && status.kind !== "idle" && (
        <div className="photo-frame">
          {/* the browser applies the photo's orientation, as the server did before detecting */}
          {/* eslint-disable-next-line @next/next/no-img-element -- a local object URL of the user's file, never a static asset */}
          <img src={preview} alt="Your equipment photo" />
          {result && (
            <svg
              className="photo-boxes"
              viewBox={`0 0 ${result.image.width} ${result.image.height}`}
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              {/* boxes are optional since #77: an item named without a place has none */}
              {result.detections.flatMap((d) =>
                d.box
                  ? [
                      <g key={d.id} className={`box box-${d.kind}`}>
                        <rect
                          x={d.box.x - d.box.width / 2}
                          y={d.box.y - d.box.height / 2}
                          width={d.box.width}
                          height={d.box.height}
                          vectorEffect="non-scaling-stroke"
                        />
                        <text
                          x={d.box.x - d.box.width / 2 + 6}
                          y={d.box.y - d.box.height / 2 + 22}
                        >
                          {d.id}
                        </text>
                      </g>,
                    ]
                  : [],
              )}
            </svg>
          )}
        </div>
      )}

      <div aria-live="polite">
        {status.kind === "loading" && <p className="muted small">Looking for equipment…</p>}
        {status.kind === "error" && (
          <p className="error" role="alert">
            {status.message}
          </p>
        )}
      </div>

      {result && status.kind === "done" && (
        <div className="rec-results">
          {result.suggestions.length > 0 && (
            <>
              <span className="overline">Suggested</span>
              {result.suggestions.map((s) => {
                const already = picked.includes(s.equipment);
                const on = already || ticked.includes(s.equipment);
                return (
                  <label
                    key={s.equipment}
                    htmlFor={`rec-${s.equipment}`}
                    className={`eq-row rec-row ${on ? "is-on" : ""}`}
                  >
                    <span>
                      <input
                        id={`rec-${s.equipment}`}
                        type="checkbox"
                        checked={on}
                        disabled={already}
                        onChange={() => toggle(s.equipment)}
                      />
                      <span className="rec-text">
                        {EQUIPMENT_LABEL[s.equipment]}
                        <small className="muted">
                          {s.labels.join(", ")} · {pct(s.confidence)}
                          {placed(s.detection_ids).length > 0 &&
                            ` · box ${placed(s.detection_ids).join(", ")}`}
                          {s.source === "roboflow" && result.mode === "both" && " · detector only"}
                        </small>
                      </span>
                    </span>
                    <span className="eq-gain">
                      {already ? "already there" : `+${gain(s.equipment)} exercises`}
                    </span>
                  </label>
                );
              })}
            </>
          )}

          {result.ambiguous.map((a) => (
            <fieldset key={a.detection_id} className="rec-ambiguous">
              <legend>
                Box {a.detection_id}: {a.question}
                <small className="muted">
                  {" "}
                  “{a.label}” · {pct(a.confidence)}
                </small>
              </legend>
              {a.candidates.map((c) => (
                <label
                  key={c}
                  className={`eq-row rec-row ${answers[a.detection_id] === c ? "is-on" : ""}`}
                >
                  <span>
                    <input
                      type="radio"
                      name={`amb-${a.detection_id}`}
                      checked={answers[a.detection_id] === c}
                      onChange={() => setAnswers((x) => ({ ...x, [a.detection_id]: c }))}
                    />
                    {EQUIPMENT_LABEL[c]}
                  </span>
                  <span className="eq-gain">
                    {picked.includes(c) ? "already there" : `+${gain(c)} exercises`}
                  </span>
                </label>
              ))}
              <label className="eq-row rec-row rec-skip">
                <span>
                  <input
                    type="radio"
                    name={`amb-${a.detection_id}`}
                    checked={answers[a.detection_id] === "skip"}
                    onChange={() => setAnswers((x) => ({ ...x, [a.detection_id]: "skip" }))}
                  />
                  Not sure — skip it
                </span>
              </label>
            </fieldset>
          ))}

          {(result.unsupported.length > 0 || result.unknown.length > 0) && (
            <>
              <span className="overline">Seen, but unlocks nothing</span>
              {result.unsupported.map((u) => (
                <p key={u.detection_id} className="muted small rec-note">
                  Box {u.detection_id}: {u.label} ({pct(u.confidence)}) — {u.reason}
                </p>
              ))}
              {result.unknown.map((u) => (
                <p key={u.detection_id} className="muted small rec-note">
                  Box {u.detection_id}: “{u.label}” ({pct(u.confidence)}) is not in the equipment
                  map, so nothing is suggested for it.
                </p>
              ))}
            </>
          )}

          {result.detections.length === 0 && (
            <p className="rec-empty">No equipment recognised in this photo.</p>
          )}

          <label className="eq-row rec-row rec-keep" htmlFor="rec-keep">
            <span>
              <input
                id="rec-keep"
                type="checkbox"
                checked={keep}
                onChange={(e) => setKeep(e.target.checked)}
              />
              <span className="rec-text">
                Keep this photo in {locationName.trim() ? `${locationName.trim()}’s` : "the"}{" "}
                gallery
                <small className="muted">
                  Saved with the location, captioned with what you add here. The first photo
                  becomes the cover. Untick to keep nothing.
                </small>
              </span>
            </span>
          </label>

          <ul className="muted small rec-notes">
            {result.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
            <li>
              Recognised by {describeProviders(result.providers)} · map v{result.mapping_version}{" "}
              · shows answers above {pct(result.confidence_threshold)} (provisional).
            </li>
          </ul>

          <div className="rec-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={(chosen.length === 0 && !keep) || pending > 0}
              onClick={() => onApply(chosen, kept())}
            >
              <CheckIcon />
              {chosen.length === 0
                ? keep
                  ? "Keep the photo only"
                  : "Nothing to add"
                : `Add ${chosen.length} to location`}
            </button>
            <button type="button" className="btn btn-quiet" onClick={onCancel}>
              Cancel
            </button>
          </div>
          {pending > 0 && (
            <p className="muted small">Answer the question{pending > 1 ? "s" : ""} above first.</p>
          )}
          <p className="muted small">
            Cancel keeps nothing: no equipment and no photo. Anything the photo missed can still
            be ticked by hand after you go back to the list.
          </p>
        </div>
      )}
    </section>
  );
}

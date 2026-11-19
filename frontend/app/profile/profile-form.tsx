"use client";

import { useState, useSyncExternalStore } from "react";
import { Avatar } from "@/components/avatar";
import { LEVELS } from "@/lib/api";
import {
  GOALS,
  NAME_MAX,
  photoFromFile,
  useProfile,
  writeProfile,
  type Goal,
  type Profile,
} from "@/lib/profile";

const noop = () => () => {};
/** True once the component runs in the browser (the stored profile is only readable there). */
const useHydrated = () =>
  useSyncExternalStore(
    noop,
    () => true,
    () => false,
  );

export function ProfileForm() {
  const hydrated = useHydrated();
  const profile = useProfile();
  if (!hydrated) return <p className="muted">Loading your profile…</p>;
  return <Fields key="loaded" initial={profile} />;
}

function Fields({ initial }: { initial: Profile }) {
  const [name, setName] = useState(initial.name);
  const [goal, setGoal] = useState<Goal>(initial.goal);
  const [level, setLevel] = useState(initial.level);
  const [photo, setPhoto] = useState<string | null>(initial.photo);
  const [ai, setAi] = useState(initial.ai);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const preview: Profile = { name, goal, level, photo, ai };

  return (
    <form
      className="card"
      onSubmit={(e) => {
        e.preventDefault();
        writeProfile({ name: name.trim().replace(/\s+/g, " "), goal, level, photo, ai });
        setSaved(true);
      }}
    >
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
        A longer-term direction, separate from any one day&rsquo;s focus. Shown on your profile
        for now; suggestions will use it later.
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
      <p className="muted">Pre-selected when you plan a workout; you can still change it there.</p>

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

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="row">
        <button type="submit" className="btn">
          Save profile
        </button>
        {saved && (
          <span className="saved" role="status">
            Saved ✓
          </span>
        )}
      </div>
    </form>
  );
}

"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { canRead, useAuth } from "@/components/auth-context";
import { ChevronRightIcon } from "@/components/icons";
import { ApiError, getStats, listHistory, type HistoryItem, type Stats } from "@/lib/api";
import { ProgressCard } from "./progress-card";

const DAY_MS = 86_400_000;
/** More than any month of several workouts a day; the API's limit with a window. */
const MONTH_LIMIT = 200;

/** Date badge: the weekday for the last week, the month after that ("Tue 18" → "Oct 14"). */
function badge(iso: string): { top: string; day: string } {
  const d = new Date(iso);
  const recent = Date.now() - d.getTime() < 7 * DAY_MS;
  return {
    top: d.toLocaleDateString(undefined, recent ? { weekday: "short" } : { month: "short" }),
    day: d.toLocaleDateString(undefined, { day: "numeric" }),
  };
}
const fullDate = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "full", timeStyle: "short" });
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** "2026-11" for a date, in the browser's time zone. */
const monthKey = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
const monthStart = (key: string) => {
  const [y, m] = key.split("-").map(Number);
  return new Date(y, m - 1, 1);
};
const monthLabel = (key: string) =>
  monthStart(key).toLocaleDateString(undefined, { month: "long", year: "numeric" });

/** Every month from the first completed workout to this month, newest first. */
function monthOptions(first: string | null, now: Date): string[] {
  const keys: string[] = [];
  const start = first ? new Date(first) : now;
  const cursor = new Date(now.getFullYear(), now.getMonth(), 1);
  const floor = new Date(start.getFullYear(), start.getMonth(), 1);
  while (cursor >= floor && keys.length < 240) {
    keys.push(monthKey(cursor));
    cursor.setMonth(cursor.getMonth() - 1);
  }
  return keys;
}

export function HistoryList() {
  const { auth } = useAuth();
  const allowed = canRead(auth);
  const [stats, setStats] = useState<Stats | null>(null);
  const [month, setMonth] = useState<string | null>(null); // null = the latest workout's month
  const [items, setItems] = useState<{ month: string; list: HistoryItem[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!allowed) return;
    let active = true;
    getStats()
      .then((summary) => {
        if (!active) return;
        setError(null);
        setStats(summary);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not load progress");
      });
    return () => {
      active = false;
    };
  }, [allowed]);

  const now = new Date();
  const options = stats ? monthOptions(stats.first_completed_at, now) : [];
  const defaultMonth = stats?.last_completed_at
    ? monthKey(new Date(stats.last_completed_at))
    : monthKey(now);
  const shown = month && options.includes(month) ? month : defaultMonth;

  useEffect(() => {
    if (!allowed || !stats) return;
    let active = true;
    const from = monthStart(shown);
    const to = new Date(from.getFullYear(), from.getMonth() + 1, 1);
    listHistory(MONTH_LIMIT, { from: from.toISOString(), to: to.toISOString() })
      .then((list) => {
        if (!active) return;
        setError(null);
        setItems({ month: shown, list });
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not load history");
      });
    return () => {
      active = false;
    };
  }, [allowed, stats, shown]);

  const list = items?.month === shown ? items.list : null;

  return (
    <>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {allowed && stats && stats.completed_sessions > 0 && <ProgressCard stats={stats} />}
      {allowed && stats && (
        <section className="card" aria-live="polite">
          <div className="history-head">
            <h2>Completed workouts</h2>
            <label className="month-filter">
              <span className="sr-only">Month</span>
              <select
                aria-label="Month"
                value={shown}
                onChange={(e) => setMonth(e.target.value)}
              >
                {options.map((key) => (
                  <option key={key} value={key}>
                    {monthLabel(key)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {stats.completed_sessions === 0 ? (
            <p className="muted">
              Nothing logged yet — <Link href="/plan">generate a workout</Link>, start it and log
              your sets.
            </p>
          ) : list === null ? (
            <p className="muted">Loading {monthLabel(shown)}…</p>
          ) : list.length === 0 ? (
            <p className="muted">No workouts in {monthLabel(shown)}.</p>
          ) : (
            <>
              <p className="muted history-count">
                {plural(list.length, "workout")} in {monthLabel(shown)}
              </p>
              <ul className="history-list">
                {list.map((s) => {
                  const { top, day } = badge(s.completed_at);
                  return (
                    <li key={s.id}>
                      {/* The whole row is the link; the badge is decorative, the full date is read out. */}
                      <Link href={`/sessions/${s.id}`} className="history-row">
                        <span className="history-date" aria-hidden="true">
                          <span>{top}</span>
                          <strong>{day}</strong>
                        </span>
                        <time dateTime={s.completed_at} className="sr-only">
                          {fullDate(s.completed_at)}
                        </time>
                        <span className="history-main">
                          <span className="history-title">
                            <strong>{s.location_name}</strong>
                            <span className="muted">{s.minutes} min</span>
                          </span>
                          {/* trailing spaces keep the text readable when read as one string */}
                          <span className="history-meta">
                            <span>{plural(s.exercise_count, "exercise")} </span>
                            <span>{plural(s.sets_logged, "set")} </span>
                            {(s.cardio_minutes ?? 0) > 0 && <span>{s.cardio_minutes} min cardio </span>}
                            <span>{capitalize(s.level)}</span>
                          </span>
                          <span className="muted history-exercises">
                            {s.exercises.map((e) => e.name).join(", ")}
                          </span>
                        </span>
                        <ChevronRightIcon className="history-chevron" />
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </section>
      )}
    </>
  );
}

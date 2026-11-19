"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { canRead, useAuth } from "@/components/auth-context";
import { ChevronRightIcon } from "@/components/icons";
import {
  ApiError,
  getStats,
  listHistory,
  type HistoryItem,
  type Stats,
} from "@/lib/api";
import { ProgressCard } from "./progress-card";

const DAY_MS = 86_400_000;

/** Date badge: the weekday for the last week, the month after that ("Tue 18" → "Oct 14"). */
function badge(iso: string): { top: string; day: string } {
  const d = new Date(iso);
  const recent = Date.now() - d.getTime() < 7 * DAY_MS;
  return {
    top: d.toLocaleDateString(
      undefined,
      recent ? { weekday: "short" } : { month: "short" },
    ),
    day: d.toLocaleDateString(undefined, { day: "numeric" }),
  };
}
const fullDate = (iso: string) =>
  new Date(iso).toLocaleString(undefined, {
    dateStyle: "full",
    timeStyle: "short",
  });
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function HistoryList() {
  const { auth } = useAuth();
  const allowed = canRead(auth);
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!allowed) return;
    let active = true;
    Promise.all([listHistory(10), getStats()])
      .then(([list, summary]) => {
        if (!active) return;
        setError(null);
        setItems(list);
        setStats(summary);
      })
      .catch((err: unknown) => {
        if (active)
          setError(
            err instanceof ApiError ? err.message : "Could not load history",
          );
      });
    return () => {
      active = false;
    };
  }, [allowed]);

  return (
    <>
      {auth?.gate_enabled && !auth.authenticated && (
        <p className="muted">History is personal: sign in to see it.</p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {allowed && stats && stats.completed_sessions > 0 && (
        <ProgressCard stats={stats} />
      )}
      {allowed && items && (
        <section className="card" aria-live="polite">
          <div className="history-head">
            <h2>Completed workouts</h2>
            {items.length > 0 && (
              <span className="muted">Last {items.length}</span>
            )}
          </div>
          {items.length === 0 ? (
            <p className="muted">
              Nothing logged yet — <Link href="/plan">generate a workout</Link>,
              start it and log your sets.
            </p>
          ) : (
            <ul className="history-list">
              {items.map((s) => {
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
                        <span className="history-meta">
                          <span>{plural(s.exercise_count, "exercise")}</span>
                          <span>{plural(s.sets_logged, "set")}</span>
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
          )}
        </section>
      )}
    </>
  );
}

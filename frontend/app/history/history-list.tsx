"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { canRead, useAuth } from "@/components/auth-context";
import { ApiError, getStats, listHistory, type HistoryItem, type Stats } from "@/lib/api";
import { ProgressCard } from "./progress-card";

const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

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
        if (active) setError(err instanceof ApiError ? err.message : "Could not load history");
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
      {allowed && stats && stats.completed_sessions > 0 && <ProgressCard stats={stats} />}
      {allowed && items && (
        <section className="card" aria-live="polite">
          <h2>Completed workouts</h2>
          {items.length === 0 ? (
            <p className="muted">
              Nothing logged yet — <Link href="/plan">generate a workout</Link>, start it and log
              your sets.
            </p>
          ) : (
            <ul className="history-list">
              {items.map((s) => (
                <li key={s.id}>
                  <div className="location-row">
                    <strong>{when(s.completed_at)}</strong>
                    <span className="muted">
                      {s.location_name} · {s.minutes} min · {s.level}
                    </span>
                  </div>
                  <p>
                    {s.exercise_count} exercises · {s.sets_logged} set
                    {s.sets_logged === 1 ? "" : "s"} logged
                  </p>
                  <p className="muted">
                    {s.exercises
                      .map((e) => `${e.name} (${e.sets_logged} set${e.sets_logged === 1 ? "" : "s"})`)
                      .join(" · ")}
                  </p>
                  <Link href={`/sessions/${s.id}`}>Details</Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </>
  );
}

"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AccessGate } from "@/components/access-gate";
import {
  ApiError,
  getAuthStatus,
  getStats,
  listHistory,
  type AuthStatus,
  type HistoryItem,
  type Stats,
} from "@/lib/api";
import { ProgressCard } from "./progress-card";

const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function HistoryList() {
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let active = true;
    getAuthStatus()
      .then(async (status) => {
        const allowed = !status.gate_enabled || status.authenticated;
        const [list, summary] = allowed
          ? await Promise.all([listHistory(10), getStats()])
          : [null, null];
        if (!active) return;
        setError(null);
        setAuth(status);
        setItems(list);
        setStats(summary);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not load history");
      });
    return () => {
      active = false;
    };
  }, [reloadKey]);

  return (
    <>
      {auth?.gate_enabled && (
        <section className="card">
          <h2>Access</h2>
          <AccessGate
            status={auth}
            onChange={(next) => {
              setAuth(next);
              setReloadKey((k) => k + 1);
            }}
          />
          {!auth.authenticated && <p className="muted">History is personal: sign in to see it.</p>}
        </section>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {stats && stats.completed_sessions > 0 && <ProgressCard stats={stats} />}
      {items && (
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

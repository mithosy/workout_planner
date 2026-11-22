"use client";

import { useState } from "react";
import type { Stats, WeekBucket } from "@/lib/api";

/** "2026-11-09" → local Date (avoids the UTC shift of `new Date(iso)`). */
function localDate(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}
const dayMonth = (iso: string) =>
  localDate(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const compact = (n: number) =>
  n >= 10_000 ? `${(n / 1000).toFixed(1)}K` : Math.round(n).toLocaleString();

/** Clean integer axis: 0 … top, where top is the smallest "nice" number ≥ the data maximum. */
function axis(max: number): { top: number; ticks: number[] } {
  const top = max <= 2 ? 2 : max <= 4 ? 4 : max <= 6 ? 6 : Math.ceil(max / 5) * 5;
  return { top, ticks: [0, top / 2, top] };
}

function WeeklyChart({ weeks }: { weeks: WeekBucket[] }) {
  const [active, setActive] = useState<number | null>(null);
  const { top, ticks } = axis(Math.max(...weeks.map((w) => w.sessions)));
  const last = weeks.length - 1;
  const shown = active !== null ? weeks[active] : null;

  return (
    <figure className="chart">
      <figcaption>
        Workouts per week <span className="muted">· last {weeks.length} weeks</span>
      </figcaption>
      <div className="chart-body" role="group" aria-label="Workouts per week, last 8 weeks">
        <div className="chart-yaxis" aria-hidden="true">
          {[...ticks].reverse().map((t) => (
            <span key={t}>{t}</span>
          ))}
        </div>
        <div className="chart-plot">
          {ticks.map((t) => (
            <span
              key={t}
              className="chart-grid"
              style={{ bottom: `${(t / top) * 100}%` }}
              aria-hidden="true"
            />
          ))}
          {weeks.map((w, i) => (
            <div
              key={w.week_start}
              className={`chart-slot ${active === i ? "is-active" : ""}`}
              tabIndex={0}
              role="img"
              aria-label={`Week of ${dayMonth(w.week_start)}: ${plural(w.sessions, "workout")}, ${plural(w.sets, "set")}`}
              onPointerEnter={() => setActive(i)}
              onPointerLeave={() => setActive((a) => (a === i ? null : a))}
              onFocus={() => setActive(i)}
              onBlur={() => setActive((a) => (a === i ? null : a))}
            >
              {w.sessions > 0 && (
                <span className="chart-bar" style={{ height: `${(w.sessions / top) * 100}%` }}>
                  {/* selective label: only the current week carries its value on the cap */}
                  {i === last && <span className="chart-cap">{w.sessions}</span>}
                </span>
              )}
            </div>
          ))}
          {shown && active !== null && (
            <div
              className={`chart-tip ${active === 0 ? "tip-start" : active === last ? "tip-end" : ""}`}
              style={{
                left: `${((active + 0.5) / weeks.length) * 100}%`,
                // above the bar, but never further than the top of the plot area
                bottom: `min(calc(${(shown.sessions / top) * 100}% + 10px), calc(100% - 30px))`,
              }}
              role="status"
            >
              <strong>{plural(shown.sessions, "workout")}</strong> · {plural(shown.sets, "set")}
              <span className="muted">Week of {dayMonth(shown.week_start)}</span>
            </div>
          )}
        </div>
        <div className="chart-xaxis" aria-hidden="true">
          {weeks.map((w, i) => (
            <span key={w.week_start} className={i % 2 === last % 2 ? "" : "xl-minor"}>
              {dayMonth(w.week_start)}
            </span>
          ))}
        </div>
      </div>
      <details>
        <summary>Table view</summary>
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">Week of</th>
              <th scope="col">Workouts</th>
              <th scope="col">Sets</th>
            </tr>
          </thead>
          <tbody>
            {weeks.map((w) => (
              <tr key={w.week_start}>
                <th scope="row">{dayMonth(w.week_start)}</th>
                <td>{w.sessions}</td>
                <td>{w.sets}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

export function ProgressCard({ stats }: { stats: Stats }) {
  const maxPattern = Math.max(1, ...stats.patterns.map((p) => p.sets));
  return (
    <section className="card" aria-labelledby="progress-heading">
      <h2 id="progress-heading">Progress</h2>

      <div className="tiles">
        <div className="tile">
          <span className="tile-label">Workouts</span>
          <span className="tile-value">{compact(stats.completed_sessions)}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Last 7 days</span>
          <span className="tile-value">{stats.sessions_last_7_days}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Total minutes</span>
          <span className="tile-value">{compact(stats.total_minutes)}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Sets logged</span>
          <span className="tile-value">{compact(stats.sets_logged)}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Cardio minutes</span>
          <span className="tile-value">
            {(stats.cardio_minutes ?? 0) > 0 ? compact(stats.cardio_minutes ?? 0) : "—"}
          </span>
        </div>
        <div className="tile">
          <span className="tile-label">Average effort</span>
          <span className="tile-value">
            {stats.average_effort !== null ? stats.average_effort : "—"}
            {stats.average_effort !== null && <span className="tile-unit"> / 10</span>}
          </span>
        </div>
        <div className="tile">
          <span className="tile-label">Total volume</span>
          <span className="tile-value">
            {stats.total_volume_kg > 0 ? compact(stats.total_volume_kg) : "—"}
            {stats.total_volume_kg > 0 && <span className="tile-unit"> kg</span>}
          </span>
        </div>
      </div>
      <p className="muted">
        {plural(stats.sessions_last_30_days, "workout")} in the last 30 days
      </p>

      <WeeklyChart weeks={stats.weeks} />

      {stats.patterns.length > 0 && (
        <>
          <h3>Sets by movement pattern</h3>
          <ul className="rank-list">
            {stats.patterns.map((p) => (
              <li key={p.pattern}>
                <span className="rank-name">{p.pattern.replace("_", " ")}</span>
                <span className="rank-track" aria-hidden="true">
                  <span className="rank-bar" style={{ width: `${(p.sets / maxPattern) * 100}%` }} />
                </span>
                <span className="rank-value">{p.sets}</span>
              </li>
            ))}
          </ul>
        </>
      )}

      {stats.top_exercises.length > 0 && (
        <>
          <h3>Most trained exercises</h3>
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Exercise</th>
                <th scope="col">Workouts</th>
                <th scope="col">Sets</th>
                <th scope="col">Best kg</th>
              </tr>
            </thead>
            <tbody>
              {stats.top_exercises.map((e) => (
                <tr key={e.exercise_id}>
                  <th scope="row">{e.name}</th>
                  <td>{e.sessions}</td>
                  <td>{e.sets}</td>
                  <td>{e.best_weight_kg ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}

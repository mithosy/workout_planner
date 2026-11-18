"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AccessGate } from "@/components/access-gate";
import {
  ActivityIcon,
  ChevronRightIcon,
  FlameIcon,
  PlayIcon,
} from "@/components/icons";
import {
  ApiError,
  getAuthStatus,
  listHistory,
  listLocations,
  type AuthStatus,
  type HistoryItem,
  type Location,
} from "@/lib/api";
import {
  addDays,
  coversBackTo,
  HISTORY_LIMIT,
  minutesBetween,
  plural,
  recommendLocation,
  sessionMinutes,
  startOfDay,
  startOfWeek,
  streakDays,
  weekBuckets,
  wholeMinutes,
} from "@/lib/dashboard";
import { BackendStatus } from "./backend-status";
import { CatalogSummary } from "./catalog-summary";

const DAY_LETTERS = ["M", "T", "W", "T", "F", "S", "S"];
const shortDate = (d: Date) => d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
const weekday = (d: Date) => d.toLocaleDateString(undefined, { weekday: "long" });

/**
 * The Today screen from the design handoff: streak, active workout time (today / this week) with a
 * day chart, the last workout, a suggested next location and the Start workout button.
 * Everything is computed in the browser from the completed-sessions list and the saved locations.
 */
export function TodayDashboard() {
  const [now, setNow] = useState<Date | null>(null);
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [locations, setLocations] = useState<Location[] | null>(null);
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [period, setPeriod] = useState<"day" | "week">("week");
  const [day, setDay] = useState<number | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let active = true;
    Promise.all([getAuthStatus(), listLocations()])
      .then(async ([status, locs]) => {
        const allowed = !status.gate_enabled || status.authenticated;
        const history = allowed ? await listHistory(HISTORY_LIMIT) : null;
        if (!active) return;
        setNow(new Date()); // client-only: the server render has no "today"
        setError(null);
        setAuth(status);
        setLocations(locs);
        setItems(history);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not reach the backend");
      });
    return () => {
      active = false;
    };
  }, [reloadKey]);

  const allowed = auth !== null && (!auth.gate_enabled || auth.authenticated);
  const last = items?.[0] ?? null;
  const rec = locations ? recommendLocation(locations, last) : null;

  return (
    <>
      <header className="today-top">
        <span className="brand">
          <ActivityIcon />
          Anywhere
        </span>
        {now && (
          <span className="overline">
            {now.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}
          </span>
        )}
      </header>

      <span className="overline">Your day, your pace</span>
      <h1>
        Ready when
        <br />
        you are.
      </h1>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {auth?.gate_enabled && !auth.authenticated && (
        <section className="card" aria-labelledby="gate-heading">
          <h2 id="gate-heading">Sign in to see your week</h2>
          <AccessGate
            status={auth}
            onChange={(next) => {
              setAuth(next);
              setReloadKey((k) => k + 1);
            }}
          />
          <p className="muted gate-note">
            Your workouts are personal. Planning works without signing in; saving needs it.
          </p>
        </section>
      )}

      {allowed && items && now && <WeekSummary items={items} now={now} period={period} onPeriod={setPeriod} day={day} onDay={setDay} />}

      {allowed && items && items.length === 0 && (
        <section className="card">
          <h2>Your first workout is ahead</h2>
          <p className="muted">
            Once you finish a workout, your streak, active minutes and last session appear here.
          </p>
        </section>
      )}

      {allowed && last && now && <LastWorkout item={last} />}

      <section className="rec" aria-labelledby="rec-heading">
        <span className="overline">Suggested next location</span>
        {rec ? (
          <>
            <h2 id="rec-heading">{rec.location.name}</h2>
            <p>{rec.reason}</p>
          </>
        ) : locations && locations.length === 0 ? (
          <>
            <h2 id="rec-heading">No locations yet</h2>
            <p>
              <Link href="/locations">Add where you train</Link> and the equipment there, then
              start your first workout.
            </p>
          </>
        ) : (
          <h2 id="rec-heading" className="muted">
            …
          </h2>
        )}
      </section>

      <Link href="/plan" className="btn btn-primary">
        <PlayIcon />
        Start workout
      </Link>

      <details className="card about">
        <summary>About this build</summary>
        <h2 id="catalog-heading">Exercise catalog</h2>
        <CatalogSummary />
        <h2 id="backend-heading">Backend</h2>
        <BackendStatus />
      </details>
    </>
  );
}

type SummaryProps = {
  items: HistoryItem[];
  now: Date;
  period: "day" | "week";
  onPeriod: (p: "day" | "week") => void;
  day: number | null;
  onDay: (i: number | null) => void;
};

function WeekSummary({ items, now, period, onPeriod, day, onDay }: SummaryProps) {
  const buckets = weekBuckets(items, now);
  const todayIdx = buckets.findIndex((b) => b.today);
  const streak = streakDays(items, now);
  const trainedToday = buckets[todayIdx]?.count > 0;

  const monday = startOfWeek(now);
  const today = startOfDay(now);
  const weekTotal = buckets.reduce((n, b) => n + b.minutes, 0);
  const todayTotal = buckets[todayIdx]?.minutes ?? 0;

  let comparison: string;
  if (period === "week") {
    const lastWeekStart = addDays(monday, -7);
    if (coversBackTo(items, lastWeekStart)) {
      const lastWeekToDate = minutesBetween(items, lastWeekStart, addDays(now, -7));
      const diff = Math.round(weekTotal - lastWeekToDate);
      comparison =
        diff === 0
          ? `Same as last week by ${weekday(now)}`
          : `${Math.abs(diff)} min ${diff > 0 ? "more" : "less"} than last week by ${weekday(now)}`;
    } else {
      comparison = `${plural(buckets.reduce((n, b) => n + b.count, 0), "workout")} this week`;
    }
  } else {
    const yesterday = minutesBetween(items, addDays(today, -1), today);
    const diff = Math.round(todayTotal - yesterday);
    comparison =
      todayTotal === 0 && yesterday === 0
        ? "No workout yet today"
        : diff === 0
          ? "Same as yesterday"
          : `${Math.abs(diff)} min ${diff > 0 ? "more" : "less"} than yesterday`;
  }

  const max = Math.max(1, ...buckets.map((b) => b.minutes));
  const detail = (i: number) => {
    const b = buckets[i];
    return `${shortDate(b.date)} · ${
      b.future ? "Not yet" : `${wholeMinutes(b.minutes)} min active · ${plural(b.count, "workout")}`
    }`;
  };

  return (
    <>
      <div className="streak">
        <div className="streak-text">
          <FlameIcon />
          <div>
            <strong>{streak === 0 ? "No streak yet" : `${streak}-day streak`}</strong>
            <small>
              {streak === 0
                ? "A workout today starts one."
                : trainedToday
                  ? "You showed up today."
                  : "Keep it going today."}
            </small>
          </div>
        </div>
        <div
          className="streak-days"
          aria-label={`This week: ${buckets
            .filter((b) => b.count > 0)
            .map((b) => weekday(b.date))
            .join(", ") || "no workouts yet"}`}
        >
          {buckets.map((b, i) => (
            <span
              key={i}
              className={`streak-day ${b.count > 0 ? "done" : ""} ${b.today ? "today" : ""}`}
              aria-hidden="true"
            >
              {DAY_LETTERS[i]}
            </span>
          ))}
        </div>
      </div>

      <section className="card" aria-labelledby="time-heading">
        <div className="time-head">
          <span className="label" id="time-heading">
            Active workout time
          </span>
          <div className="segment" role="group" aria-label="Period">
            <button type="button" aria-pressed={period === "day"} onClick={() => onPeriod("day")}>
              Today
            </button>
            <button type="button" aria-pressed={period === "week"} onClick={() => onPeriod("week")}>
              Week
            </button>
          </div>
        </div>
        <div className="metric">
          {wholeMinutes(period === "week" ? weekTotal : todayTotal)}
          <span> min</span>
        </div>
        <p className="muted">{comparison}</p>
        <div className="day-chart" role="group" aria-label="Daily workout time. Hover, focus or tap a day">
          {buckets.map((b, i) => (
            <button
              key={i}
              type="button"
              className="day-col"
              aria-label={detail(i)}
              aria-pressed={day === i}
              onClick={() => onDay(i)}
              onPointerEnter={(e) => e.pointerType !== "touch" && onDay(i)}
              onFocus={() => onDay(i)}
            >
              <span
                className={`day-bar ${b.future ? "future" : ""}`}
                style={{ height: b.minutes > 0 ? `${Math.max(6, (b.minutes / max) * 56)}px` : "3px" }}
              />
              <span>{DAY_LETTERS[i]}</span>
            </button>
          ))}
        </div>
        <p className="day-detail" aria-live="polite">
          {day === null ? "Hover or tap a day for its time." : detail(day)}
        </p>
      </section>
    </>
  );
}

function LastWorkout({ item }: { item: HistoryItem }) {
  const done = new Date(item.completed_at);
  const minutes = sessionMinutes(item);
  return (
    <section aria-labelledby="last-heading">
      <span className="overline" id="last-heading">
        Last workout
      </span>
      <Link
        href={`/sessions/${item.id}`}
        className="last-workout"
        aria-label={`Last workout: ${shortDate(done)} at ${item.location_name}, ${plural(item.exercise_count, "exercise")}`}
      >
        <span className="overline">
          <span>
            {shortDate(done)} · {item.location_name}
          </span>
          <ChevronRightIcon />
        </span>
        <strong>
          {plural(item.exercise_count, "exercise")} · {item.level}
        </strong>
        <span className="muted">
          {wholeMinutes(minutes)} min active · {plural(item.sets_logged, "set")} logged
        </span>
      </Link>
    </section>
  );
}

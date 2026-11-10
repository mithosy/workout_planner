"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getAuthStatus, getStats, type Stats } from "@/lib/api";

/** Three headline numbers on the home screen; hidden when signed out or nothing is logged. */
export function HomeGlance() {
  const [stats, setStats] = useState<Stats | null>(null);

  useEffect(() => {
    let active = true;
    getAuthStatus()
      .then(async (a) => (!a.gate_enabled || a.authenticated ? getStats() : null))
      .then((s) => {
        if (active) setStats(s);
      })
      .catch(() => {
        /* the glance is optional: stay hidden when the backend is unreachable */
      });
    return () => {
      active = false;
    };
  }, []);

  if (!stats || stats.completed_sessions === 0) return null;
  return (
    <section className="card" aria-labelledby="glance-heading">
      <h2 id="glance-heading">Your progress</h2>
      <div className="tiles">
        <div className="tile">
          <span className="tile-label">Last 7 days</span>
          <span className="tile-value">{stats.sessions_last_7_days}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Workouts</span>
          <span className="tile-value">{stats.completed_sessions}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Total minutes</span>
          <span className="tile-value">{stats.total_minutes.toLocaleString()}</span>
        </div>
      </div>
      <p>
        <Link href="/history">See progress and history</Link>
      </p>
    </section>
  );
}

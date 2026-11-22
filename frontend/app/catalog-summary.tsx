"use client";

import { useEffect, useState } from "react";
import { getCatalog, type Catalog } from "@/lib/api";

export function CatalogSummary() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getCatalog()
      .then(setCatalog)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : String(err)));
  }, []);

  if (error) return <p className="error">Catalog unavailable: {error}</p>;
  if (!catalog) return <p className="muted">Loading catalog…</p>;
  const { provenance, exercises } = catalog;
  const byLevel = exercises.reduce<Record<string, number>>((acc, e) => {
    acc[e.level] = (acc[e.level] ?? 0) + 1;
    return acc;
  }, {});
  return (
    <dl>
      <dt>Exercises</dt>
      <dd>
        {exercises.length} ({Object.entries(byLevel).map(([l, n]) => `${n} ${l}`).join(", ")})
      </dd>
      <dt>Source</dt>
      <dd>
        <a href={provenance.repository} rel="noreferrer" target="_blank">
          free-exercise-db
        </a>{" "}
        @ {provenance.commit.slice(0, 7)} — {provenance.license}
      </dd>
      <dt>Photos</dt>
      <dd>
        Two frames per exercise imported from the same repository at the pinned commit and served
        from this app&rsquo;s database; the repository publishes them under the Unlicense, though
        the photos&rsquo; original authorship is not documented there.
      </dd>
    </dl>
  );
}

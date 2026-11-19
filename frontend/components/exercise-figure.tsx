"use client";

import { useEffect, useState } from "react";
import { exerciseFrames } from "@/lib/exercise-media";

type Size = "thumb" | "small" | "large";
const FRAME_MS = 1100;

/**
 * A looping two-frame demonstration (start → end position) from the photos shipped with the app.
 * Stays on the first frame under prefers-reduced-motion or when `loop` is false, and renders
 * nothing if a photo fails to load, so a missing picture never leaves a broken box behind.
 */
export function ExerciseFigure({
  id,
  name,
  size = "small",
  loop = true,
}: {
  id: string;
  name: string;
  size?: Size;
  loop?: boolean;
}) {
  const [frame, setFrame] = useState(0);
  const [failed, setFailed] = useState(false);
  const [start, end] = exerciseFrames(id);

  useEffect(() => {
    if (!loop || failed) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = window.setInterval(() => setFrame((f) => (f === 0 ? 1 : 0)), FRAME_MS);
    return () => window.clearInterval(timer);
  }, [loop, failed]);

  if (failed) return null;
  return (
    <span className={`figure figure-${size}`} role="img" aria-label={`${name}: start and end position`}>
      {/* eslint-disable-next-line @next/next/no-img-element -- served by the backend, not a static asset */}
      <img
        src={start}
        alt=""
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        data-shown={frame === 0}
        onError={() => setFailed(true)}
      />
      {/* eslint-disable-next-line @next/next/no-img-element -- served by the backend, not a static asset */}
      <img
        src={end}
        alt=""
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        data-shown={frame === 1}
        onError={() => setFailed(true)}
      />
    </span>
  );
}

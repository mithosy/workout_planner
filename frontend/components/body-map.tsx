/**
 * Front and back silhouettes with the regions a workout targets lit up. Regions are keyed by the
 * catalog's primary-muscle names, so the map never needs editing when the plan changes.
 */
type Shape =
  | { kind: "circle"; cx: number; cy: number; r: number }
  | { kind: "ellipse"; cx: number; cy: number; rx: number; ry: number }
  | { kind: "rect"; x: number; y: number; w: number; h: number; rx?: number };

const F = 0; // front figure x offset
const B = 70; // back figure x offset

/** Muscle name (as in the catalog) → highlight shapes. Some muscles show on both figures. */
export const REGIONS: Record<string, Shape[]> = {
  shoulders: [
    { kind: "circle", cx: F + 24, cy: 38, r: 5 },
    { kind: "circle", cx: F + 56, cy: 38, r: 5 },
    { kind: "circle", cx: B + 24, cy: 38, r: 5 },
    { kind: "circle", cx: B + 56, cy: 38, r: 5 },
  ],
  chest: [
    { kind: "ellipse", cx: F + 33, cy: 46, rx: 7, ry: 6 },
    { kind: "ellipse", cx: F + 47, cy: 46, rx: 7, ry: 6 },
  ],
  abdominals: [{ kind: "rect", x: F + 33, y: 56, w: 14, h: 26, rx: 4 }],
  biceps: [
    { kind: "rect", x: F + 10, y: 42, w: 8, h: 18, rx: 4 },
    { kind: "rect", x: F + 62, y: 42, w: 8, h: 18, rx: 4 },
  ],
  quadriceps: [
    { kind: "rect", x: F + 29, y: 102, w: 7, h: 36, rx: 3.5 },
    { kind: "rect", x: F + 44, y: 102, w: 7, h: 36, rx: 3.5 },
  ],
  adductors: [
    { kind: "rect", x: F + 36, y: 100, w: 3, h: 26, rx: 1.5 },
    { kind: "rect", x: F + 41, y: 100, w: 3, h: 26, rx: 1.5 },
  ],
  abductors: [
    { kind: "rect", x: F + 25, y: 98, w: 4, h: 26, rx: 2 },
    { kind: "rect", x: F + 51, y: 98, w: 4, h: 26, rx: 2 },
  ],
  calves: [
    { kind: "rect", x: F + 28, y: 156, w: 8, h: 22, rx: 4 },
    { kind: "rect", x: F + 44, y: 156, w: 8, h: 22, rx: 4 },
    { kind: "rect", x: B + 28, y: 156, w: 8, h: 22, rx: 4 },
    { kind: "rect", x: B + 44, y: 156, w: 8, h: 22, rx: 4 },
  ],
  traps: [{ kind: "ellipse", cx: B + 40, cy: 36, rx: 10, ry: 5 }],
  "middle back": [{ kind: "rect", x: B + 30, y: 44, w: 20, h: 18, rx: 4 }],
  lats: [
    { kind: "rect", x: B + 26, y: 48, w: 6, h: 22, rx: 3 },
    { kind: "rect", x: B + 48, y: 48, w: 6, h: 22, rx: 3 },
  ],
  "lower back": [{ kind: "rect", x: B + 33, y: 64, w: 14, h: 14, rx: 3 }],
  triceps: [
    { kind: "rect", x: B + 10, y: 42, w: 8, h: 18, rx: 4 },
    { kind: "rect", x: B + 62, y: 42, w: 8, h: 18, rx: 4 },
  ],
  glutes: [
    { kind: "ellipse", cx: B + 32, cy: 92, rx: 7, ry: 6 },
    { kind: "ellipse", cx: B + 48, cy: 92, rx: 7, ry: 6 },
  ],
  hamstrings: [
    { kind: "rect", x: B + 29, y: 104, w: 7, h: 30, rx: 3.5 },
    { kind: "rect", x: B + 44, y: 104, w: 7, h: 30, rx: 3.5 },
  ],
  forearms: [
    { kind: "rect", x: F + 10, y: 64, w: 8, h: 20, rx: 4 },
    { kind: "rect", x: F + 62, y: 64, w: 8, h: 20, rx: 4 },
  ],
  neck: [{ kind: "rect", x: B + 36, y: 28, w: 8, h: 6, rx: 3 }],
};

function Silhouette({ dx }: { dx: number }) {
  return (
    <g className="body-base">
      <circle cx={dx + 40} cy={18} r={11} />
      <rect x={dx + 24} y={32} width={32} height={58} rx={10} />
      <rect x={dx + 8} y={36} width={12} height={52} rx={6} />
      <rect x={dx + 60} y={36} width={12} height={52} rx={6} />
      <rect x={dx + 25} y={92} width={14} height={60} rx={7} />
      <rect x={dx + 41} y={92} width={14} height={60} rx={7} />
      <rect x={dx + 26} y={152} width={12} height={30} rx={6} />
      <rect x={dx + 42} y={152} width={12} height={30} rx={6} />
    </g>
  );
}

function Region({ shape, opacity }: { shape: Shape; opacity: number }) {
  if (shape.kind === "circle") return <circle cx={shape.cx} cy={shape.cy} r={shape.r} opacity={opacity} />;
  if (shape.kind === "ellipse")
    return <ellipse cx={shape.cx} cy={shape.cy} rx={shape.rx} ry={shape.ry} opacity={opacity} />;
  return <rect x={shape.x} y={shape.y} width={shape.w} height={shape.h} rx={shape.rx} opacity={opacity} />;
}

/** `counts`: muscle name → number of exercises in the plan that target it first. */
export function BodyMap({ counts, className }: { counts: Record<string, number>; className?: string }) {
  const lit = Object.entries(counts).filter(([m, n]) => n > 0 && REGIONS[m]);
  const max = Math.max(1, ...lit.map(([, n]) => n));
  const label = lit.length
    ? `Body map: ${lit.map(([m, n]) => `${m} (${n})`).join(", ")}`
    : "Body map: no main muscles recorded for this plan";
  return (
    <svg className={className} viewBox="0 0 150 192" role="img" aria-label={label}>
      <Silhouette dx={F} />
      <Silhouette dx={B} />
      <g className="body-lit">
        {lit.flatMap(([m, n]) =>
          REGIONS[m].map((shape, i) => (
            <Region key={`${m}-${i}`} shape={shape} opacity={0.45 + 0.55 * (n / max)} />
          )),
        )}
      </g>
      <text x={F + 40} y={190} textAnchor="middle" className="body-caption">
        front
      </text>
      <text x={B + 40} y={190} textAnchor="middle" className="body-caption">
        back
      </text>
    </svg>
  );
}

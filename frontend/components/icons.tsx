import type { SVGProps } from "react";

/** Small inline icon set (outline, 24-unit grid), so the UI needs no icon dependency. */
type Props = SVGProps<SVGSVGElement>;

const base = {
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.8,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
  focusable: false,
};

export const HouseIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M3 10.5 12 3l9 7.5" />
    <path d="M5 9.5V21h14V9.5" />
    <path d="M10 21v-6h4v6" />
  </svg>
);

export const ChartIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M3 3v18h18" />
    <path d="M7 15l4-4 4 3 5-6" />
  </svg>
);

export const PinIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11Z" />
    <circle cx="12" cy="10" r="2.5" />
  </svg>
);

export const ActivityIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M22 12h-4l-3 8-6-16-3 8H2" />
  </svg>
);

export const FlameIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M12 22c4.4 0 7-2.8 7-6.5 0-3-1.8-5-3.2-7-.5 1.6-1.4 2.6-2.3 3 .1-3-1-6.2-3.8-8.5C9.6 7 5 9.2 5 15.5 5 19.2 7.6 22 12 22Z" />
  </svg>
);

export const PlayIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M7 4.5v15l12-7.5Z" />
  </svg>
);

export const ChevronLeftIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="m15 6-6 6 6 6" />
  </svg>
);

export const ChevronRightIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="m9 6 6 6-6 6" />
  </svg>
);

export const ChevronDownIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="m6 9 6 6 6-6" />
  </svg>
);

/** A closed padlock: a limit set in the profile, fixed for every workout (#87). */
export const LockIcon = (p: Props) => (
  <svg {...base} {...p}>
    <rect x="4" y="11" width="16" height="10" rx="2" />
    <path d="M8 11V7a4 4 0 0 1 8 0v4" />
  </svg>
);

export const InfoIcon = (p: Props) => (
  <svg {...base} {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 8v4" />
    <path d="M12 16h.01" />
  </svg>
);

export const UserIcon = (p: Props) => (
  <svg {...base} {...p}>
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21a8 8 0 0 1 16 0" />
  </svg>
);

export const PencilIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M4 20h4l10.5-10.5a2.1 2.1 0 0 0-3-3L5 17v3Z" />
    <path d="m13.5 6.5 3 3" />
  </svg>
);

export const LogOutIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M10 4H5v16h5" />
    <path d="M14 8l4 4-4 4" />
    <path d="M18 12H9" />
  </svg>
);

export const CheckIcon = (p: Props) => (
  <svg {...base} {...p} strokeWidth={2.2}>
    <path d="m5 12 5 5L20 7" />
  </svg>
);

export const SparkIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1" />
  </svg>
);

export const ShuffleIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M3 7h3.5c1.4 0 2.7.7 3.5 1.8L14 15.2c.8 1.1 2.1 1.8 3.5 1.8H21" />
    <path d="M21 7h-3.5c-1.4 0-2.7.7-3.5 1.8L13 10M3 17h3.5c1.4 0 2.7-.7 3.5-1.8L11 14" />
    <path d="m18 4 3 3-3 3M18 14l3 3-3 3" />
  </svg>
);

export const PauseIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M8 5v14M16 5v14" />
  </svg>
);

export const SkipBackIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M7 5v14" />
    <path d="M18 6.5v11L9.5 12Z" />
  </svg>
);

export const SkipForwardIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M17 5v14" />
    <path d="M6 6.5v11l8.5-5.5Z" />
  </svg>
);

export const CloseIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M6 6l12 12M18 6 6 18" />
  </svg>
);
export const PlusIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);
export const MinusIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M5 12h14" />
  </svg>
);
export const SearchIcon = (p: Props) => (
  <svg {...base} {...p}>
    <circle cx="11" cy="11" r="7" />
    <path d="m20 20-3.5-3.5" />
  </svg>
);
export const CameraIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M4 8.5A1.5 1.5 0 0 1 5.5 7H8l1.4-2h5.2L16 7h2.5A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5z" />
    <circle cx="12" cy="13" r="3.5" />
  </svg>
);
export const StarIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M12 3.5l2.6 5.4 5.9.9-4.3 4.2 1 5.9L12 17.1l-5.2 2.8 1-5.9-4.3-4.2 5.9-.9z" />
  </svg>
);
export const TrashIcon = (p: Props) => (
  <svg {...base} {...p}>
    <path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l1 12.5h9l1-12.5" />
  </svg>
);
export const ImageIcon = (p: Props) => (
  <svg {...base} {...p}>
    <rect x="4" y="5" width="16" height="14" rx="2" />
    <path d="M4 15.5l5-4.5 4 3.5 3-2.5 4 3.5" />
    <circle cx="15.5" cy="9.5" r="1.5" />
  </svg>
);

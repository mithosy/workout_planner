"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChartIcon, HouseIcon, PinIcon } from "./icons";

/** Bottom navigation from the design handoff: Today (the workout flow), Progress, Locations. */
const LINKS = [
  {
    href: "/",
    label: "Today",
    Icon: HouseIcon,
    current: (p: string) => p === "/" || p.startsWith("/plan"),
  },
  {
    href: "/history",
    label: "Progress",
    Icon: ChartIcon,
    // a workout's page belongs to Progress whether it is being logged or reviewed
    current: (p: string) => p.startsWith("/history") || p.startsWith("/sessions"),
  },
  {
    href: "/locations",
    label: "Locations",
    Icon: PinIcon,
    current: (p: string) => p.startsWith("/locations"),
  },
] as const;

export function BottomNav() {
  const pathname = usePathname();
  return (
    <nav className="bottom-nav" aria-label="Main">
      <ul>
        {LINKS.map(({ href, label, Icon, current }) => (
          <li key={href}>
            <Link href={href} aria-current={current(pathname) ? "page" : undefined}>
              <Icon />
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

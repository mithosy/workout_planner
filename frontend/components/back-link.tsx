"use client";

import { useRouter } from "next/navigation";
import { ChevronLeftIcon } from "./icons";

/**
 * Goes back to the screen the user came from (Progress, Today, …); when the page was opened
 * directly and there is nothing to go back to, it goes to `fallback` instead.
 */
export function BackLink({ fallback, label = "Back" }: { fallback: string; label?: string }) {
  const router = useRouter();
  return (
    <button
      type="button"
      className="back-link"
      onClick={() => {
        if (window.history.length > 1) router.back();
        else router.push(fallback);
      }}
    >
      <ChevronLeftIcon />
      {label}
    </button>
  );
}

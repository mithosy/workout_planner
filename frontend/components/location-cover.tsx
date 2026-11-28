"use client";

import { useState } from "react";
import { locationPhotoUrl, type Location } from "@/lib/api";

type Props = {
  location: Pick<Location, "id" | "name" | "cover_photo_id">;
  /** Square side in px (72 on the Locations card, 48 on the plan form and Today). */
  size?: number;
  className?: string;
};

/**
 * The location's cover photo as a square (issue #62), or its initial on the soft tint when it has
 * none or the image cannot be loaded (signed out behind the gate, for instance). Purely
 * decorative next to the location's name, so the placeholder is hidden from assistive tech.
 */
export function LocationCover({ location, size = 72, className = "" }: Props) {
  const [failedId, setFailedId] = useState<number | null>(null);
  const cover = location.cover_photo_id;
  const showPhoto = cover !== null && failedId !== cover;
  const style = { width: size, height: size, fontSize: Math.round(size * 0.36) };
  return (
    <span className={`loc-cover ${showPhoto ? "has-photo" : ""} ${className}`} style={style}>
      {showPhoto ? (
        // eslint-disable-next-line @next/next/no-img-element -- served by the API with the cookie
        <img
          src={locationPhotoUrl(location.id, cover, "thumb")}
          alt={`Photo of ${location.name}`}
          width={size}
          height={size}
          onError={() => setFailedId(cover)}
        />
      ) : (
        <span aria-hidden="true">{(location.name.trim()[0] ?? "?").toUpperCase()}</span>
      )}
    </span>
  );
}

"use client";

import { useEffect, useRef } from "react";
import { MAX_LOCATION_PHOTOS, type Equipment, type PhotoSource, type SavedBox } from "@/lib/api";
import { EQUIPMENT_LABEL } from "@/lib/equipment";
import {
  CameraIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  CloseIcon,
  PlusIcon,
  StarIcon,
  TrashIcon,
} from "./icons";

/**
 * One photo in a location's gallery (issue #62): either stored on the server or staged in the
 * sheet until the location is saved. Both render the same way; `staged` tells the viewer that
 * "Set as cover" and "Delete" act on the sheet's list rather than the API.
 */
export type GalleryItem = {
  key: string;
  url: string;
  thumbUrl: string;
  source: PhotoSource;
  captionItems: Equipment[];
  detections: SavedBox[];
  width: number;
  height: number;
  /** ISO timestamp for stored photos; null while staged. */
  createdAt: string | null;
  isCover: boolean;
  staged: boolean;
};

export function captionOf(item: GalleryItem): string {
  if (item.captionItems.length) return item.captionItems.map((e) => EQUIPMENT_LABEL[e]).join(", ");
  return item.source === "recognition" ? "No machine recognised" : "Photo";
}

type StripProps = {
  items: GalleryItem[];
  canWrite: boolean;
  onAdd: (file: File) => void;
  onOpen: (index: number) => void;
};

/** The thumbnails row in the add/edit sheet: tap to view, an Add tile at the end. */
export function PhotoStrip({ items, canWrite, onAdd, onOpen }: StripProps) {
  const full = items.length >= MAX_LOCATION_PHOTOS;
  return (
    <div className="photo-strip-block">
      <div className="loc-sheet-row">
        <span className="label">Photos</span>
        <span className="muted small">
          {items.length === 0
            ? "None yet"
            : `${items.length} of ${MAX_LOCATION_PHOTOS}${items.length ? " · tap one to view" : ""}`}
        </span>
      </div>
      <div className="photo-strip" role="list">
        {items.map((item, i) => (
          <button
            key={item.key}
            type="button"
            role="listitem"
            className={`photo-thumb ${item.isCover ? "is-cover" : ""}`}
            aria-label={`Photo ${i + 1} of ${items.length}: ${captionOf(item)}${
              item.isCover ? ", cover" : ""
            }${item.staged ? ", not saved yet" : ""}`}
            onClick={() => onOpen(i)}
          >
            {/* eslint-disable-next-line @next/next/no-img-element -- user photo from the API or a local file */}
            <img src={item.thumbUrl} alt="" />
            {item.isCover && <span className="photo-tag">Cover</span>}
            {item.source === "recognition" && (
              <span className="photo-badge" aria-hidden="true">
                <CameraIcon />
              </span>
            )}
          </button>
        ))}
        {canWrite && !full && (
          <label className="photo-thumb photo-add">
            <PlusIcon />
            Add
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              aria-label="Add a photo"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) onAdd(file);
                e.target.value = "";
              }}
            />
          </label>
        )}
      </div>
      <p className="muted small photo-hint">
        The cover shows on the Locations card and when you pick where to train. Photos you identify
        equipment from are kept here too.
        {full ? ` ${MAX_LOCATION_PHOTOS} is the most a location holds.` : ""}
      </p>
    </div>
  );
}

type ViewerProps = {
  items: GalleryItem[];
  index: number;
  locationName: string;
  canWrite: boolean;
  onIndex: (i: number) => void;
  onClose: () => void;
  onSetCover: (item: GalleryItem) => void;
  onDelete: (item: GalleryItem) => void;
};

const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });

/**
 * Full-screen photo viewer: the stored boxes drawn over the photo, the caption (when it was
 * taken, what was recognised), Set as cover and Delete, arrows and swipe between photos.
 */
export function PhotoViewer(props: ViewerProps) {
  const { items, index, locationName, canWrite, onIndex, onClose, onSetCover, onDelete } = props;
  const item = items[index];
  const closeRef = useRef<HTMLButtonElement>(null);
  const touchX = useRef<number | null>(null);
  const count = items.length;

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight" && index < count - 1) onIndex(index + 1);
      if (e.key === "ArrowLeft" && index > 0) onIndex(index - 1);
      e.stopPropagation();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [index, count, onClose, onIndex]);

  if (!item) return null;
  const left = (b: SavedBox) => b.x - b.width / 2;
  const top = (b: SavedBox) => b.y - b.height / 2;

  return (
    <div
      className="photo-viewer"
      role="dialog"
      aria-modal="true"
      aria-label={`Photo ${index + 1} of ${count} at ${locationName}`}
      onTouchStart={(e) => {
        touchX.current = e.touches[0]?.clientX ?? null;
      }}
      onTouchEnd={(e) => {
        const start = touchX.current;
        touchX.current = null;
        const end = e.changedTouches[0]?.clientX;
        if (start === null || end === undefined) return;
        if (end - start < -48 && index < count - 1) onIndex(index + 1);
        if (end - start > 48 && index > 0) onIndex(index - 1);
      }}
    >
      <div className="viewer-head">
        <button
          ref={closeRef}
          type="button"
          className="icon-btn viewer-btn"
          aria-label="Close photo viewer"
          onClick={onClose}
        >
          <CloseIcon />
        </button>
        <div className="viewer-title">
          <strong>{locationName}</strong>
          <span>
            {index + 1} of {count}
          </span>
        </div>
        <span className="viewer-spacer" aria-hidden="true" />
      </div>

      <div className="viewer-stage">
        {index > 0 && (
          <button
            type="button"
            className="icon-btn viewer-btn viewer-prev"
            aria-label="Previous photo"
            onClick={() => onIndex(index - 1)}
          >
            <ChevronLeftIcon />
          </button>
        )}
        <div className="viewer-frame" style={{ aspectRatio: `${item.width} / ${item.height}` }}>
          {/* eslint-disable-next-line @next/next/no-img-element -- user photo from the API or a local file */}
          <img src={item.url} alt={`${captionOf(item)} at ${locationName}`} />
          {item.detections.length > 0 && (
            <svg
              className="photo-boxes"
              viewBox={`0 0 ${item.width} ${item.height}`}
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              {item.detections.map((d) => (
                <g key={d.id} className={`box box-${d.kind}`}>
                  <rect
                    x={left(d)}
                    y={top(d)}
                    width={d.width}
                    height={d.height}
                    vectorEffect="non-scaling-stroke"
                  />
                  <text x={left(d) + 6} y={top(d) + 22}>
                    {d.id}
                  </text>
                </g>
              ))}
            </svg>
          )}
        </div>
        {index < count - 1 && (
          <button
            type="button"
            className="icon-btn viewer-btn viewer-next"
            aria-label="Next photo"
            onClick={() => onIndex(index + 1)}
          >
            <ChevronRightIcon />
          </button>
        )}
      </div>

      <div className="viewer-foot">
        {count > 1 && (
          <div className="viewer-dots" aria-hidden="true">
            {items.map((it, i) => (
              <span key={it.key} className={i === index ? "on" : ""} />
            ))}
          </div>
        )}
        <p className="viewer-when">
          {item.createdAt
            ? `${item.source === "recognition" ? "Identified" : "Added"} ${when(item.createdAt)}`
            : "Not saved yet — saved with the location"}
        </p>
        <div className="viewer-caption">
          {item.captionItems.length > 0 ? (
            item.captionItems.map((e) => (
              <span key={e} className="viewer-chip">
                {EQUIPMENT_LABEL[e]}
              </span>
            ))
          ) : (
            <span className="viewer-chip is-quiet">
              {item.source === "recognition" ? "No machine recognised" : "No caption"}
            </span>
          )}
          {item.detections.length > 0 && (
            <span className="viewer-boxes">
              {item.detections.length} {item.detections.length === 1 ? "box" : "boxes"} saved
            </span>
          )}
        </div>
        {canWrite && (
          <div className="viewer-actions">
            <button
              type="button"
              className="btn viewer-act"
              disabled={item.isCover}
              onClick={() => onSetCover(item)}
            >
              <StarIcon />
              {item.isCover ? "This is the cover" : "Set as cover"}
            </button>
            <button
              type="button"
              className="btn viewer-act is-danger"
              onClick={() => {
                if (window.confirm("Delete this photo? The location's equipment stays as it is."))
                  onDelete(item);
              }}
            >
              <TrashIcon />
              Delete
            </button>
          </div>
        )}
        <p className="viewer-note">
          Deleting a photo never changes the location&rsquo;s equipment.
        </p>
      </div>
    </div>
  );
}

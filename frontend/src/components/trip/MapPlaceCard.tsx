"use client";

import { useEffect, useState, type ReactNode } from "react";

import PlaceImage from "@/components/PlaceImage";
import { formatUsd } from "@/components/itinerary/BudgetTracker";
import type { TripLocation } from "@/components/planning/types";
import SpentHere from "@/components/budget/SpentHere";
import type { AlbumPhoto, JournalEntry } from "@/lib/api";
import type { Expense } from "@/lib/budget";
import { albumImage } from "@/lib/albumPhoto";
import { getNormalizedCoords } from "@/lib/mapCache";

function PlaceCardThumb({ tripId, photo }: { tripId?: string; photo: AlbumPhoto }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!tripId) return;
    let live = true;
    albumImage(tripId, photo.id, "thumb")
      .then((url) => live && setSrc(url))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [tripId, photo.id]);

  if (!src) return <div className="w-full h-full wp-skeleton" />;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={photo.caption || photo.location?.name || "Trip photo"}
      className="w-full h-full object-cover"
    />
  );
}

function clock(time?: string | null): string {
  const [h, m] = (time ?? "").split(":").map(Number);
  if (!Number.isFinite(h)) return "";
  return `${((h + 11) % 12) + 1}:${String(m || 0).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`;
}

/**
 * A map pin's place, simply, over the map (the trip preview's full map and a finished trip's map): its photo, day and
 * time, name, what it is and what it costs, a line about it, its address, and anything the page adds (`actions`; and
 * `photoAction`, under the photo). If members uploaded photos at this location, displays a photo stack gallery.
 */
export default function MapPlaceCard({
  place,
  onClose,
  actions,
  photoAction,
  tripId,
  photos,
  journalEntries,
  onOpenPhoto,
  onOpenJournal,
  expenses,
  onOpenExpense,
}: {
  place: TripLocation;
  onClose: () => void;
  actions?: ReactNode;
  /** Under the place's photo (a finished trip: add a photo of it to the album). */
  photoAction?: ReactNode;
  tripId?: string;
  /** Photos uploaded by travelers at this specific location. */
  photos?: AlbumPhoto[];
  /** Journal entries written about this specific location. */
  journalEntries?: JournalEntry[];
  onOpenPhoto?: (photo: AlbumPhoto) => void;
  onOpenJournal?: (entry: JournalEntry) => void;
  /** What the group logged spending here (Story S3-6), like its journal notes; each opens in the expense form. */
  expenses?: Expense[];
  onOpenExpense?: (expense: Expense) => void;
}) {
  const photo = (
    <PlaceImage
      key={place.id}
      name={place.name}
      lat={getNormalizedCoords(place)?.lat}
      lng={getNormalizedCoords(place)?.lng}
      imageUrl={place.imageUrl}
      stored={place}
      priority
      className="tp-fullmap-photo"
    />
  );
  return (
    <div className="tp-fullmap-card" role="status">
      {photoAction ? <div className="tp-fullmap-photo-column">{photo}{photoAction}</div> : photo}
      <div className="min-w-0 flex-1">
        <p className="tp-fullmap-eyebrow">
          {place.dayNumber != null ? `Day ${place.dayNumber}` : ""}
          {place.startTime ? ` · ${clock(place.startTime)}` : ""}
          {place.endTime ? ` – ${clock(place.endTime)}` : ""}
        </p>
        <p className="tp-stop-name mt-1">{place.name}</p>
        <p className="tp-fullmap-facts">
          {place.category && <span className="capitalize">{place.category.replace(/_/g, " ")}</span>}
          {place.estimatedCostUsd != null && (
            <span className="tp-fullmap-price">
              {place.estimatedCostUsd > 0 ? `${formatUsd(place.estimatedCostUsd)} per person` : "Free"}
            </span>
          )}
        </p>
        {(place.summary || place.about || place.description) && (
          <p className="wp-body-sm tp-muted tp-clamp mt-1">{place.summary || place.about || place.description}</p>
        )}
        {place.address && <p className="tp-muted text-[11px] mt-1 truncate">{place.address}</p>}
        {((photos && photos.length > 0) || (journalEntries && journalEntries.length > 0)) && (
          <div className="tp-fullmap-album-section mt-2.5 pt-2 border-t border-(--color-border-subtle)">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-semibold flex items-center gap-1.5" style={{ color: "var(--color-text-primary)" }}>
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M4 8h3l2-3h6l2 3h3v11H4z" />
                  <circle cx="12" cy="13" r="3.5" />
                </svg>
                {photos && photos.length > 0 && journalEntries && journalEntries.length > 0
                  ? `Memories here (${photos.length + journalEntries.length})`
                  : photos && photos.length > 0
                  ? `Photos here (${photos.length})`
                  : `Journal notes (${journalEntries?.length})`}
              </span>
              <span className="text-[10px]" style={{ color: "var(--color-text-secondary)" }}>Click to view</span>
            </div>
            <div className="flex items-center gap-2 overflow-x-auto pb-1 pt-0.5">
              {journalEntries?.map((e) => (
                <button
                  key={e.id}
                  type="button"
                  onClick={() => onOpenJournal?.(e)}
                  className="wp-map-card-thumb shrink-0 relative w-12 h-14 rounded border-2 border-amber-400 shadow-sm overflow-hidden p-1 text-left flex flex-col justify-between"
                  style={{
                    backgroundColor: "var(--paper, #fdfbf7)",
                    backgroundImage: "repeating-linear-gradient(to bottom, transparent 0, transparent 4px, rgba(44, 42, 37, 0.15) 4px, rgba(44, 42, 37, 0.15) 5px)",
                  }}
                  aria-label={`Open ${e.isShared === false ? "personal " : ""}journal note by @${e.createdByUsername || "member"}`}
                  title={`${e.isShared === false ? "Personal note" : "Journal note"}: ${e.text}`}
                >
                  <span className="text-[7px] font-bold text-amber-700 uppercase tracking-tight">
                    {e.isShared === false ? "PERSONAL" : "NOTE"}
                  </span>
                  <span className="text-[7.5px] italic line-clamp-2 text-slate-800 font-serif leading-tight">{e.text}</span>
                  {e.createdByUsername && (
                    <span className="text-[6.5px] font-semibold text-slate-500 truncate">@{e.createdByUsername}</span>
                  )}
                </button>
              ))}
              {photos?.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => onOpenPhoto?.(p)}
                  className="wp-map-card-thumb shrink-0 relative w-12 h-14 rounded border-2 border-white shadow-sm overflow-hidden bg-(--color-surface-muted)"
                  aria-label={`Open photo${p.caption ? `: ${p.caption}` : ""}`}
                >
                  <PlaceCardThumb tripId={tripId} photo={p} />
                  {p.uploadedByUsername && (
                    <span className="absolute bottom-0 inset-x-0 bg-black/60 text-white text-[8px] font-medium px-0.5 truncate text-center">
                      @{p.uploadedByUsername}
                    </span>
                  )}
                </button>
              ))}
            </div>
          </div>
        )}
        {expenses && expenses.length > 0 && (
          <SpentHere expenses={expenses} estimatedCostUsd={place.estimatedCostUsd} onOpen={onOpenExpense} />
        )}
        {actions && <div className="mt-2 grid gap-2 justify-items-start">{actions}</div>}
      </div>
      <button type="button" className="tp-fullmap-close" onClick={onClose} aria-label="Close">
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M4 4l8 8M12 4l-8 8" />
        </svg>
      </button>
    </div>
  );
}

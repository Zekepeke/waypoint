"use client";

/* eslint-disable @next/next/no-img-element */

import React, { useState } from "react";
import type { HotelOption } from "@/lib/api";
import { hiddenDayLabel } from "@/lib/hiddenDates";

/*
 * A stay's hotel, drawn like the flight card (components/planning/PlanningMapArea.tsx): a header with an icon badge, the
 * name and its tier as a chip; check-in, the nights and check-out laid out as the flight's airports and duration; and a
 * bottom row with the price in big monospaced figures beside Swap and Book. Swapping turns the card into the list of
 * the other stays, as the flight card's "Select Flight" does, with a way back.
 */

const FALLBACK_PHOTO =
  "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=600&q=80";
const TIERS = ["all", "budget", "recommended", "luxury"] as const;

export const HOTEL_ICON = (
  <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
  </svg>
);

const SWAP_ICON = (
  <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M8 7h12m0 0l-4-4m4 4l-4 4m0 6H4m0 0l4 4m-4-4l4-4" />
  </svg>
);

/** The flight card's buttons: Swap (light teal, black text) and Book (solid teal). */
export const SWAP_BUTTON =
  "px-2.5 py-1.5 rounded-lg text-xs font-semibold text-black bg-teal-500/10 hover:bg-teal-500/20 border border-teal-500/30 dark:bg-teal-900/30 dark:border-teal-700 transition-all cursor-pointer inline-flex items-center gap-1 shadow-xs";
const BOOK_BUTTON =
  "inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold bg-teal-600 hover:bg-teal-700 text-white shadow-xs transition-colors cursor-pointer no-underline";

function usd(n: number): string {
  return `$${Math.round(n).toLocaleString("en-US")}`;
}

function shortDate(iso?: string | null): string | null {
  if (!iso) return null;
  const hidden = hiddenDayLabel(iso);
  if (hidden) return hidden;
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  const date = new Date(y, (m || 1) - 1, d || 1);
  return Number.isNaN(date.getTime()) ? null : date.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function reviewWord(score: number): string {
  return score >= 9 ? "Exceptional" : score >= 8.5 ? "Fabulous" : score >= 8 ? "Very good" : "Good";
}

function bookLabel(hotel: HotelOption): string {
  return hotel.provider === "booking.com" ? "Book" : "Rates";
}

/** The compact row a hotel shows as until opened: like the flight's trigger button. The name has a line of its own (it
 * wraps rather than being cut off), with the night, the price and what kind of stay it is on the line under it. */
export function HotelTrigger({
  hotel,
  open,
  onToggle,
  caption,
}: {
  hotel: HotelOption;
  open: boolean;
  onToggle: () => void;
  /** A few words before the price ("Night 2", "Check-out"). */
  caption?: string | null;
}) {
  const quiet = open ? "text-white/80" : "text-muted";
  const details = [
    caption,
    hotel.tier ? hotel.tier.charAt(0).toUpperCase() + hotel.tier.slice(1) : null,
    hotel.starRating ? `★ ${hotel.starRating}` : null,
    hotel.reviewScore != null ? `${hotel.reviewScore.toFixed(1)} rating` : null,
  ].filter(Boolean);
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onToggle();
      }}
      aria-expanded={open}
      title={open ? "Hide hotel details" : "Show hotel details and swap"}
      className={`w-full flex items-start gap-2 rounded-xl border px-3 py-2 text-xs transition-all cursor-pointer text-left ${
        open
          ? "border-teal-500 bg-teal-600 text-white shadow-md shadow-teal-600/25 ring-2 ring-teal-500/20"
          : "border-border/80 bg-panel/95 text-ink hover:border-teal-500/70 hover:bg-panel"
      }`}
    >
      <span className="shrink-0 mt-0.5">{HOTEL_ICON}</span>
      <span className="min-w-0 flex-1">
        <span className="block font-semibold leading-snug line-clamp-2 break-words">{hotel.name}</span>
        <span className="mt-0.5 flex items-baseline gap-1.5 flex-wrap text-[11px]">
          <span className="font-bold font-mono">{usd(hotel.pricePerNightUsd)}/nt</span>
          {details.map((d) => (
            <span key={d as string} className={`font-medium ${quiet}`}>
              · {d}
            </span>
          ))}
        </span>
      </span>
      <svg
        className={`w-3.5 h-3.5 shrink-0 mt-0.5 transform transition-transform ${open ? "rotate-180" : ""}`}
        fill="none"
        viewBox="0 0 24 24"
        stroke="currentColor"
      >
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
      </svg>
    </button>
  );
}

export interface HotelCardProps {
  hotel: HotelOption;
  /** Every stay offered for these nights (the chosen one among them), to swap to. */
  options?: readonly HotelOption[];
  nights?: number;
  checkInDate?: string | null;
  checkOutDate?: string | null;
  /** Where (the city), shown while swapping. */
  place?: string | null;
  /** Picking another stay; without it the card shows no Swap. */
  onSelect?: (hotel: HotelOption) => void;
  onClose?: () => void;
}

export default function HotelCard({
  hotel,
  options = [],
  nights = 1,
  checkInDate,
  checkOutDate,
  place,
  onSelect,
  onClose,
}: HotelCardProps) {
  const [swapping, setSwapping] = useState(false);
  const [tier, setTier] = useState<(typeof TIERS)[number]>("all");
  const [broken, setBroken] = useState<ReadonlySet<string>>(() => new Set());
  const photo = (h: HotelOption) => (h.photoUrl && !broken.has(h.photoUrl) ? h.photoUrl : FALLBACK_PHOTO);
  const onPhotoError = (h: HotelOption) => () => {
    if (h.photoUrl) setBroken((prev) => new Set(prev).add(h.photoUrl!));
  };
  const others = options.length > 1 ? options : [];
  const shown = tier === "all" ? others : others.filter((o) => o.tier === tier);
  const checkIn = shortDate(checkInDate);
  const checkOut = shortDate(checkOutDate);

  return (
    <div
      onClick={(e) => e.stopPropagation()}
      className="bg-panel/95 border border-teal-500/30 rounded-2xl shadow-sm overflow-hidden text-xs"
    >
      {/* Header, as the flight card's */}
      <div className="p-3 border-b border-border/60 bg-surface/50 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          {swapping ? (
            <button
              type="button"
              onClick={() => setSwapping(false)}
              className="inline-flex items-center gap-1 px-2 py-1 -ml-1 rounded-md text-xs font-semibold text-black hover:bg-teal-500/10 transition-colors cursor-pointer"
              title="Back to the chosen stay"
            >
              <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
              </svg>
              <span>Back</span>
            </button>
          ) : (
            <div className="w-6 h-6 rounded-md bg-teal-500/10 text-black flex items-center justify-center shrink-0 border border-teal-500/20">
              {HOTEL_ICON}
            </div>
          )}
          <span className="font-bold text-xs text-black truncate">
            {swapping ? `Select Hotel${place ? ` · ${place.split(",")[0]}` : ""}` : hotel.name}
          </span>
          {!swapping && (
            <span className="shrink-0 px-1.5 py-0.5 rounded bg-teal-500/10 text-black border border-teal-500/20 text-[10px] font-bold font-mono uppercase">
              {hotel.tier}
            </span>
          )}
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-muted hover:text-black hover:bg-surface border border-border/60 transition-colors cursor-pointer shrink-0"
            aria-label="Close hotel details"
          >
            <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M4 4l8 8M12 4l-8 8" />
            </svg>
          </button>
        )}
      </div>

      {swapping ? (
        <div className="p-3 space-y-2.5">
          <div className="flex items-center gap-1.5 flex-wrap">
            {TIERS.map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTier(t)}
                aria-pressed={tier === t}
                className={`px-2 py-0.5 rounded-lg text-[10px] capitalize border cursor-pointer transition-colors ${
                  tier === t
                    ? "bg-teal-600 text-white border-teal-600 font-semibold"
                    : "bg-surface border-border text-muted hover:text-ink"
                }`}
              >
                {t}
              </button>
            ))}
          </div>
          <ul className="space-y-1.5 max-h-72 overflow-y-auto pr-1">
            {shown.map((opt) => {
              const chosen = opt.id === hotel.id;
              return (
                <li
                  key={opt.id}
                  className={`rounded-xl border p-2 flex items-center gap-2.5 ${
                    chosen ? "border-teal-500/50 bg-teal-500/5" : "border-border bg-panel hover:border-teal-500/40"
                  }`}
                >
                  <img
                    src={photo(opt)}
                    alt=""
                    onError={onPhotoError(opt)}
                    className="w-11 h-11 rounded-lg object-cover shrink-0 bg-surface"
                  />
                  <div className="min-w-0 flex-1">
                    <span className="block font-semibold text-ink truncate">{opt.name}</span>
                    <span className="block text-[10px] text-muted truncate">
                      <span className="uppercase font-bold font-mono text-ink">{opt.tier}</span>
                      {opt.reviewScore != null ? ` · ★ ${opt.reviewScore.toFixed(1)}` : ""}
                      {opt.location?.address ? ` · ${opt.location.address}` : ""}
                    </span>
                  </div>
                  <span className="shrink-0 text-xs font-extrabold text-ink font-mono">{usd(opt.pricePerNightUsd)}</span>
                  {chosen ? (
                    <span className="shrink-0 text-[9px] font-semibold text-emerald-700 bg-emerald-500/10 px-1.5 py-0.5 rounded border border-emerald-500/20">
                      Chosen
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => {
                        onSelect?.(opt);
                        setSwapping(false);
                      }}
                      className={SWAP_BUTTON.replace("px-2.5 py-1.5", "px-2 py-1")}
                      aria-label={`Choose ${opt.name}`}
                    >
                      Select
                    </button>
                  )}
                </li>
              );
            })}
            {shown.length === 0 && <li className="text-[11px] text-muted">No {tier} stays for these nights.</li>}
          </ul>
        </div>
      ) : (
        <div className="p-3 space-y-3">
          <div className="flex gap-2.5">
            <img
              src={photo(hotel)}
              alt={hotel.name}
              onError={onPhotoError(hotel)}
              className="w-16 h-16 rounded-lg object-cover shrink-0 bg-surface border border-border/60"
            />
            <div className="min-w-0 flex-1 space-y-1">
              {hotel.location?.address && (
                <p className="text-[11px] font-medium text-muted leading-snug line-clamp-2">{hotel.location.address}</p>
              )}
              <div className="flex items-center gap-1.5 flex-wrap">
                {hotel.reviewScore != null && (
                  <span className="text-[9px] font-semibold text-emerald-700 bg-emerald-500/10 px-1.5 py-0.5 rounded border border-emerald-500/20">
                    {hotel.reviewScore.toFixed(1)} {reviewWord(hotel.reviewScore)}
                    {hotel.reviewCount ? ` (${hotel.reviewCount})` : ""}
                  </span>
                )}
                {hotel.starRating && <span className="text-[10px] font-semibold text-ink">★ {hotel.starRating}</span>}
                {hotel.isBenchmarkPrice && (
                  <span
                    title="Regional market estimate"
                    className="text-[9px] font-semibold text-muted bg-surface px-1.5 py-0.5 rounded border border-border"
                  >
                    Estimate
                  </span>
                )}
              </div>
              {hotel.amenities && hotel.amenities.length > 0 && (
                <p className="text-[10px] text-muted truncate">{hotel.amenities.slice(0, 4).join(" · ")}</p>
              )}
            </div>
          </div>

          {/* Check-in, the nights and check-out, as the flight's airports and duration */}
          {(checkIn || checkOut) && (
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <span className="block text-[10px] font-semibold text-muted uppercase tracking-wide">Check-in</span>
                <span className="block text-sm font-extrabold text-ink font-mono tracking-tight">{checkIn ?? "—"}</span>
              </div>
              <div className="flex-1 flex flex-col items-center px-1">
                <span className="text-[10px] font-semibold text-muted mb-1">
                  {nights} night{nights === 1 ? "" : "s"}
                </span>
                <div className="h-0.5 w-full bg-border relative">
                  <div className="w-1.5 h-1.5 rounded-full bg-teal-500 absolute -left-0.5 -top-0.5" />
                  <div className="w-1.5 h-1.5 rounded-full bg-teal-500 absolute -right-0.5 -top-0.5" />
                </div>
              </div>
              <div className="min-w-0 text-right">
                <span className="block text-[10px] font-semibold text-muted uppercase tracking-wide">Check-out</span>
                <span className="block text-sm font-extrabold text-ink font-mono tracking-tight">{checkOut ?? "—"}</span>
              </div>
            </div>
          )}

          {/* Bottom row, as the flight card's: the price, Swap and Book */}
          <div className="pt-2.5 border-t border-border/50 flex items-center justify-between gap-2">
            <div>
              <span className="text-sm font-extrabold text-ink font-mono">{usd(hotel.pricePerNightUsd)}</span>
              <span className="text-[10px] text-muted"> / night</span>
              {nights > 1 && hotel.totalPriceUsd > 0 && (
                <span className="block text-[9px] text-muted">
                  {usd(hotel.totalPriceUsd)} for {nights} nights
                </span>
              )}
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {onSelect && others.length > 0 && (
                <button type="button" onClick={() => setSwapping(true)} className={SWAP_BUTTON} title="Show other stays to swap">
                  {SWAP_ICON}
                  <span>Swap Hotel</span>
                </button>
              )}
              {hotel.bookingUrl && (
                <a href={hotel.bookingUrl} target="_blank" rel="noopener noreferrer" className={BOOK_BUTTON}>
                  <span>{bookLabel(hotel)}</span>
                  <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6M15 3h6v6M10 14L21 3" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </a>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

"use client";

import React, { useState } from "react";
import type { HotelOption, HotelSearchResponse } from "@/lib/api";

export interface DayAccommodationBarProps {
  dayNumber: number;
  totalDays: number;
  dayTitle?: string | null;
  dayDate?: string | null;
  hotel?: HotelOption | null;
  hotelResponse?: HotelSearchResponse | null;
  /** The hotel lookup finished and found no lodging for this night. */
  unavailable?: boolean;
  destinationCity?: string | null;
  onHotelSelect?: (selected: HotelOption) => void;
  onOpenCompare?: () => void;
}

export default function DayAccommodationBar({
  dayNumber,
  totalDays,
  dayTitle,
  dayDate,
  hotel,
  hotelResponse,
  unavailable = false,
  destinationCity,
  onHotelSelect,
  onOpenCompare,
}: DayAccommodationBarProps) {
  const [showModal, setShowModal] = useState(false);
  const [imgError, setImgError] = useState(false);

  const isLastDay = dayNumber === totalDays && totalDays > 1;
  const currentHotel = hotel ?? hotelResponse?.hotel;

  const fallbackPhoto =
    "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=600&q=80";

  if (!currentHotel && (!hotelResponse || !hotelResponse.hasHotels)) {
    // No lodging could be found for this night: nothing to pick, and no prompt to go looking.
    if (unavailable && !isLastDay) {
      return (
        <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-surface/50 border border-dashed border-border text-xs text-muted">
          <svg className="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v2m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z" />
          </svg>
          <span className="text-[11px] font-medium">Hotels cannot be located currently</span>
        </div>
      );
    }
    return (
      <div
        onClick={(e) => {
          e.stopPropagation();
          onOpenCompare?.();
        }}
        className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-surface/50 border border-dashed border-border hover:border-amber/50 hover:bg-surface transition-colors cursor-pointer text-xs"
      >
        <div className="flex items-center gap-1.5 text-muted">
          <svg className="w-3.5 h-3.5 text-amber shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 21V5a2 2 0 00-2-2H7a2 2 0 00-2 2v16m14 0h2m-2 0h-5m-9 0H3m2 0h5M9 7h1m-1 4h1m4-4h1m-1 4h1m-5 10v-5a1 1 0 011-1h2a1 1 0 011 1v5m-4 0h4" />
          </svg>
          <span className="text-[11px] font-medium text-ink">
            {isLastDay ? "Check-out / Departure Day" : `Add hotel for Night ${dayNumber}`}
          </span>
        </div>
        <span className="text-[10px] font-semibold text-amber">Find hotels →</span>
      </div>
    );
  }

  if (!currentHotel) return null;

  return (
    <>
      <div
        onClick={(e) => {
          e.stopPropagation();
          setShowModal(true);
        }}
        className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-surface/80 border border-border hover:border-amber/50 hover:bg-surface transition-all cursor-pointer text-xs"
        title="Click to view hotel options & swap"
      >
        {/* Left: Icon & Hotel Name & Meta */}
        <div className="flex items-center gap-2 min-w-0">
          <div className="w-5 h-5 rounded-md bg-amber/10 text-amber flex items-center justify-center shrink-0">
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
            </svg>
          </div>

          <div className="min-w-0 flex items-center gap-1.5 flex-wrap">
            <span className="font-semibold text-ink text-[11px] truncate max-w-[200px] sm:max-w-xs">
              {currentHotel.name}
            </span>

            {currentHotel.starRating && (
              <span className="text-[10px] text-amber font-semibold shrink-0">
                ★ {currentHotel.starRating}
              </span>
            )}

            <span className="px-1 py-0.2 rounded text-[9px] uppercase font-bold bg-panel border border-border text-muted shrink-0">
              {currentHotel.tier}
            </span>

            <span className="text-[10px] text-muted shrink-0 font-medium hidden sm:inline">
              · {isLastDay ? "Check-out" : `Night ${dayNumber}`} · ${Math.round(currentHotel.pricePerNightUsd)}/nt
            </span>
          </div>
        </div>

        {/* Right: Booking Link & Swap Button */}
        <div className="flex items-center gap-1.5 shrink-0">
          <span className="text-[11px] font-bold text-ink sm:hidden">
            ${Math.round(currentHotel.pricePerNightUsd)}/nt
          </span>

          {currentHotel.bookingUrl && (
            <a
              href={currentHotel.bookingUrl}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(e) => e.stopPropagation()}
              className="px-2 py-0.5 rounded text-[10px] font-semibold text-amber hover:bg-amber/10 border border-amber/30 transition-colors inline-flex items-center gap-0.5 no-underline"
            >
              <span>{currentHotel.provider === "booking.com" ? "Book" : "Rates"}</span>
              <span>↗</span>
            </a>
          )}

          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              setShowModal(true);
            }}
            className="px-2 py-0.5 rounded text-[10px] font-semibold text-amber bg-amber/10 hover:bg-amber/20 border border-amber/30 transition-all cursor-pointer inline-flex items-center gap-1 shadow-xs"
            title="View options and swap hotel"
          >
            <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M8 7h12m0 0l-4-4m4 4l-4 4m0 6H4m0 0l4 4m-4-4l4-4" />
            </svg>
            <span>Swap Hotel</span>
          </button>
        </div>
      </div>

      {/* Inline Details & Swap Panel built into Sidebar */}
      {showModal && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="mt-2.5 p-3 rounded-xl border border-border/80 bg-surface/80 space-y-3 animate-in fade-in duration-150 text-xs"
        >
          {/* Panel Header */}
          <div className="flex items-center justify-between pb-2 border-b border-border/50">
            <div>
              <span className="text-[10px] font-bold uppercase tracking-wider text-amber">
                Day {dayNumber} Accommodation
              </span>
              <h4 className="font-semibold text-ink text-xs mt-0.5 truncate max-w-[220px]">
                {currentHotel.name}
              </h4>
            </div>
            <button
              type="button"
              onClick={() => setShowModal(false)}
              className="text-muted hover:text-ink text-xs font-semibold px-2 py-0.5 rounded border border-border bg-panel hover:bg-surface transition-colors cursor-pointer"
              aria-label="Close"
            >
              Close ✕
            </button>
          </div>

          {/* Current Stay Card */}
          <div className="p-2.5 rounded-xl border border-border/70 bg-panel/70 flex gap-2.5">
            <div className="relative w-20 h-20 rounded-lg overflow-hidden bg-surface shrink-0">
              <img
                src={imgError || !currentHotel.photoUrl ? fallbackPhoto : currentHotel.photoUrl}
                alt={currentHotel.name}
                onError={() => setImgError(true)}
                className="w-full h-full object-cover"
              />
              {currentHotel.starRating && (
                <div className="absolute bottom-1 left-1 bg-black/70 text-white text-[9px] font-semibold px-1 rounded">
                  ★ {currentHotel.starRating}
                </div>
              )}
            </div>

            <div className="flex-1 min-w-0 flex flex-col justify-between">
              <div>
                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className="px-1.5 py-0.2 rounded text-[9px] font-bold bg-surface border border-border uppercase text-muted">
                    {currentHotel.tier}
                  </span>
                  {currentHotel.isBenchmarkPrice && (
                    <span className="px-1.5 py-0.2 rounded text-[9px] bg-amber/10 text-amber font-medium">
                      Estimate
                    </span>
                  )}
                </div>
                {currentHotel.location?.address && (
                  <p className="text-[10px] text-muted mt-1 leading-snug line-clamp-2">
                    {currentHotel.location.address}
                  </p>
                )}
                {currentHotel.reviewScore != null && (
                  <div className="flex items-center gap-1 mt-1">
                    <span className="px-1 py-0.2 rounded bg-green-600/10 text-green-700 font-bold text-[9px]">
                      {currentHotel.reviewScore.toFixed(1)}
                    </span>
                    <span className="text-[9px] text-muted truncate">
                      {currentHotel.reviewScore >= 8.5 ? "Fabulous" : "Good"}
                      {currentHotel.reviewCount ? ` (${currentHotel.reviewCount})` : ""}
                    </span>
                  </div>
                )}
              </div>

              <div className="mt-1 pt-1 border-t border-border/40 flex items-baseline justify-between">
                <div>
                  <span className="text-xs font-bold text-ink">
                    ${Math.round(currentHotel.pricePerNightUsd)}
                  </span>
                  <span className="text-muted text-[9px]"> / nt</span>
                </div>
                {currentHotel.bookingUrl && (
                  <a
                    href={currentHotel.bookingUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-[10px] font-semibold text-amber hover:underline inline-flex items-center gap-0.5 no-underline"
                  >
                    <span>{currentHotel.provider === "booking.com" ? "Book" : "Link"}</span>
                    <span>↗</span>
                  </a>
                )}
              </div>
            </div>
          </div>

          {/* Quick Tier Selection */}
          {hotelResponse && (
            <div className="space-y-1.5">
              <span className="text-[10px] font-bold text-muted uppercase tracking-wider block">
                Quick Tier Selection
              </span>
              <div className="grid grid-cols-3 gap-1.5">
                {(["budget", "recommended", "luxury"] as const).map((tier) => {
                  const tierOptions =
                    tier === "budget"
                      ? hotelResponse.budgetOptions
                      : tier === "luxury"
                      ? hotelResponse.luxuryOptions
                      : hotelResponse.recommendedOptions;
                  const opt = tierOptions && tierOptions.length > 0 ? tierOptions[0] : null;
                  const isCurrentTier = currentHotel.tier === tier;

                  return (
                    <button
                      key={tier}
                      type="button"
                      disabled={!opt || isCurrentTier}
                      onClick={() => {
                        if (opt) {
                          onHotelSelect?.(opt);
                        }
                      }}
                      className={`p-1.5 rounded-lg border text-left transition-all ${
                        isCurrentTier
                          ? "border-amber bg-amber/10 ring-1 ring-amber/20 cursor-default"
                          : opt
                          ? "border-border bg-panel hover:border-amber/40 cursor-pointer shadow-2xs"
                          : "border-border/30 bg-surface/20 opacity-40 cursor-not-allowed"
                      }`}
                    >
                      <span className="block text-[10px] font-bold capitalize text-ink">
                        {tier}
                      </span>
                      <span className="block text-[11px] font-semibold text-amber mt-0.5">
                        {opt ? `$${Math.round(opt.pricePerNightUsd)}` : "—"}
                      </span>
                      {isCurrentTier && (
                        <span className="block text-[8px] font-bold text-green-700">
                          ✓ Active
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* All Available Hotel Options */}
          {hotelResponse && hotelResponse.options.length > 1 && (
            <div className="space-y-1.5 pt-1.5 border-t border-border/50">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-bold text-muted uppercase tracking-wider">
                  All Stays ({hotelResponse.options.length})
                </span>
                <span className="text-[9px] text-muted">Tap to swap</span>
              </div>
              <div className="space-y-1.5 max-h-60 overflow-y-auto pr-1">
                {hotelResponse.options.map((opt) => {
                  const isSelected = opt.id === currentHotel.id;
                  return (
                    <div
                      key={opt.id}
                      className={`p-2 rounded-xl border flex items-center justify-between gap-2 transition-all ${
                        isSelected
                          ? "border-green-600/40 bg-green-500/5 ring-1 ring-green-600/20"
                          : "border-border bg-panel hover:border-amber/40 hover:bg-surface/60"
                      }`}
                    >
                      <div className="min-w-0 flex items-center gap-2">
                        {opt.photoUrl && (
                          <img
                            src={opt.photoUrl}
                            alt={opt.name}
                            className="w-10 h-10 rounded-lg object-cover shrink-0 bg-surface"
                          />
                        )}
                        <div className="min-w-0">
                          <span className="block font-semibold text-ink text-xs truncate max-w-[140px] sm:max-w-[170px]">
                            {opt.name}
                          </span>
                          <span className="text-[9px] text-muted block">
                            <strong className="text-ink font-semibold">{opt.tier.toUpperCase()}</strong> · ${Math.round(opt.pricePerNightUsd)}/nt
                            {opt.reviewScore ? ` · ★ ${opt.reviewScore.toFixed(1)}` : ""}
                          </span>
                        </div>
                      </div>

                      <div className="shrink-0 flex items-center gap-1">
                        {isSelected ? (
                          <span className="px-2 py-0.5 rounded text-[9px] font-bold bg-green-600 text-white inline-flex items-center gap-0.5">
                            ✓ Active
                          </span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => {
                              onHotelSelect?.(opt);
                              setShowModal(false);
                            }}
                            className="px-2 py-1 rounded-lg text-[10px] font-semibold bg-amber hover:opacity-90 text-white border-0 cursor-pointer inline-flex items-center gap-1 shadow-xs"
                          >
                            <span>⇄</span>
                            <span>Swap</span>
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}

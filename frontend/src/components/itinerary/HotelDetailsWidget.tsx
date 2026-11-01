"use client";

import { useEffect, useState } from "react";
import type { HotelOption, HotelSearchResponse } from "@/lib/api";
import { getTripHotels, selectTripHotel } from "@/lib/api";

export interface HotelDetailsWidgetProps {
  tripId?: string | null;
  hotel?: HotelOption | null;
  hotelResponse?: HotelSearchResponse | null;
  destinationCity?: string | null;
  checkInDate?: string | null;
  checkOutDate?: string | null;
  defaultExpanded?: boolean;
  onHotelSelect?: (selected: HotelOption) => void;
  /** Whether the viewer may change the trip (owners and editors). Viewers' choices are not saved. Default true. */
  canEdit?: boolean;
}

export default function HotelDetailsWidget({
  tripId,
  hotel: propHotel,
  hotelResponse: propHotelResponse,
  destinationCity,
  checkInDate,
  checkOutDate,
  defaultExpanded = true,
  onHotelSelect,
  canEdit = true,
}: HotelDetailsWidgetProps) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [data, setData] = useState<HotelSearchResponse | null>(propHotelResponse ?? null);
  const [activeHotel, setActiveHotel] = useState<HotelOption | null>(
    propHotel ?? propHotelResponse?.hotel ?? null
  );
  const [loading, setLoading] = useState(false);
  const [activeTier, setActiveTier] = useState<"budget" | "recommended" | "luxury">("recommended");
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [filterTier, setFilterTier] = useState<string>("all");
  const [imgError, setImgError] = useState(false);

  useEffect(() => {
    if (propHotel) {
      setActiveHotel(propHotel);
      if (propHotel.tier === "budget" || propHotel.tier === "luxury" || propHotel.tier === "recommended") {
        setActiveTier(propHotel.tier);
      }
    } else if (propHotelResponse?.hotel) {
      setActiveHotel(propHotelResponse.hotel);
      if (
        propHotelResponse.hotel.tier === "budget" ||
        propHotelResponse.hotel.tier === "luxury" ||
        propHotelResponse.hotel.tier === "recommended"
      ) {
        setActiveTier(propHotelResponse.hotel.tier);
      }
    }
    if (propHotelResponse) {
      setData(propHotelResponse);
    }
  }, [propHotel, propHotelResponse]);

  useEffect(() => {
    if (propHotelResponse || !tripId) return;
    let cancelled = false;

    // Safety timeout: never let loading spinner run longer than 3.5s
    const timeout = setTimeout(() => {
      if (!cancelled) setLoading(false);
    }, 3500);

    async function fetchHotels() {
      setLoading(true);
      try {
        const resp = await getTripHotels(tripId!);
        if (!cancelled && resp && resp.hasHotels) {
          setData(resp);
          if (resp.hotel) {
            setActiveHotel(resp.hotel);
            if (
              resp.hotel.tier === "budget" ||
              resp.hotel.tier === "luxury" ||
              resp.hotel.tier === "recommended"
            ) {
              setActiveTier(resp.hotel.tier);
            }
            onHotelSelect?.(resp.hotel);
          }
        }
      } catch (err) {
        console.warn("Could not load hotel options:", err);
      } finally {
        clearTimeout(timeout);
        if (!cancelled) setLoading(false);
      }
    }

    void fetchHotels();
    return () => {
      cancelled = true;
      clearTimeout(timeout);
    };
  }, [tripId, propHotelResponse]);

  function handleSelectHotel(selected: HotelOption) {
    setActiveHotel(selected);
    if (selected.tier === "budget" || selected.tier === "luxury" || selected.tier === "recommended") {
      setActiveTier(selected.tier);
    }
    onHotelSelect?.(selected);
    setIsModalOpen(false);

    if (tripId && canEdit && data?.options) {
      const idx = data.options.findIndex((o) => o.id === selected.id);
      void selectTripHotel(tripId, { optionIndex: idx >= 0 ? idx : undefined, hotelId: selected.id }).catch(
        (err) => console.warn("Failed persisting hotel selection:", err)
      );
    }
  }

  function handleTierTab(tier: "budget" | "recommended" | "luxury") {
    setActiveTier(tier);
    if (!data) return;
    const tierList =
      tier === "budget"
        ? data.budgetOptions
        : tier === "luxury"
        ? data.luxuryOptions
        : data.recommendedOptions;
    if (tierList && tierList.length > 0) {
      handleSelectHotel(tierList[0]);
    }
  }

  if (loading) {
    return (
      <div className="rounded-lg border border-border bg-panel p-2.5 text-xs text-muted flex items-center gap-2">
        <svg className="animate-spin h-3.5 w-3.5 text-amber" viewBox="0 0 24 24" fill="none">
          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
        </svg>
        <span>Finding hotel accommodations for {destinationCity ?? "trip"}…</span>
      </div>
    );
  }

  if (!activeHotel && (!data || !data.hasHotels)) {
    return null;
  }

  const hotel = activeHotel ?? data?.hotel;
  if (!hotel) return null;

  const nights = data?.nights ?? 1;
  const allOptions = data?.options ?? [hotel];
  const displayedModalOptions =
    filterTier === "all"
      ? allOptions
      : allOptions.filter((o) => o.tier === filterTier);

  const fallbackPhoto =
    "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=600&q=80";

  return (
    <div className="rounded-lg border border-border bg-panel overflow-hidden text-xs">
      {/* Header bar */}
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="w-full flex items-center justify-between p-2.5 text-left bg-transparent border-0 cursor-pointer hover:bg-surface/50 transition-colors"
      >
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-semibold text-ink truncate">{hotel.name}</span>
          <span className="shrink-0 px-1.5 py-0.2 rounded text-[10px] font-semibold bg-surface border border-border text-muted">
            {hotel.tier.toUpperCase()}
          </span>
          {hotel.isBenchmarkPrice && (
            <span
              title="Regional market benchmark estimate"
              className="shrink-0 px-1 py-0.2 rounded text-[9px] bg-amber/10 text-amber font-medium"
            >
              ESTIMATE
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              setIsModalOpen(true);
            }}
            className="px-2.5 py-1 rounded-md text-xs font-semibold text-amber bg-amber/10 hover:bg-amber/20 border border-amber/30 transition-all cursor-pointer inline-flex items-center gap-1.5 shadow-xs"
            title="View hotel options and swap"
          >
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M8 7h12m0 0l-4-4m4 4l-4 4m0 6H4m0 0l4 4m-4-4l4-4" />
            </svg>
            <span>Swap Hotel</span>
          </button>
          <span className="font-bold text-ink">${Math.round(hotel.pricePerNightUsd)}/nt</span>
          <span className="text-[10px] text-muted">{expanded ? "▲" : "▼"}</span>
        </div>
      </button>

      {expanded && (
        <div className="p-2.5 pt-0 border-t border-border/50 space-y-2.5">
          {/* Quick Tier Selector Tabs */}
          <div className="flex rounded-md bg-surface p-0.5 border border-border mt-2">
            {(["budget", "recommended", "luxury"] as const).map((tier) => {
              const active = activeTier === tier;
              const count =
                tier === "budget"
                  ? data?.budgetOptions?.length ?? 0
                  : tier === "luxury"
                  ? data?.luxuryOptions?.length ?? 0
                  : data?.recommendedOptions?.length ?? 0;
              return (
                <button
                  key={tier}
                  type="button"
                  onClick={() => handleTierTab(tier)}
                  className={`flex-1 py-1 px-1.5 text-center text-[10px] font-medium rounded capitalize border-0 cursor-pointer transition-colors ${
                    active
                      ? "bg-amber text-white shadow-sm font-semibold"
                      : "text-muted hover:text-ink hover:bg-panel"
                  }`}
                >
                  {tier} {count > 0 && `(${count})`}
                </button>
              );
            })}
          </div>

          {/* Main Hotel Card */}
          <div className="flex gap-2.5 bg-surface rounded-md p-2 border border-border">
            {/* Thumbnail */}
            <div className="relative w-20 h-20 shrink-0 rounded overflow-hidden bg-panel">
              <img
                src={imgError || !hotel.photoUrl ? fallbackPhoto : hotel.photoUrl}
                alt={hotel.name}
                onError={() => setImgError(true)}
                className="w-full h-full object-cover"
              />
              {hotel.starRating && (
                <div className="absolute bottom-1 left-1 bg-black/70 backdrop-blur-xs text-white text-[9px] font-semibold px-1 rounded flex items-center gap-0.5">
                  ★ {hotel.starRating}
                </div>
              )}
            </div>

            {/* Details */}
            <div className="flex-1 min-w-0 flex flex-col justify-between">
              <div>
                <div className="flex items-start justify-between gap-1">
                  <h4 className="font-semibold text-ink text-xs leading-snug line-clamp-1">{hotel.name}</h4>
                </div>
                {hotel.location?.address && (
                  <p className="text-[10px] text-muted truncate mt-0.5">{hotel.location.address}</p>
                )}
                {hotel.reviewScore != null && (
                  <div className="flex items-center gap-1.5 mt-1">
                    <span className="px-1 py-0.2 rounded bg-green-600/10 text-green-700 font-bold text-[10px]">
                      {hotel.reviewScore.toFixed(1)}
                    </span>
                    <span className="text-[10px] text-muted">
                      {hotel.reviewScore >= 9.0
                        ? "Exceptional"
                        : hotel.reviewScore >= 8.5
                        ? "Fabulous"
                        : hotel.reviewScore >= 8.0
                        ? "Very Good"
                        : "Good"}
                      {hotel.reviewCount ? ` (${hotel.reviewCount} reviews)` : ""}
                    </span>
                  </div>
                )}
              </div>

              {/* Price & Booking Link */}
              <div className="flex items-baseline justify-between mt-1 pt-1 border-t border-border/40">
                <div className="text-[11px]">
                  <span className="font-bold text-ink">${Math.round(hotel.pricePerNightUsd)}</span>
                  <span className="text-muted"> / night</span>
                  {nights > 1 && (
                    <span className="text-muted text-[10px]"> · ${Math.round(hotel.totalPriceUsd)} total ({nights} nights)</span>
                  )}
                </div>

                {hotel.bookingUrl && (
                  <a
                    href={hotel.bookingUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-[10px] font-semibold text-amber hover:underline shrink-0"
                  >
                    <span>{hotel.provider === "booking.com" ? "Book on Booking.com" : "Check Rates"}</span>
                    <span>↗</span>
                  </a>
                )}
              </div>
            </div>
          </div>

          {/* Amenities chips */}
          {hotel.amenities && hotel.amenities.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {hotel.amenities.slice(0, 4).map((a) => (
                <span
                  key={a}
                  className="px-1.5 py-0.5 rounded text-[9px] bg-surface border border-border text-muted"
                >
                  {a}
                </span>
              ))}
            </div>
          )}

          {/* Bottom Actions */}
          <div className="flex items-center justify-between pt-1">
            <span className="text-[9px] text-muted">
              Source: {hotel.provider === "booking.com" ? "Booking.com" : "OpenStreetMap"}
            </span>

            {allOptions.length > 1 && (
              <button
                type="button"
                onClick={() => setIsModalOpen(true)}
                className="text-[10px] font-semibold text-amber bg-transparent border-0 p-0 cursor-pointer hover:underline inline-flex items-center gap-1"
              >
                <span>⇄</span>
                <span>View other hotel options & swap ({allOptions.length}) →</span>
              </button>
            )}
          </div>
        </div>
      )}

      {/* Inline Hotel Comparison & Swap Section in Sidebar */}
      {isModalOpen && (
        <div className="mt-2.5 p-3 rounded-xl border border-border/80 bg-surface/70 space-y-3 animate-in fade-in duration-150 text-xs">
          {/* Header */}
          <div className="flex items-center justify-between pb-2 border-b border-border/50">
            <div className="min-w-0 pr-1">
              <h4 className="font-display font-bold text-ink text-xs truncate">
                Swap Accommodation · {destinationCity ?? "Destination"}
              </h4>
              <p className="text-[10px] text-muted mt-0.5">
                {nights} {nights === 1 ? "night" : "nights"} · Select any stay to update your trip plan
              </p>
            </div>
            <button
              type="button"
              onClick={() => setIsModalOpen(false)}
              className="text-muted hover:text-ink text-xs font-semibold px-2 py-0.5 rounded border border-border bg-panel hover:bg-surface transition-colors cursor-pointer"
            >
              Done ✕
            </button>
          </div>

          {/* Filter pills */}
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-[10px] text-muted font-medium shrink-0">Tier:</span>
            {(["all", "budget", "recommended", "luxury"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setFilterTier(t)}
                className={`px-2 py-0.5 rounded-lg text-[10px] capitalize border cursor-pointer transition-colors ${
                  filterTier === t
                    ? "bg-amber text-white border-amber font-semibold shadow-2xs"
                    : "bg-surface border-border text-muted hover:text-ink"
                }`}
              >
                {t}
              </button>
            ))}
          </div>

          {/* Hotel list formatted for sidebar */}
          <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
            {displayedModalOptions.map((opt) => {
              const isSelected = opt.id === hotel.id;
              return (
                <div
                  key={opt.id}
                  className={`rounded-xl border p-2.5 flex gap-2.5 transition-colors ${
                    isSelected
                      ? "border-amber bg-amber/5 ring-1 ring-amber/20 shadow-xs"
                      : "border-border bg-panel hover:border-amber/40 hover:bg-surface/80"
                  }`}
                >
                  <div className="relative w-16 h-16 rounded-lg overflow-hidden bg-surface shrink-0">
                    <img
                      src={opt.photoUrl || fallbackPhoto}
                      alt={opt.name}
                      className="w-full h-full object-cover"
                    />
                    {opt.starRating && (
                      <div className="absolute bottom-0.5 left-0.5 bg-black/70 text-white text-[8px] font-semibold px-1 rounded">
                        ★ {opt.starRating}
                      </div>
                    )}
                  </div>

                  <div className="flex-1 min-w-0 flex flex-col justify-between">
                    <div>
                      <div className="flex items-start justify-between gap-1">
                        <h5 className="font-semibold text-ink text-xs truncate max-w-[150px]">{opt.name}</h5>
                        <span className="shrink-0 px-1 py-0.2 rounded text-[8px] font-bold bg-surface border border-border text-muted uppercase">
                          {opt.tier}
                        </span>
                      </div>
                      {opt.location?.address && (
                        <p className="text-[10px] text-muted mt-0.5 truncate">{opt.location.address}</p>
                      )}
                      {opt.reviewScore != null && (
                        <div className="flex items-center gap-1 mt-0.5">
                          <span className="px-1 py-0.2 rounded bg-green-600/10 text-green-700 font-bold text-[9px]">
                            {opt.reviewScore.toFixed(1)}
                          </span>
                          <span className="text-[9px] text-muted truncate">
                            {opt.reviewCount ? `(${opt.reviewCount} reviews)` : "Verified"}
                          </span>
                        </div>
                      )}
                    </div>

                    <div className="flex items-center justify-between mt-1.5 pt-1.5 border-t border-border/40">
                      <div>
                        <span className="text-xs font-bold text-ink tabular-nums">
                          ${Math.round(opt.pricePerNightUsd)}
                        </span>
                        <span className="text-[9px] text-muted"> / nt</span>
                      </div>

                      <div className="flex items-center gap-1">
                        {opt.bookingUrl && (
                          <a
                            href={opt.bookingUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="px-1.5 py-0.5 rounded text-[9px] font-medium text-ink border border-border hover:bg-surface text-center no-underline"
                          >
                            Link ↗
                          </a>
                        )}
                        <button
                          type="button"
                          onClick={() => handleSelectHotel(opt)}
                          className={`px-2 py-1 rounded-lg text-[9px] font-semibold border-0 cursor-pointer inline-flex items-center gap-0.5 shadow-xs transition-opacity ${
                            isSelected
                              ? "bg-green-600 text-white cursor-default"
                              : "bg-amber text-white hover:opacity-90"
                          }`}
                        >
                          {isSelected ? (
                            <>
                              <span>✓</span>
                              <span>Selected</span>
                            </>
                          ) : (
                            <>
                              <span>⇄</span>
                              <span>Swap</span>
                            </>
                          )}
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}


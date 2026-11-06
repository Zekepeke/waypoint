"use client";

import { useEffect, useState } from "react";
import type { HotelOption, HotelSearchResponse } from "@/lib/api";
import { getTripHotels, selectTripHotel } from "@/lib/api";
import HotelCard, { HotelTrigger } from "./HotelCard";

export interface HotelDetailsWidgetProps {
  tripId?: string | null;
  hotel?: HotelOption | null;
  hotelResponse?: HotelSearchResponse | null;
  destinationCity?: string | null;
  checkInDate?: string | null;
  checkOutDate?: string | null;
  defaultExpanded?: boolean;
  /** A hotel the traveler picked. Whoever handles it saves it (the planning page knows which stay it's for); without
   * a handler the widget saves it as the trip's hotel itself. Never called for the hotel the widget loads. */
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

  useEffect(() => {
    if (propHotel) {
      setActiveHotel(propHotel);
    } else if (propHotelResponse?.hotel) {
      setActiveHotel(propHotelResponse.hotel);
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
            // shown, not picked: the trip already has it, so nothing is saved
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
    if (onHotelSelect) {
      onHotelSelect(selected); // the page saves it, once (two saves of one pick would race for the trip's version)
      return;
    }
    if (tripId && canEdit && data?.options) {
      const idx = data.options.findIndex((o) => o.id === selected.id);
      void selectTripHotel(tripId, { optionIndex: idx >= 0 ? idx : undefined, hotelId: selected.id }).catch(
        (err) => console.warn("Failed persisting hotel selection:", err)
      );
    }
  }

  if (loading) {
    return (
      <div className="rounded-xl border border-border/80 bg-panel/95 px-3 py-2 text-xs text-muted flex items-center gap-2">
        <span className="w-3.5 h-3.5 rounded-full border-2 border-teal-500 border-t-transparent animate-spin shrink-0" />
        <span>Finding hotel accommodations for {destinationCity ?? "trip"}…</span>
      </div>
    );
  }

  if (!activeHotel && (!data || !data.hasHotels)) {
    return null;
  }

  const hotel = activeHotel ?? data?.hotel;
  if (!hotel) return null;

  // The row like the flight's button, opening the hotel card (HotelCard): its details, Swap and Book.
  return (
    <div className="space-y-2">
      <HotelTrigger hotel={hotel} open={expanded} onToggle={() => setExpanded((v) => !v)} />
      {expanded && (
        <HotelCard
          hotel={hotel}
          options={data?.options ?? [hotel]}
          nights={data?.nights ?? 1}
          checkInDate={checkInDate ?? data?.checkInDate}
          checkOutDate={checkOutDate ?? data?.checkOutDate}
          place={destinationCity}
          onSelect={handleSelectHotel}
          onClose={() => setExpanded(false)}
        />
      )}
    </div>
  );
}

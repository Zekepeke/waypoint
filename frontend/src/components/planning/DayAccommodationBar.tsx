"use client";

import { useState } from "react";
import type { HotelOption, HotelSearchResponse } from "@/lib/api";
import HotelCard, { HOTEL_ICON, HotelTrigger } from "@/components/itinerary/HotelCard";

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

/** A day's hotel in the itinerary's header: a row like the flight's button, opening the hotel card (HotelCard). */
export default function DayAccommodationBar({
  dayNumber,
  totalDays,
  hotel,
  hotelResponse,
  unavailable = false,
  destinationCity,
  onHotelSelect,
  onOpenCompare,
}: DayAccommodationBarProps) {
  const [open, setOpen] = useState(false);

  const isLastDay = dayNumber === totalDays && totalDays > 1;
  const currentHotel = hotel ?? hotelResponse?.hotel;

  if (!currentHotel && (!hotelResponse || !hotelResponse.hasHotels)) {
    // No lodging could be found for this night: nothing to pick, and no prompt to go looking.
    if (unavailable && !isLastDay) {
      return (
        <div className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-surface/50 border border-dashed border-border text-xs text-muted">
          <svg className="w-3.5 h-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v2m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z" />
          </svg>
          <span className="text-[11px] font-medium">Hotels cannot be located currently</span>
        </div>
      );
    }
    return (
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          onOpenCompare?.();
        }}
        className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-panel/95 border border-dashed border-border hover:border-teal-500/70 transition-colors cursor-pointer text-xs text-left"
      >
        <span className="flex items-center gap-2 min-w-0 text-ink font-semibold">
          <span className="shrink-0">{HOTEL_ICON}</span>
          <span className="truncate">{isLastDay ? "Check-out / Departure Day" : `Add hotel for Night ${dayNumber}`}</span>
        </span>
        <span className="text-[11px] font-semibold text-black shrink-0">Find hotels →</span>
      </button>
    );
  }

  if (!currentHotel) return null;

  return (
    <div className="space-y-2" onClick={(e) => e.stopPropagation()}>
      <HotelTrigger
        hotel={currentHotel}
        open={open}
        onToggle={() => setOpen((v) => !v)}
        caption={isLastDay ? "Check-out" : `Night ${dayNumber}`}
      />
      {open && (
        <HotelCard
          hotel={currentHotel}
          options={hotelResponse?.options ?? []}
          nights={hotelResponse?.nights ?? 1}
          checkInDate={hotelResponse?.checkInDate}
          checkOutDate={hotelResponse?.checkOutDate}
          place={destinationCity}
          onSelect={onHotelSelect}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  );
}

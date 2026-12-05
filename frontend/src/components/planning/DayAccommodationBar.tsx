"use client";

import { useState } from "react";
import type { HotelOption, HotelSearchResponse } from "@/lib/api";
import HotelCard, { HOTEL_ICON, HotelTrigger } from "@/components/itinerary/HotelCard";
import type { BookedHotelDay } from "@/lib/bookings";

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
  /** A hotel the traveler booked (imported) for this day: shown in place of the suggested one. */
  booked?: BookedHotelDay | null;
  /** Remove that booking (owners and editors); unset hides the button. */
  onRemoveBooking?: () => void;
  /** Someone who can only look at the trip: its hotel, if it has one, and no prompt to go find one. */
  readOnly?: boolean;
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
  booked,
  onRemoveBooking,
  readOnly = false,
}: DayAccommodationBarProps) {
  const [open, setOpen] = useState(false);

  const isLastDay = dayNumber === totalDays && totalDays > 1;
  if (booked) {
    return (
      <BookedHotelBar
        booked={booked}
        open={open}
        onToggle={() => setOpen((v) => !v)}
        caption={booked.isCheckOutDay ? "Check-out" : `Night ${dayNumber}`}
        onRemove={onRemoveBooking}
      />
    );
  }
  const currentHotel = hotel ?? hotelResponse?.hotel;

  if (!currentHotel && readOnly) return null;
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

/** An imported hotel in a day's header: the row, and its booking's details when opened. */
function BookedHotelBar({
  booked,
  open,
  onToggle,
  caption,
  onRemove,
}: {
  booked: BookedHotelDay;
  open: boolean;
  onToggle: () => void;
  caption: string;
  onRemove?: () => void;
}) {
  return (
    <div className="space-y-2" onClick={(e) => e.stopPropagation()}>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        title={open ? "Hide booking details" : "Show booking details"}
        className="w-full flex items-start gap-2 rounded-xl border border-border/80 bg-panel/95 px-3 py-2 text-xs text-ink text-left hover:border-amber/70 transition-colors cursor-pointer"
      >
        <span className="shrink-0 mt-0.5">{HOTEL_ICON}</span>
        <span className="min-w-0 flex-1">
          <span className="block font-semibold leading-snug line-clamp-2 break-words">{booked.name}</span>
          <span className="mt-0.5 flex items-center gap-1.5 flex-wrap text-[11px] text-muted">
            <span className="wp-tag wp-tag--solid">Booked</span>
            <span className="font-medium">{caption}</span>
          </span>
        </span>
      </button>
      {open && (
        <div className="rounded-xl border border-border/80 bg-panel/95 p-3 text-xs space-y-1.5" aria-label={`Booking for ${booked.name}`}>
          {booked.address && <p className="text-muted">{booked.address}</p>}
          <p className="text-ink">{booked.checkIn}</p>
          {booked.checkOut && <p className="text-ink">{booked.checkOut}</p>}
          <div className="flex items-center justify-between gap-2 pt-1.5 border-t border-border/50">
            <span className="text-[11px] text-muted">
              {booked.confirmationNumber && (
                <>
                  Confirmation{" "}
                  <span className="font-mono font-bold text-ink select-all">{booked.confirmationNumber}</span>
                </>
              )}
            </span>
            {onRemove && (
              <button
                type="button"
                onClick={onRemove}
                className="px-2 py-1 rounded-md text-[11px] font-semibold text-muted hover:text-black hover:bg-surface border border-border/60 transition-colors cursor-pointer"
                aria-label={`Remove booking ${booked.name}`}
                title="Remove this booking"
              >
                Remove
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

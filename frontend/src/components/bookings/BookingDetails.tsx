import type { PinnedBooking } from "@/lib/api";
import { BOOKING_LABELS, bookingEndsLine } from "@/lib/bookings";

/** An imported booking's details in the selected stop's card: what was booked, its confirmation number, when it
 * ends when that's another day or a check-out, and its notes. */
export default function BookingDetails({ booking }: { booking: PinnedBooking }) {
  const ends = bookingEndsLine(booking);
  return (
    <section aria-label="Booking details" className="flex flex-col gap-2" data-testid="booking-details">
      <p className="flex items-center gap-2">
        <span className="wp-tag wp-tag--solid">Booked</span>
        <span className="text-sm font-semibold text-ink">{BOOKING_LABELS[booking.type].type}</span>
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        {booking.confirmationNumber && (
          <>
            <dt className="text-muted">Confirmation</dt>
            <dd className="font-mono font-semibold text-ink select-all">{booking.confirmationNumber}</dd>
          </>
        )}
        {ends && (
          <>
            <dt className="text-muted">{booking.type === "hotel" ? "Stay" : "Arrival"}</dt>
            <dd className="text-ink">{ends}</dd>
          </>
        )}
        {booking.notes && (
          <>
            <dt className="text-muted">Notes</dt>
            <dd className="text-ink">{booking.notes}</dd>
          </>
        )}
      </dl>
    </section>
  );
}

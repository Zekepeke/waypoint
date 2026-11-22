/** Importing a booking from a confirmation (Sprint 3 Story 8): the review form's rules, shared by the dialog and its
 * tests. A booking is read into a draft of plain strings the traveler can correct, checked, then saved. */

import type {
  BookedFlight,
  BookingCreate,
  BookingType,
  BookingVenue,
  FoundBooking,
  PinnedBooking,
  PinnedItem,
  RestoredStop,
} from "@/lib/api";
import { toMinutes } from "@/lib/itineraryEdits";

export const BOOKING_TYPES: BookingType[] = ["flight", "hotel", "restaurant", "tour"];

/** How each kind of booking names its fields: a flight departs and arrives, a hotel is checked into and out of. */
export const BOOKING_LABELS: Record<
  BookingType,
  { type: string; place: string; startDate: string; start: string; endDate: string; end: string }
> = {
  // The airport on the trip: where it lands on the trip's first day, else where it leaves from (the backend picks it).
  flight: { type: "Flight", place: "Airport", startDate: "Departs on", start: "Departs", endDate: "Arrives on", end: "Arrives" },
  hotel: { type: "Hotel", place: "Hotel", startDate: "Check-in date", start: "Check-in", endDate: "Check-out date", end: "Check-out" },
  restaurant: { type: "Restaurant", place: "Restaurant", startDate: "Date", start: "Starts", endDate: "Ends on", end: "Ends" },
  tour: { type: "Tour", place: "Meeting point", startDate: "Date", start: "Starts", endDate: "Ends on", end: "Ends" },
};

/** Only a flight or a hotel runs into another day; a restaurant or tour ends the day it starts. */
export function spansDays(type: BookingType | ""): boolean {
  return type === "flight" || type === "hotel";
}

/** Confirmation files the dialog takes. The backend checks again from the file's content. */
export const ACCEPTED_BOOKING_FILES = ".pdf,.png,.jpg,.jpeg,.webp,application/pdf,image/png,image/jpeg,image/webp";
export const MAX_BOOKING_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_PASTED_CHARS = 20_000;

/** Why a file can't be imported, checked before uploading; null when it can be. */
export function bookingFileProblem(file: { name: string; type: string; size: number }): string | null {
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  const pdf = file.type === "application/pdf" || extension === "pdf";
  const image = ["image/png", "image/jpeg", "image/webp"].includes(file.type) || ["png", "jpg", "jpeg", "webp"].includes(extension);
  if (!pdf && !image) return "Upload the confirmation as a PDF or a screenshot (PNG, JPEG or WebP).";
  if (file.size > MAX_BOOKING_FILE_BYTES) return "That file is over 10 MB. Upload a smaller one.";
  return null;
}

/** One booking in the review step: every field a string the form edits, plus whether it's being saved at all. */
export interface BookingDraft {
  key: string;
  include: boolean;
  type: BookingType | "";
  title: string;
  date: string;
  startTime: string;
  endDate: string;
  endTime: string;
  confirmationNumber: string;
  venue: BookingVenue | null;
  notes: string;
  /** A flight's: the airports' codes, the airline and the flight number. */
  airline: string;
  flightNumber: string;
  fromAirport: string;
  toAirport: string;
}

export type BookingField =
  | "type"
  | "title"
  | "date"
  | "startTime"
  | "endDate"
  | "endTime"
  | "venue"
  | "fromAirport"
  | "toAirport";
export type BookingErrors = Partial<Record<BookingField, string>>;

/** A booking as read, made into a draft. A title the file didn't give is built from the place. */
export function toDraft(found: FoundBooking, index: number): BookingDraft {
  const venue = found.venue?.name?.trim() ? found.venue : null;
  return {
    key: `booking-${index}`,
    include: true,
    type: found.type && BOOKING_TYPES.includes(found.type) ? found.type : "",
    title: found.title?.trim() || venue?.name || "",
    date: found.date ?? "",
    startTime: found.startTime ?? "",
    endDate: found.endDate && found.endDate !== found.date ? found.endDate : "",
    endTime: found.endTime ?? "",
    confirmationNumber: found.confirmationNumber ?? "",
    venue,
    notes: found.notes ?? "",
    airline: found.flight?.airline ?? "",
    flightNumber: found.flight?.flightNumber ?? "",
    fromAirport: found.flight?.fromAirport ?? "",
    toAirport: found.flight?.toAirport ?? "",
  };
}

const AIRPORT_CODE = /^[A-Za-z]{3}$/;

export function isLocated(venue: BookingVenue | null): venue is BookingVenue & { lat: number; lng: number } {
  return venue != null && typeof venue.lat === "number" && typeof venue.lng === "number";
}

/** "Nov 3" for a YYYY-MM-DD, for messages. */
function shortDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return iso;
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

/** What's wrong with a draft, by field; empty when it can be saved. The trip's dates bound when it starts: a booking
 * on a day the trip doesn't have can't go on the plan (a hotel's check-out may be the morning after the trip). */
export function validateDraft(draft: BookingDraft, trip: { startDate: string; endDate: string }): BookingErrors {
  const errors: BookingErrors = {};
  const labels = draft.type ? BOOKING_LABELS[draft.type] : BOOKING_LABELS.tour;
  if (!draft.type) errors.type = "Pick what kind of booking this is.";
  if (!draft.title.trim()) errors.title = "Give it a name.";
  if (!isLocated(draft.venue)) {
    errors.venue = draft.venue ? `Pick the matching place for ${draft.venue.name}.` : `Find the ${labels.place.toLowerCase()}.`;
  }

  if (!draft.date) errors.date = "Pick the date.";
  else if (draft.date < trip.startDate || draft.date > trip.endDate) {
    errors.date = `${shortDate(draft.date)} isn't one of this trip's days (${shortDate(trip.startDate)} to ${shortDate(trip.endDate)}).`;
  }

  const start = toMinutes(draft.startTime);
  const end = toMinutes(draft.endTime);
  if (start == null) errors.startTime = `Give the ${labels.start.toLowerCase()} time.`;
  if (end == null) errors.endTime = `Give the ${labels.end.toLowerCase()} time.`;

  const endsLater = spansDays(draft.type) && draft.endDate !== "" && draft.endDate !== draft.date;
  if (draft.type === "hotel" && !draft.endDate) errors.endDate = "Pick the check-out date.";
  if (endsLater && draft.date && draft.endDate < draft.date) {
    errors.endDate = `${labels.endDate} can't be before ${labels.startDate.toLowerCase()}.`;
  } else if (!endsLater && start != null && end != null && end <= start) {
    errors.endTime = `${labels.end} has to be after ${labels.start.toLowerCase()}.`;
  }

  if (draft.type === "flight") {
    if (draft.fromAirport.trim() && !AIRPORT_CODE.test(draft.fromAirport.trim())) {
      errors.fromAirport = "Use the airport's 3-letter code (JFK).";
    }
    if (draft.toAirport.trim() && !AIRPORT_CODE.test(draft.toAirport.trim())) {
      errors.toAirport = "Use the airport's 3-letter code (LGA).";
    }
  }
  return errors;
}

/** A flight draft's own details as saved, or null when it has none (or isn't a flight). */
function flightOf(draft: BookingDraft): BookedFlight | null {
  if (draft.type !== "flight") return null;
  const flight: BookedFlight = {
    fromAirport: draft.fromAirport.trim().toUpperCase() || null,
    toAirport: draft.toAirport.trim().toUpperCase() || null,
    airline: draft.airline.trim() || null,
    flightNumber: draft.flightNumber.trim().toUpperCase() || null,
  };
  return Object.values(flight).some(Boolean) ? flight : null;
}

/** The draft as the save request sends it. Call only once validateDraft finds nothing. */
export function toCreate(draft: BookingDraft): BookingCreate {
  if (!draft.type || !isLocated(draft.venue)) throw new Error("This booking isn't complete.");
  const { name, address, lat, lng, placeId } = draft.venue;
  return {
    type: draft.type,
    title: draft.title.trim(),
    date: draft.date,
    startTime: draft.startTime,
    endDate: spansDays(draft.type) && draft.endDate && draft.endDate !== draft.date ? draft.endDate : null,
    endTime: draft.endTime,
    confirmationNumber: draft.confirmationNumber.trim() || null,
    venue: { name, address: address ?? null, lat, lng, placeId: placeId ?? null },
    notes: draft.notes.trim() || null,
    flight: flightOf(draft),
  };
}

/** What removing a booking put back, one line each: "Musée Rodin is back at 14:00." or why one couldn't go back. */
export function summarizeRestored(stops: RestoredStop[]): string[] {
  return stops.map((stop) =>
    stop.restored
      ? `${stop.name} is back at ${stop.startTime}.`
      : `${stop.name} didn't go back${stop.whyNot ? `: ${stop.whyNot.charAt(0).toLowerCase()}${stop.whyNot.slice(1)}` : "."}`,
  );
}

/** The imported booking a plan stop is, by its pinned id (null for an ordinary stop or a pinned event). The details
 * live on the trip's pinned item, not the stop, so there's one copy of them. */
export function bookingOf(items: PinnedItem[] | null | undefined, pinnedId: string | null | undefined): PinnedBooking | null {
  if (!pinnedId) return null;
  return items?.find((item) => item.id === pinnedId && item.kind === "booking")?.booking ?? null;
}

/** "Wed, Nov 4" for a YYYY-MM-DD. */
function weekdayDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return iso;
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

/** When a booking ends as booked, when its slot in the plan doesn't show it: an overnight flight's landing or a
 * hotel's check-out ("Lands Wed, Nov 4 at 06:15", "Check-out Thu, Nov 5 at 11:00"). Null otherwise. */
export function bookingEndsLine(booking: PinnedBooking): string | null {
  const at = booking.endTime ? ` at ${booking.endTime}` : "";
  if (booking.type === "hotel" && booking.endDate) return `Check-out ${weekdayDate(booking.endDate)}${at}`;
  if (booking.type === "hotel" && booking.endTime) return `Check-out at ${booking.endTime}`;
  if (booking.type === "flight" && booking.endDate) return `Lands ${weekdayDate(booking.endDate)}${at}`;
  return null;
}

/** An imported flight as the flight card lists it. */
export interface BookedFlightRow {
  /** Its pinned item's id. */
  id: string;
  title: string;
  /** "Sat, Dec 19" */
  date: string;
  /** "HVN → LGA", or the airport on the plan when the confirmation didn't give both. */
  route: string;
  /** "14:40–15:25", "22:40–06:15 (+1 day)" */
  times: string;
  /** "Sound & Skyline Air SSA 118" */
  flight: string | null;
  confirmationNumber: string | null;
  /** It's the trip's flight (it took the suggested one's place), shown above the list. */
  isTripFlight: boolean;
}

/** The trip's imported flights in time order, for the flight card: every one, whichever day it's on.
 * `tripFlightId`: the id of the trip's flight, "booking-{itemId}" when a booked one is it. */
export function bookedFlights(items: PinnedItem[] | null | undefined, tripFlightId?: string | null): BookedFlightRow[] {
  return (items ?? [])
    .filter((item) => item.kind === "booking" && item.booking?.type === "flight")
    .sort((a, b) => `${a.date} ${a.startTime}`.localeCompare(`${b.date} ${b.startTime}`))
    .map((item) => {
      const booking = item.booking!;
      const { fromAirport, toAirport, airline, flightNumber } = booking.flight ?? {};
      const end = booking.endTime ?? item.endTime;
      const nextDay = booking.endDate && booking.endDate !== item.date ? " (+1 day)" : "";
      return {
        id: item.id,
        title: item.title,
        date: weekdayDate(item.date),
        route: fromAirport && toAirport ? `${fromAirport} → ${toAirport}` : item.venue.name,
        times: `${item.startTime}–${end}${nextDay}`,
        flight: [airline, flightNumber].filter(Boolean).join(" ") || null,
        confirmationNumber: booking.confirmationNumber ?? null,
        isTripFlight: tripFlightId === `booking-${item.id}`,
      };
    });
}

/** Whether a plan stop is an imported flight's (shown on the flight card, not in the itinerary). */
function isFlightStop(loc: { pinnedId?: string | null }, flightIds: ReadonlySet<string>): boolean {
  return Boolean(loc.pinnedId && flightIds.has(loc.pinnedId));
}

/** The stops the itinerary and map show: all but the imported flights'. */
export function withoutFlightStops<T extends { pinnedId?: string | null }>(stops: T[], flightIds: ReadonlySet<string>): T[] {
  return flightIds.size === 0 ? stops : stops.filter((loc) => !isFlightStop(loc, flightIds));
}

/** A slot in a day as shown (flight stops left out) as a position among all of the day's stops: before the stop
 * shown there, or right after the last one shown. On a day showing nothing, after the trip's arriving flight when
 * it's the trip's first day, else before the flight (one leaving). */
export function slotAmongAll<T extends { id: string; pinnedId?: string | null }>(
  all: T[],
  flightIds: ReadonlySet<string>,
  shownIndex: number,
  firstDay = false,
): number {
  const shown = withoutFlightStops(all, flightIds);
  if (shownIndex < shown.length) return all.indexOf(shown[shownIndex]);
  if (shown.length > 0) return all.indexOf(shown[shown.length - 1]) + 1;
  if (firstDay) return all.length;
  const flight = all.findIndex((loc) => isFlightStop(loc, flightIds));
  return flight >= 0 ? flight : all.length;
}

/** An imported hotel as a day's hotel bar shows it, in place of the hotel suggested for that night. */
export interface BookedHotelDay {
  /** Its pinned item's id. */
  id: string;
  name: string;
  address: string | null;
  confirmationNumber: string | null;
  /** "Check-in Sat, Dec 19 at 15:00" */
  checkIn: string;
  /** "Check-out Wed, Dec 23 at 11:00", or null when the confirmation didn't say. */
  checkOut: string | null;
  /** This day is the stay's check-out: the traveler leaves it, no night there. */
  isCheckOutDay: boolean;
}

/** "YYYY-MM-DD" one day later. */
function nextDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const next = new Date(Date.UTC(y, m - 1, d + 1));
  return next.toISOString().slice(0, 10);
}

/** Each day an imported hotel covers, by date: every night from check-in up to check-out, and the check-out day
 * itself. A hotel without a check-out date covers its check-in night. The first booking saved for a date wins. */
export function bookedHotelsByDate(items: PinnedItem[] | null | undefined): Map<string, BookedHotelDay> {
  const byDate = new Map<string, BookedHotelDay>();
  const hotels = (items ?? [])
    .filter((item) => item.kind === "booking" && item.booking?.type === "hotel")
    .sort((a, b) => a.date.localeCompare(b.date));
  for (const item of hotels) {
    const booking = item.booking!;
    const checkOutDate = booking.endDate && booking.endDate > item.date ? booking.endDate : null;
    const at = (time?: string | null) => (time ? ` at ${time}` : "");
    const base = {
      id: item.id,
      name: item.title,
      address: booking.address ?? null,
      confirmationNumber: booking.confirmationNumber ?? null,
      checkIn: `Check-in ${weekdayDate(item.date)}${at(item.startTime)}`,
      checkOut: checkOutDate ? `Check-out ${weekdayDate(checkOutDate)}${at(booking.endTime)}` : null,
    };
    // Bounded, so a mistyped year can't loop for long (a booking is checked against the trip's days anyway).
    for (let date = item.date, n = 0; n < 60 && (date === item.date || (checkOutDate && date <= checkOutDate)); n++) {
      if (!byDate.has(date)) byDate.set(date, { ...base, isCheckOutDay: date === checkOutDate });
      if (!checkOutDate) break;
      date = nextDate(date);
    }
  }
  return byDate;
}

/** The imported bookings shown on a card (flights on the flight card, hotels in the days' hotel bars) instead of
 * as stops in the itinerary. */
export function cardBookingIds(items: PinnedItem[] | null | undefined): Set<string> {
  return new Set(
    (items ?? [])
      .filter((item) => item.kind === "booking" && (item.booking?.type === "flight" || item.booking?.type === "hotel"))
      .map((item) => item.id),
  );
}

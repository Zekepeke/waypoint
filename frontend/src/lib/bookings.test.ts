import { describe, expect, it } from "vitest";

import type { FoundBooking, PinnedItem } from "@/lib/api";
import {
  bookingEndsLine,
  bookingFileProblem,
  bookedFlights,
  bookedHotelsByDate,
  cardBookingIds,
  slotAmongAll,
  withoutFlightStops,
  bookingOf,
  summarizeRestored,
  toCreate,
  toDraft,
  validateDraft,
} from "@/lib/bookings";

const TRIP = { startDate: "2026-11-02", endDate: "2026-11-05" };
const LOCATED = { name: "Le Comptoir", address: "9 Carrefour de l'Odéon", lat: 48.85, lng: 2.34, placeId: "osm_1" };

const DINNER: FoundBooking = {
  type: "restaurant", title: "Dinner at Le Comptoir", date: "2026-11-03", startTime: "19:30", endTime: "21:00",
  confirmationNumber: "ABC123", venue: LOCATED,
};

describe("bookingFileProblem", () => {
  it("takes a PDF or a screenshot", () => {
    expect(bookingFileProblem({ name: "conf.pdf", type: "application/pdf", size: 1000 })).toBeNull();
    expect(bookingFileProblem({ name: "shot.png", type: "image/png", size: 1000 })).toBeNull();
  });

  it("refuses other files and ones over 10 MB", () => {
    expect(bookingFileProblem({ name: "trip.docx", type: "application/msword", size: 1000 })).toMatch(/PDF or a screenshot/);
    expect(bookingFileProblem({ name: "big.pdf", type: "application/pdf", size: 11 * 1024 * 1024 })).toMatch(/10 MB/);
  });
});

describe("validateDraft", () => {
  it("asks for an airport's 3-letter code on a flight", () => {
    const flight = { ...toDraft({ ...DINNER, type: "flight", startTime: "07:00", endTime: "09:00" }, 0) };
    expect(validateDraft({ ...flight, fromAirport: "JFK", toAirport: "" }, TRIP)).toEqual({});
    const errors = validateDraft({ ...flight, fromAirport: "New Haven", toAirport: "LG1" }, TRIP);
    expect(errors.fromAirport).toMatch(/3-letter code/);
    expect(errors.toAirport).toMatch(/3-letter code/);
  });

  it("accepts a complete booking on a trip day", () => {
    expect(validateDraft(toDraft(DINNER, 0), TRIP)).toEqual({});
  });

  it("says a date outside the trip, naming the trip's dates", () => {
    const errors = validateDraft(toDraft({ ...DINNER, date: "2026-11-09" }, 0), TRIP);
    expect(errors.date).toBe("Nov 9 isn't one of this trip's days (Nov 2 to Nov 5).");
  });

  it("asks for what the confirmation didn't show", () => {
    const errors = validateDraft(toDraft({ title: "Booking", venue: { name: "Le Comptoir" } }, 0), TRIP);
    expect(Object.keys(errors).sort()).toEqual(["date", "endTime", "startTime", "type", "venue"]);
    expect(errors.venue).toBe("Pick the matching place for Le Comptoir.");
  });

  it("wants a same-day booking to end after it starts", () => {
    expect(validateDraft(toDraft({ ...DINNER, endTime: "19:00" }, 0), TRIP).endTime).toBe("Ends has to be after starts.");
  });

  it("lets an overnight flight land the next day", () => {
    const flight = toDraft({ ...DINNER, type: "flight", startTime: "22:00", endDate: "2026-11-04", endTime: "06:30" }, 0);
    expect(validateDraft(flight, TRIP)).toEqual({});
  });

  it("needs a hotel's check-out date, not before check-in", () => {
    const hotel = toDraft({ ...DINNER, type: "hotel", startTime: "15:00", endTime: "11:00" }, 0);
    expect(validateDraft(hotel, TRIP).endDate).toBe("Pick the check-out date.");
    expect(validateDraft({ ...hotel, endDate: "2026-11-01" }, TRIP).endDate).toBe(
      "Check-out date can't be before check-in date.",
    );
  });
});

describe("toCreate", () => {
  it("sends the corrected booking, empty extras as null", () => {
    const draft = { ...toDraft(DINNER, 0), confirmationNumber: "  ", startTime: "20:00" };
    expect(toCreate(draft)).toEqual({
      type: "restaurant", title: "Dinner at Le Comptoir", date: "2026-11-03", startTime: "20:00", endDate: null,
      endTime: "21:00", confirmationNumber: null, venue: LOCATED, notes: null, flight: null,
    });
  });

  it("sends a flight's airports and number, tidied", () => {
    const found: FoundBooking = {
      ...DINNER, type: "flight", title: "SSA 118", startTime: "14:40", endTime: "15:25",
      flight: { fromAirport: "HVN", toAirport: "LGA", airline: "Sound & Skyline Air", flightNumber: "SSA 118" },
    };
    const draft = { ...toDraft(found, 0), toAirport: "lga ", flightNumber: "ssa 118" };
    expect(toCreate(draft).flight).toEqual({
      fromAirport: "HVN", toAirport: "LGA", airline: "Sound & Skyline Air", flightNumber: "SSA 118",
    });
  });

  it("leaves flight details off a booking that isn't a flight, or a flight with none", () => {
    const found: FoundBooking = { ...DINNER, flight: { fromAirport: "JFK" } };
    expect(toCreate(toDraft(found, 0)).flight).toBeNull();
    expect(toCreate(toDraft({ ...DINNER, type: "flight", startTime: "07:00", endTime: "09:00" }, 0)).flight).toBeNull();
  });

  it("drops an end date on a booking that can't span days", () => {
    expect(toCreate({ ...toDraft(DINNER, 0), endDate: "2026-11-04" }).endDate).toBeNull();
  });
});

describe("summarizeRestored", () => {
  it("says what went back and why the rest didn't", () => {
    expect(
      summarizeRestored([
        { name: "Musée Rodin", date: "2026-11-03", startTime: "14:00", endTime: "16:00", restored: true },
        { name: "Musée Picasso", date: "2026-11-03", startTime: "10:00", endTime: "12:00", restored: false,
          whyNot: "Its time (10:00) is taken now." },
      ]),
    ).toEqual(["Musée Rodin is back at 14:00.", "Musée Picasso didn't go back: its time (10:00) is taken now."]);
  });

  it("says nothing when the booking made way for nothing", () => {
    expect(summarizeRestored([])).toEqual([]);
  });
});

describe("bookingOf", () => {
  const base = {
    title: "x", date: "2026-11-03", startTime: "19:30", endTime: "21:00", venue: { name: "v", lat: 0, lng: 0 },
    addedBy: "u1", addedAt: "2026-11-01T00:00:00Z", flagged: false,
  };
  const items: PinnedItem[] = [
    { ...base, id: "b1", kind: "booking", booking: { type: "restaurant", confirmationNumber: "LCR-48213" } },
    { ...base, id: "e1", kind: "event" },
  ];

  it("finds a stop's booking by its pinned id", () => {
    expect(bookingOf(items, "b1")?.confirmationNumber).toBe("LCR-48213");
  });

  it("is null for a pinned event or an ordinary stop", () => {
    expect(bookingOf(items, "e1")).toBeNull();
    expect(bookingOf(items, null)).toBeNull();
    expect(bookingOf(undefined, "b1")).toBeNull();
  });
});

describe("bookingEndsLine", () => {
  it("says when an overnight flight lands and when a hotel's check-out is", () => {
    expect(bookingEndsLine({ type: "flight", endDate: "2026-11-04", endTime: "06:15" })).toBe("Lands Wed, Nov 4 at 06:15");
    expect(bookingEndsLine({ type: "hotel", endDate: "2026-11-05", endTime: "11:00" })).toBe("Check-out Thu, Nov 5 at 11:00");
    expect(bookingEndsLine({ type: "hotel", endTime: "11:00" })).toBe("Check-out at 11:00");
  });

  it("says nothing when the slot already shows it", () => {
    expect(bookingEndsLine({ type: "flight", endTime: "09:05" })).toBeNull();
    expect(bookingEndsLine({ type: "restaurant", endTime: "21:00" })).toBeNull();
  });
});

describe("bookedFlights", () => {
  const flight = (id: string, date: string, startTime: string, booking: Partial<PinnedItem["booking"]> = {}): PinnedItem => ({
    id, title: `Flight ${id}`, date, startTime, endTime: "23:59", kind: "booking", addedBy: "u1", addedAt: "", flagged: false,
    venue: { name: "LaGuardia Airport (LGA)", lat: 40.77, lng: -73.87 },
    booking: { type: "flight", ...booking },
  });

  it("lists every imported flight in time order, marking the trip's flight", () => {
    const rows = bookedFlights(
      [
        flight("back", "2026-12-23", "18:00", { endTime: "18:45", confirmationNumber: "SKY4R7",
          flight: { fromAirport: "LGA", toAirport: "HVN", airline: "Sound & Skyline Air", flightNumber: "SSA 121" } }),
        flight("out", "2026-12-19", "14:40", { endTime: "15:25", confirmationNumber: "SKY4R7",
          flight: { fromAirport: "HVN", toAirport: "LGA", airline: "Sound & Skyline Air", flightNumber: "SSA 118" } }),
        { ...flight("dinner", "2026-12-19", "19:00"), booking: { type: "restaurant" } },
      ],
      "booking-out",
    );
    expect(rows.map((r) => [r.id, r.route, r.times, r.flight, r.isTripFlight])).toEqual([
      ["out", "HVN → LGA", "14:40–15:25", "Sound & Skyline Air SSA 118", true],
      ["back", "LGA → HVN", "18:00–18:45", "Sound & Skyline Air SSA 121", false],
    ]);
    expect(rows[0].date).toBe("Sat, Dec 19");
  });

  it("falls back to the airport on the plan, and says when it lands the next day", () => {
    const [row] = bookedFlights([flight("x", "2026-11-03", "22:40", { endDate: "2026-11-04", endTime: "06:15" })]);
    expect(row).toMatchObject({ route: "LaGuardia Airport (LGA)", times: "22:40–06:15 (+1 day)", flight: null });
  });
});

describe("flight stops in the itinerary", () => {
  const FLIGHTS = new Set(["f-out", "f-back"]);
  const stop = (id: string, startTime: string, pinnedId?: string) => ({ id, startTime, pinnedId: pinnedId ?? null });
  const arrival = [stop("pin-f-out", "14:40", "f-out"), stop("tower", "16:30"), stop("dinner", "19:00")];
  const departure = [stop("museum", "09:00"), stop("lunch", "12:00"), stop("pin-f-back", "16:00", "f-back")];

  it("leaves imported flights out of what's shown, and an event or a visit in", () => {
    const day = [...arrival, stop("pin-concert", "21:00", "concert")];
    expect(withoutFlightStops(day, FLIGHTS).map((s) => s.id)).toEqual(["tower", "dinner", "pin-concert"]);
    expect(withoutFlightStops(day, new Set())).toBe(day);
  });

  it("puts a slot in the shown list at the same place among all the day's stops", () => {
    expect(slotAmongAll(arrival, FLIGHTS, 0)).toBe(1); // before the first stop shown: after the landing
    expect(slotAmongAll(arrival, FLIGHTS, 2)).toBe(3); // after the last
    expect(slotAmongAll(departure, FLIGHTS, 2)).toBe(2); // after the last shown: still before the departure
    expect(slotAmongAll(departure, FLIGHTS, 0)).toBe(0);
  });

  it("fills a day showing nothing after the trip's arriving flight and before a departing one", () => {
    expect(slotAmongAll([arrival[0]], FLIGHTS, 0, true)).toBe(1); // an afternoon landing: still after it
    expect(slotAmongAll([departure[2]], FLIGHTS, 0)).toBe(0);
    expect(slotAmongAll([], FLIGHTS, 0)).toBe(0);
  });
});

describe("bookedHotelsByDate", () => {
  const hotel = (id: string, date: string, booking: Partial<PinnedItem["booking"]> = {}): PinnedItem => ({
    id, title: `Hotel ${id}`, date, startTime: "15:00", endTime: "15:30", kind: "booking", addedBy: "u1", addedAt: "",
    flagged: false, venue: { name: `Hotel ${id}`, lat: 40.75, lng: -73.98 },
    booking: { type: "hotel", confirmationNumber: "HX-1", endDate: "2026-12-22", endTime: "11:00", ...booking },
  });

  it("covers each night from check-in and the check-out day", () => {
    const days = bookedHotelsByDate([hotel("a", "2026-12-19")]);
    expect([...days.keys()]).toEqual(["2026-12-19", "2026-12-20", "2026-12-21", "2026-12-22"]);
    expect(days.get("2026-12-19")).toMatchObject({
      name: "Hotel a", confirmationNumber: "HX-1", checkIn: "Check-in Sat, Dec 19 at 15:00",
      checkOut: "Check-out Tue, Dec 22 at 11:00", isCheckOutDay: false,
    });
    expect(days.get("2026-12-22")?.isCheckOutDay).toBe(true);
  });

  it("covers just its night without a check-out date, and the first saved keeps a shared date", () => {
    const days = bookedHotelsByDate([hotel("b", "2026-12-21", { endDate: null }), hotel("a", "2026-12-19")]);
    expect(days.get("2026-12-21")?.id).toBe("a");
    expect(bookedHotelsByDate([hotel("b", "2026-12-21", { endDate: null })]).size).toBe(1);
  });

  it("puts flights and hotels on cards, and leaves restaurants and tours in the itinerary", () => {
    const tour = { ...hotel("t", "2026-12-20"), booking: { type: "tour" as const } };
    const event = { ...hotel("e", "2026-12-20"), kind: "event" as const, booking: null };
    expect([...cardBookingIds([hotel("a", "2026-12-19"), tour, event])]).toEqual(["a"]);
  });
});

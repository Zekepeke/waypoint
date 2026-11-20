import { describe, expect, it } from "vitest";

import type { FoundBooking } from "@/lib/api";
import { bookingFileProblem, summarizeRestored, toCreate, toDraft, validateDraft } from "@/lib/bookings";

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
      endTime: "21:00", confirmationNumber: null, venue: LOCATED, notes: null,
    });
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

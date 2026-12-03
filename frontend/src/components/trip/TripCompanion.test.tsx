import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import TripCompanion from "@/components/trip/TripCompanion";
import type { TripPlanResponse, TripResponse } from "@/lib/api";
import type { AlbumPhoto, JournalEntry } from "@/lib/api";

// The map (Mapbox GL) as a stand-in that shows what it's given: the day, the picked place, and where the traveler is.
type MapProps = {
  locations: { id: string; name: string; dayNumber?: number | null }[];
  onSelectLocation?: (l: unknown) => void;
  selectedDay: number | null;
  selectedLocation: { name: string } | null;
  selfPosition?: { lat: number; lng: number } | null;
};
vi.mock("next/dynamic", () => ({
  default: () => (props: MapProps) => (
    <div data-testid="map" data-day={props.selectedDay ?? "all"} data-picked={props.selectedLocation?.name ?? ""}
      data-me={props.selfPosition ? `${props.selfPosition.lat},${props.selfPosition.lng}` : ""}>
      {props.locations.filter((l) => props.selectedDay == null || l.dayNumber === props.selectedDay).map((l) => (
        <button key={l.id} type="button" onClick={() => props.onSelectLocation?.(l)}>Pin {l.name}</button>
      ))}
    </div>
  ),
}));
vi.mock("@/components/PlaceImage", () => ({ default: () => <span data-testid="photo" /> }));
const api = vi.hoisted(() => ({ addAlbumPhoto: vi.fn() }));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()), getTripRoute: vi.fn(async () => null),
  addAlbumPhoto: api.addAlbumPhoto,
}));
// jsdom can't decode or compress a picture: a prepared photo as a real one would come back, its own date and GPS
// included (which an activity's photo must not use).
const prepare = vi.hoisted(() => vi.fn());
vi.mock("@/lib/albumPhoto", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/albumPhoto")>()), prepareAlbumPhoto: prepare,
}));

const visit = (name: string, start: string, end: string, extra: Record<string, unknown> = {}) => ({
  placeId: `p-${name}`, name, category: "museum", startTime: start, endTime: end,
  location: { lat: 38.7, lng: -9.1 }, estimatedCostUsd: 12, ...extra,
});

const TRIP = {
  id: "trip-1", name: "Lisbon", tripType: "destination", startDate: "2026-06-01", endDate: "2026-06-03",
  destinationSummary: "Lisbon", additionalStops: [], stopsAlongWay: [], preferences: {}, isRoundTrip: false,
  visibility: "private", createdAt: "", updatedAt: "", shareLink: null, packingList: [], tripMembers: {},
} as unknown as TripResponse;

const PLAN = {
  tripId: "trip-1", status: "complete", legs: [], stops: [], suggestions: [],
  days: [
    { date: "2026-06-01", dayIndex: 0, kind: "explore", stopName: "Lisbon", activities: [
      visit("Belém Tower", "10:00", "11:30"), visit("Jerónimos Monastery", "12:00", "13:30")] },
    { date: "2026-06-02", dayIndex: 1, kind: "explore", stopName: "Sintra", activities: [
      visit("Pena Palace", "09:30", "12:00"), visit("Quinta da Regaleira", "13:00", "15:00")] },
    { date: "2026-06-03", dayIndex: 2, kind: "departure", stopName: "Lisbon", activities: [] },
  ],
} as unknown as TripPlanResponse;

const at = (iso: string) => new Date(iso); // local time

describe("a finished trip, used while on it", () => {
  it("opens on today while the trip is on, and says what's on now and next", () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-06-02T10:15:00")} />);
    expect(screen.getByRole("tab", { name: /^Today/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("map")).toHaveAttribute("data-day", "2");
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("Now Pena Palace · until 12:00 PM");
    expect(status).toHaveTextContent("Next Quinta da Regaleira · 1:00 PM");
    expect(within(status).getByRole("button", { name: "Directions to Quinta da Regaleira" })).toBeInTheDocument();
  });

  it("tells the page which day it shows: today's, the first, then whichever is picked", async () => {
    const onDay = vi.fn();
    const { unmount } = render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-06-03T09:00:00")} onDayChange={onDay} />);
    expect(onDay).toHaveBeenLastCalledWith(3); // today's date is the trip's third day
    unmount();
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-07-01T09:00:00")} onDayChange={onDay} />);
    expect(onDay).toHaveBeenLastCalledWith(1); // after the trip: its first day
    await userEvent.click(screen.getByRole("tab", { name: /^Day 2/ }));
    expect(onDay).toHaveBeenLastCalledWith(2);
  });

  it("before the trip opens on its first day, with no now or next", () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} />);
    expect(screen.getByRole("tab", { name: /^Day 1/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("tab", { name: /^Today/ })).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByRole("button", { name: "Show Belém Tower on the map" })).toBeInTheDocument();
  });

  it("goes from day to day, each with its schedule and its map, and a photo of every stop", async () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} />);
    await userEvent.click(screen.getByRole("tab", { name: /^Day 2/ }));
    expect(screen.getByTestId("map")).toHaveAttribute("data-day", "2");
    const schedule = screen.getByRole("region", { name: "Day 2 schedule" });
    expect(within(schedule).getAllByRole("button", { name: /^Show / }).map((b) => b.getAttribute("aria-label"))).toEqual([
      "Show Pena Palace on the map", "Show Quinta da Regaleira on the map"]);
    expect(within(schedule).getByText("9:30 AM")).toBeInTheDocument();
    expect(within(schedule).getAllByTestId("photo")).toHaveLength(2);

    await userEvent.click(screen.getByRole("button", { name: "Show Quinta da Regaleira on the map" }));
    expect(screen.getByTestId("map")).toHaveAttribute("data-picked", "Quinta da Regaleira");

    await userEvent.click(screen.getByRole("tab", { name: /^Day 3/ }));
    expect(screen.getByText("Heading home today.")).toBeInTheDocument();
  });
});

describe("directions, the map's pins, and the larger map", () => {
  it("gives a picked pin's directions in each maps app, a button for each", async () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} />);
    const map = screen.getAllByTestId("map")[0];
    await userEvent.click(within(map).getByRole("button", { name: "Pin Belém Tower" }));
    const apps = screen.getByRole("group", { name: "Directions to Belém Tower" });
    const hrefs = Object.fromEntries(within(apps).getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")]));
    expect(hrefs).toEqual({
      "Google Maps": "https://www.google.com/maps/dir/?api=1&destination=38.700000,-9.100000",
      "Apple Maps": "https://maps.apple.com/?daddr=38.700000,-9.100000&q=Bel%C3%A9m%20Tower",
      Waze: "https://waze.com/ul?ll=38.700000,-9.100000&navigate=yes",
      OpenStreetMap: "https://www.openstreetmap.org/directions?to=38.700000%2C-9.100000",
    });
    expect(within(apps).getByRole("link", { name: "Directions in Google Maps" })).toHaveAttribute("target", "_blank");
  });

  it("has no directions on the checklist's rows: they're on the pin's card", () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} />);
    const schedule = screen.getByRole("region", { name: "Day 1 schedule" });
    expect(within(schedule).queryByRole("button", { name: /^Directions to Belém Tower/ })).toBeNull();
  });

  it("says what a pin is when it's clicked, with directions to it", async () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} />);
    const map = screen.getAllByTestId("map")[0];
    await userEvent.click(within(map).getByRole("button", { name: "Pin Jerónimos Monastery" }));
    const card = within(map.parentElement as HTMLElement).getByRole("status");
    expect(card).toHaveTextContent("Jerónimos Monastery");
    expect(card).toHaveTextContent("Day 1 · 12:00 PM – 1:30 PM");
    expect(card).toHaveTextContent("$12 per person");
    expect(within(card).getByRole("group", { name: "Directions to Jerónimos Monastery" })).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Close" }));
    expect(within(map.parentElement as HTMLElement).queryByRole("status")).toBeNull();
  });

  it("expands the map into the larger pop-up, on the same day, its pins giving directions too", async () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} />);
    await userEvent.click(screen.getByRole("tab", { name: /^Day 2/ }));
    await userEvent.click(screen.getByRole("button", { name: "Expand the map" }));
    const popup = screen.getByRole("dialog", { name: "Map of Lisbon" });
    expect(within(popup).getByTestId("map")).toHaveAttribute("data-day", "2");
    await userEvent.click(within(popup).getByRole("button", { name: "Pin Pena Palace" }));
    expect(within(popup).getByRole("group", { name: "Directions to Pena Palace" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Map of Lisbon" })).toBeNull();
  });
});

describe("where the traveler is", () => {
  let onPosition: ((p: { coords: { latitude: number; longitude: number; accuracy: number } }) => void) | null;
  const clearWatch = vi.fn();

  beforeEach(() => {
    onPosition = null;
    clearWatch.mockReset();
    Object.defineProperty(navigator, "geolocation", {
      configurable: true,
      value: { watchPosition: vi.fn((ok) => { onPosition = ok; return 7; }), clearWatch },
    });
  });
  afterEach(() => {
    Object.defineProperty(navigator, "geolocation", { configurable: true, value: undefined });
  });

  it("is shown on the map from the start, and stops being watched when they hide it", async () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-06-02T10:15:00")} />);
    act(() => onPosition?.({ coords: { latitude: 38.79, longitude: -9.39, accuracy: 20 } }));
    expect(screen.getByTestId("map")).toHaveAttribute("data-me", "38.79,-9.39");
    await userEvent.click(screen.getByRole("button", { name: "Hide where I am" }));
    expect(clearWatch).toHaveBeenCalledWith(7);
    expect(screen.getByTestId("map")).toHaveAttribute("data-me", "");
    await userEvent.click(screen.getByRole("button", { name: "Show where I am" })); // and back on
    expect(screen.getByRole("button", { name: "Hide where I am" })).toBeInTheDocument();
  });

  it("is quietly off when the browser won't say where they are, until they ask for it themselves", async () => {
    Object.defineProperty(navigator, "geolocation", {
      configurable: true,
      value: { watchPosition: vi.fn((_ok, fail) => { fail(); return 1; }), clearWatch },
    });
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-06-02T10:15:00")} />);
    expect(await screen.findByRole("button", { name: "Show where I am" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("says so when the location can't be had", async () => {
    Object.defineProperty(navigator, "geolocation", {
      configurable: true,
      value: { watchPosition: vi.fn((_ok, fail) => { fail(); return 1; }), clearWatch },
    });
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-06-02T10:15:00")} />);
    await userEvent.click(screen.getByRole("button", { name: "Show where I am" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("couldn't be found");
  });
});

describe("adding photos of an activity from its card", () => {
  beforeEach(() => {
    api.addAlbumPhoto.mockReset();
    prepare.mockReset();
    URL.revokeObjectURL = vi.fn();
  });

  async function openCard(name: string) {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} onPhotoAdded={added} />);
    const map = screen.getAllByTestId("map")[0];
    await userEvent.click(within(map).getByRole("button", { name: `Pin ${name}` }));
    return within(map.parentElement as HTMLElement).getAllByRole("status")[0];
  }
  const added = vi.fn();
  const file = () => new File([new Uint8Array([0xff, 0xd8, 0xff])], "IMG_1.jpg", { type: "image/jpeg" });

  it("puts the button under the place's photo", async () => {
    const card = await openCard("Belém Tower");
    const button = within(card).getByRole("button", { name: "Add a photo of Belém Tower" });
    expect(button.closest(".tp-fullmap-photo-column")?.firstElementChild).toHaveAttribute("data-testid", "photo");
  });

  it("writes a journal entry about the place from its card too, when the page takes one", async () => {
    const write = vi.fn();
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} onWriteAbout={write} />);
    const map = screen.getAllByTestId("map")[0];
    await userEvent.click(within(map).getByRole("button", { name: "Pin Belém Tower" }));
    const card = within(map.parentElement as HTMLElement).getAllByRole("status")[0];
    await userEvent.click(within(card).getByRole("button", { name: "Write a journal entry about Belém Tower" }));
    expect(write).toHaveBeenCalledWith(expect.objectContaining({ name: "Belém Tower", dayNumber: 1 }));
  });

  it("logs an expense at the place from its card, and shows what the group spent there", async () => {
    const log = vi.fn();
    const open = vi.fn();
    const dinner = {
      id: "e1", title: "Tickets", category: "activities", amountCents: 3000, paidBy: "me", splitMode: "equal",
      participants: ["me"], amounts: {}, percents: {}, items: [], taxCents: 0, tipCents: 0, merchant: null, day: 1,
      location: { name: "Belém Tower", placeId: "p-Belém Tower" }, shares: { me: 3000 }, usernames: {}, createdBy: "me",
      createdAt: "2026-05-20T10:00:00Z", updatedAt: null, canEdit: true,
    } as const;
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} onLogExpense={log}
      expenses={[{ ...dinner, participants: [...dinner.participants], items: [] }]} onOpenExpense={open} />);
    const map = screen.getAllByTestId("map")[0];
    await userEvent.click(within(map).getByRole("button", { name: "Pin Belém Tower" }));
    const card = within(map.parentElement as HTMLElement).getAllByRole("status")[0];
    expect(within(card).getByText(/Spent here: \$30\.00/)).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: /Edit Tickets/ }));
    expect(open).toHaveBeenCalledWith(expect.objectContaining({ id: "e1" }));
    await userEvent.click(within(card).getByRole("button", { name: "Log an expense at Belém Tower" }));
    expect(log).toHaveBeenCalledWith(expect.objectContaining({ name: "Belém Tower", dayNumber: 1 }));
  });

  it("has no journal button on a card when the page doesn't take entries", async () => {
    const card = await openCard("Belém Tower");
    expect(within(card).queryByRole("button", { name: /Write a journal entry/ })).not.toBeInTheDocument();
  });

  it("tags the photo with the activity's day and place, whatever the photo says itself", async () => {
    added.mockReset();
    prepare.mockResolvedValue({ blob: new Blob(["small"]), width: 2000, height: 1500, previewUrl: "blob:p",
      takenAt: "2025-01-01T08:00:00", gps: { lat: 51.5, lng: -0.12 } }); // somewhere else, another year
    api.addAlbumPhoto.mockResolvedValue({ id: "new" });
    const card = await openCard("Jerónimos Monastery");
    fireEvent.change(within(card).getByLabelText("Choose photos of Jerónimos Monastery"), { target: { files: [file()] } });
    await waitFor(() => expect(api.addAlbumPhoto).toHaveBeenCalledTimes(1));
    const [tripId, , details] = api.addAlbumPhoto.mock.calls[0];
    expect(tripId).toBe("trip-1");
    expect(details).toEqual({ day: 1, takenAt: null, caption: "",
      location: { name: "Jerónimos Monastery", placeId: "p-Jerónimos Monastery", lat: 38.7, lng: -9.1 } });
    expect(added).toHaveBeenCalledWith({ id: "new" }); // the page's Photos tab gets it
    expect(await within(card).findByText("1 added to the album")).toBeInTheDocument();
  });

  it("says why a file can't be added", async () => {
    const { TripPhotoError } = await import("@/lib/tripPhoto");
    prepare.mockRejectedValue(new TripPhotoError("Only JPEG, PNG, WebP or HEIC photos can be used."));
    const card = await openCard("Belém Tower");
    fireEvent.change(within(card).getByLabelText("Choose photos of Belém Tower"), { target: { files: [file()] } });
    expect(await within(card).findByRole("alert")).toHaveTextContent("Only JPEG, PNG, WebP or HEIC photos can be used.");
    expect(api.addAlbumPhoto).not.toHaveBeenCalled();
  });

  it("displays uploaded photos on the place card and allows opening them", async () => {
    const onOpen = vi.fn();
    const photos = [
      { id: "photo-1", day: 1, location: { name: "Belém Tower", placeId: "p-Belém Tower" }, caption: "Sunny day", uploadedByUsername: "ana" },
    ] as unknown as AlbumPhoto[];
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} photos={photos} onOpenPhoto={onOpen} />);
    const map = screen.getAllByTestId("map")[0];
    await userEvent.click(within(map).getByRole("button", { name: "Pin Belém Tower" }));
    const card = within(map.parentElement as HTMLElement).getAllByRole("status")[0];
    expect(within(card).getByText("Photos here (1)")).toBeInTheDocument();
    expect(within(card).getByText("@ana")).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: /Open photo: Sunny day/ }));
    expect(onOpen).toHaveBeenCalledWith(photos[0]);
  });

  it("displays journal notes on the place card and allows opening them", async () => {
    const onOpenJournal = vi.fn();
    const journal = [
      { id: "note-1", day: 1, location: { name: "Belém Tower", placeId: "p-Belém Tower" }, text: "Beautiful sea breeze", createdByUsername: "ana" },
    ] as unknown as JournalEntry[];
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} journal={journal} onOpenJournal={onOpenJournal} />);
    const map = screen.getAllByTestId("map")[0];
    await userEvent.click(within(map).getByRole("button", { name: "Pin Belém Tower" }));
    const card = within(map.parentElement as HTMLElement).getAllByRole("status")[0];
    expect(within(card).getByText("Journal notes (1)")).toBeInTheDocument();
    expect(within(card).getByText("Beautiful sea breeze")).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: /Open journal note by @ana/ }));
    expect(onOpenJournal).toHaveBeenCalledWith(journal[0]);
  });
});


describe("a finished trip's travel and stays", () => {
  const hotel = { id: "h1", name: "Hotel Avenida", pricePerNightUsd: 120, totalPriceUsd: 240, tier: "recommended", provider: "booking.com" };
  const seg = (o: string, d: string, dep: string, arr: string) => ({
    origin: { iata: o }, destination: { iata: d }, airline: "TAP", flightNumber: "TP 202",
    departingAt: dep, arrivingAt: arr, duration: "7h 10m",
  });
  const trip = {
    ...TRIP, startingCity: "Boston", primaryDestination: "Lisbon",
    flightRoute: { hasFlight: true, flight: {
      originAirport: { iata: "BOS" }, destinationAirport: { iata: "LIS" }, airline: "TAP", flightNumber: "TP 202",
      durationText: "7h 10m", stops: 0, waypoints: [], isLive: true, priceUsd: 650,
      segments: [seg("BOS", "LIS", "2026-06-01T06:00:00", "2026-06-01T09:10:00")] } },
    hotelOptions: { hasHotels: true, destination: "Lisbon", nights: 2, hotel, options: [hotel], budgetOptions: [],
      recommendedOptions: [], luxuryOptions: [], provider: "booking.com", isFallback: false },
  } as unknown as TripResponse;
  const plan = { ...PLAN, days: [
    { ...PLAN.days[0], activities: [
      visit("Belém Tower", "10:00", "11:30", { location: { lat: 38.6916, lng: -9.2160 } }),
      visit("Jerónimos Monastery", "12:00", "13:30", { location: { lat: 38.6979, lng: -9.2068 } }),
      visit("LX Factory", "14:30", "16:00", { location: { lat: 38.7036, lng: -9.1785 }, travelMinutesFromPrevious: 12 }),
    ] },
    PLAN.days[1], PLAN.days[2],
  ] } as unknown as TripPlanResponse;

  it("shows the flight there, the day's walks and drives between stops, and the hotel picked for the night", () => {
    render(<TripCompanion trip={trip} plan={plan} now={at("2026-05-20T10:00:00")} />);
    const before = screen.getByRole("list", { name: "Before the day's plans" });
    expect(within(before).getByText("Flight BOS → LIS")).toBeInTheDocument();
    expect(within(before).getByText(/6:00 AM – 9:10 AM · 7h 10m · TAP TP 202/)).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: /min walk to Jerónimos Monastery$/ })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "12 min drive to LX Factory" })).toBeInTheDocument(); // the planner's
    const after = screen.getByRole("list", { name: "After the day's plans" });
    expect(within(after).getByText("Check in: Hotel Avenida")).toBeInTheDocument();
  });

  it("on the last day: checking out of the hotel, then the flight home", async () => {
    render(<TripCompanion trip={trip} plan={plan} now={at("2026-05-20T10:00:00")} />);
    await userEvent.click(screen.getByRole("tab", { name: /Day 3/ }));
    expect(within(screen.getByRole("list", { name: "Before the day's plans" })).getByText("Check out: Hotel Avenida"))
      .toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "After the day's plans" })).getByText("Return flight LIS → BOS"))
      .toBeInTheDocument();
    expect(screen.queryByText("Heading home today.")).not.toBeInTheDocument();
  });
});

describe("the day's weather, and an ended trip", () => {
  it("says what the day's weather will be like, under its title", () => {
    const plan = { ...PLAN, days: [{ ...PLAN.days[0], weather: {
      condition: "Partly Cloudy", maxTemperature: 77.4, minTemperature: 61, precipitationLikelihood: 20,
      sunrise: "2026-06-01T06:12", sunset: "2026-06-01T21:05", temperatureUnit: "F" } }, PLAN.days[1], PLAN.days[2]] };
    render(<TripCompanion trip={TRIP} plan={plan as TripPlanResponse} now={at("2026-05-20T10:00:00")} />);
    expect(screen.getByLabelText("The day's weather")).toHaveTextContent(
      "Partly Cloudy · 77°F / 61°F · 20% chance of rain · 6:12 AM – 9:05 PM daylight");
  });

  it("says when it's only what's typical, and nothing on a day without any", async () => {
    const plan = { ...PLAN, days: [{ ...PLAN.days[0], weather: { condition: "Clear", maxTemperature: 70,
      isHistoricalAverage: true } }, PLAN.days[1], PLAN.days[2]] };
    render(<TripCompanion trip={TRIP} plan={plan as TripPlanResponse} now={at("2026-05-20T10:00:00")} />);
    expect(screen.getByLabelText("The day's weather")).toHaveTextContent("typical for the time of year");
    await userEvent.click(screen.getByRole("tab", { name: /Day 2/ }));
    expect(screen.queryByLabelText("The day's weather")).toBeNull();
  });

  it("has nothing to add from a pin's card once the trip has ended", async () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} readOnly onWriteAbout={vi.fn()} />);
    const map = screen.getAllByTestId("map")[0];
    await userEvent.click(within(map).getByRole("button", { name: "Pin Belém Tower" }));
    const card = within(map.parentElement as HTMLElement).getAllByRole("status")[0];
    expect(within(card).queryByRole("button", { name: /Add a photo|Write a journal entry/ })).toBeNull();
    expect(within(card).getByRole("group", { name: "Directions to Belém Tower" })).toBeInTheDocument();
    const schedule = screen.getByRole("region", { name: "Day 1 schedule" });
    expect(within(schedule).queryByRole("button", { name: /Add a photo|Write a journal entry/ })).toBeNull();
  });

  it("adds a photo or a journal entry right from a stop on the checklist", async () => {
    const onWriteAbout = vi.fn();
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-05-20T10:00:00")} onWriteAbout={onWriteAbout} />);
    const schedule = screen.getByRole("region", { name: "Day 1 schedule" });
    expect(within(schedule).getByRole("button", { name: "Add a photo of Belém Tower" })).toBeInTheDocument();
    await userEvent.click(within(schedule).getByRole("button", { name: "Write a journal entry about Belém Tower" }));
    expect(onWriteAbout).toHaveBeenCalledWith(expect.objectContaining({ name: "Belém Tower" }));
  });
});

describe("the day's weather hour by hour, and each activity's", () => {
  const hourly = Array.from({ length: 24 }, (_, h) => ({
    time: `2026-06-02T${String(h).padStart(2, "0")}:00`, temperature: 55 + h, precipitationLikelihood: h === 15 ? 60 : 0,
    condition: h === 15 ? "Rain" : "Clear",
  }));
  const plan = { ...PLAN, days: [PLAN.days[0], { ...PLAN.days[1],
    weather: { condition: "Clear", maxTemperature: 78, minTemperature: 55, temperatureUnit: "F", hourlyForecast: hourly },
    activities: [
      visit("Pena Palace", "09:30", "12:00", { weather: { temperature: 64.6, condition: "Clear", precipitationLikelihood: 0 } }),
      visit("Quinta da Regaleira", "13:00", "15:00", { weather: { temperature: 70, condition: "Rain", precipitationLikelihood: 60 } }),
    ] }, PLAN.days[2]] } as unknown as TripPlanResponse;

  it("shows the waking hours, each with its weather, and marks the hour it is now on today", () => {
    render(<TripCompanion trip={TRIP} plan={plan} now={at("2026-06-02T10:15:00")} />);
    const hours = within(screen.getByRole("list", { name: "Hour by hour" })).getAllByRole("listitem");
    expect(hours).toHaveLength(17); // 6 AM to 10 PM
    expect(hours[0]).toHaveAttribute("aria-label", "6 AM, Clear, 61°F");
    expect(hours[4]).toHaveAttribute("aria-label", "Now, Clear, 65°F");
    expect(hours[9]).toHaveAttribute("aria-label", "3 PM, Rain, 70°F, 60% rain");
  });

  it("marks no hour on another day than today", async () => {
    render(<TripCompanion trip={TRIP} plan={plan} now={at("2026-05-20T10:00:00")} />);
    await userEvent.click(screen.getByRole("tab", { name: /Day 2/ }));
    expect(within(screen.getByRole("list", { name: "Hour by hour" })).queryByText("Now")).toBeNull();
  });

  it("gives each activity its weather while it's on, with the chance of rain when it's likely", () => {
    render(<TripCompanion trip={TRIP} plan={plan} now={at("2026-06-02T08:00:00")} />);
    expect(screen.getByLabelText("Clear, 65°F")).toBeInTheDocument();
    expect(screen.getByLabelText("Rain, 70°F, 60% chance of rain")).toBeInTheDocument();
  });
});

describe("traveling mode: each day a checklist (Story 5)", () => {
  const STARTED = { ...TRIP, status: "traveling", currentDay: 2, completedDays: {} } as unknown as TripResponse;
  const state = (extra: Record<string, unknown> = {}) => ({
    status: "traveling" as const, currentDay: 2, totalDays: 3, version: 3,
    completedDays: { "1": { at: "2026-06-01T21:00:00Z", by: "uid-2" } },
    checkoffs: [{ scope: "group" as const, day: 1, activityKey: "p-Belém Tower", name: "Belém Tower",
                  checkedAt: "2026-06-01T10:15:00", checkedBy: "uid-2", checkedByUsername: "ana" }],
    ...extra,
  });
  const companion = (props: Partial<Parameters<typeof TripCompanion>[0]> = {}) => render(
    <TripCompanion trip={STARTED} plan={PLAN} now={at("2026-07-01T12:00:00")} travel={state()}
      onSetDone={vi.fn(async () => {})} onFinishDay={vi.fn(async () => {})} {...props} />,
  );

  it("opens on the current day, its activities in order with how many are done", () => {
    companion();
    expect(screen.getByRole("tab", { name: /^Day 2/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: /^Day 2/ })).toHaveTextContent("Current day");
    expect(screen.getByText("0 of 2 done")).toBeInTheDocument();
    expect(screen.getAllByRole("checkbox").map((c) => c.getAttribute("aria-label")))
      .toEqual(["Pena Palace done", "Quinta da Regaleira done"]);
    expect(screen.getAllByRole("checkbox").every((c) => !(c as HTMLInputElement).disabled)).toBe(true);
  });

  it("checks off an activity and unchecks it, by its key", async () => {
    const onSetDone = vi.fn(async () => {});
    const { rerender } = companion({ onSetDone });
    await userEvent.click(screen.getByRole("checkbox", { name: "Pena Palace done" }));
    expect(onSetDone).toHaveBeenCalledWith(2, "p-Pena Palace", "group", true);
    // The page answers with the new state: it's done, with the time and who, and the count goes up.
    const checked = state({ checkoffs: [{ scope: "group", day: 2, activityKey: "p-Pena Palace", name: "Pena Palace",
      checkedAt: "2026-06-02T14:05:00", checkedBy: "uid-1", checkedByUsername: "traveler" }] });
    rerender(<TripCompanion trip={STARTED} plan={PLAN} now={at("2026-07-01T12:00:00")} travel={checked}
      onSetDone={onSetDone} onFinishDay={vi.fn(async () => {})} />);
    expect(screen.getByRole("checkbox", { name: "Pena Palace done" })).toBeChecked();
    expect(screen.getByText("Done 2:05 PM · by traveler")).toBeInTheDocument();
    expect(screen.getByText("1 of 2 done")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Pena Palace done" }));
    expect(onSetDone).toHaveBeenLastCalledWith(2, "p-Pena Palace", "group", false);
  });

  it("shows a finished day locked, with what was done, and a later day not open yet", async () => {
    companion();
    await userEvent.click(screen.getByRole("tab", { name: /^Day 1/ }));
    expect(screen.getByRole("tab", { name: /^Day 1/ })).toHaveTextContent("✓");
    expect(screen.getByText("1 of 2 done")).toBeInTheDocument();
    expect(screen.getByText("Finished · locked")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Belém Tower done" })).toBeChecked();
    expect(screen.getAllByRole("checkbox").every((c) => (c as HTMLInputElement).disabled)).toBe(true);
    expect(screen.queryByRole("button", { name: /^Finish/ })).toBeNull();
  });

  it("asks first, saying what's left unchecked, and can be put off", async () => {
    const onFinishDay = vi.fn(async () => {});
    companion({ onFinishDay });
    await userEvent.click(screen.getByRole("button", { name: "Finish Day 2" }));
    const dialog = screen.getByRole("dialog", { name: "Finish Day 2?" });
    expect(dialog).toHaveTextContent("2 of the day's 2 activities aren't checked off.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Not yet" }));
    expect(onFinishDay).not.toHaveBeenCalled();
  });

  it("says one activity isn't checked off, not \"aren't\"", async () => {
    companion({ travel: state({ checkoffs: [{ scope: "group", day: 2, activityKey: "p-Pena Palace", name: "Pena Palace",
      checkedAt: "2026-06-02T10:00:00", checkedBy: "uid-1", checkedByUsername: "traveler" }] }) });
    await userEvent.click(screen.getByRole("button", { name: "Finish Day 2" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("1 of the day's 2 activities isn't checked off.");
  });

  it("finishes the day once it's confirmed", async () => {
    const onFinishDay = vi.fn(async () => {});
    companion({ onFinishDay });
    await userEvent.click(screen.getByRole("button", { name: "Finish Day 2" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Finish day" }));
    expect(onFinishDay).toHaveBeenCalledWith(2);
  });

  it("on the last day, finishing it finishes the trip", async () => {
    companion({ travel: state({ currentDay: 3 }) });
    expect(screen.getByRole("tab", { name: /^Day 3/ })).toHaveAttribute("aria-selected", "true");
    await userEvent.click(screen.getByRole("button", { name: "Finish the trip" }));
    expect(screen.getByRole("dialog", { name: "Finish the trip?" })).toHaveTextContent("completes the trip");
  });

  it("follows the trip to its next day when it moves on", () => {
    const { rerender } = companion();
    rerender(<TripCompanion trip={STARTED} plan={PLAN} now={at("2026-07-01T12:00:00")} travel={state({ currentDay: 3 })}
      onSetDone={vi.fn(async () => {})} onFinishDay={vi.fn(async () => {})} />);
    expect(screen.getByRole("tab", { name: /^Day 3/ })).toHaveAttribute("aria-selected", "true");
  });

  it("says why a check-off didn't save, and takes it back", async () => {
    companion({ onSetDone: vi.fn(async () => { throw new Error("Only the current day's activities can be checked off."); }) });
    await userEvent.click(screen.getByRole("checkbox", { name: "Pena Palace done" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only the current day's activities");
    expect(screen.getByRole("checkbox", { name: "Pena Palace done" })).not.toBeChecked();
    expect(screen.getByText("0 of 2 done")).toBeInTheDocument();
  });

  it("shows a check-off at once, before the backend has answered, and keeps the rest open to check", async () => {
    let answer: () => void = () => {};
    const onSetDone = vi.fn(() => new Promise<void>((resolve) => { answer = resolve; }));
    companion({ onSetDone, myUsername: "ryan" });
    await userEvent.click(screen.getByRole("checkbox", { name: "Pena Palace done" }));
    expect(screen.getByRole("checkbox", { name: "Pena Palace done" })).toBeChecked();
    expect(screen.getByText("1 of 2 done")).toBeInTheDocument();
    expect(screen.getByText(/^Done .* · by ryan$/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Quinta da Regaleira done" })).toBeEnabled();
    // Unchecking it straight away shows too, still before any answer.
    await userEvent.click(screen.getByRole("checkbox", { name: "Pena Palace done" }));
    expect(screen.getByRole("checkbox", { name: "Pena Palace done" })).not.toBeChecked();
    await act(async () => answer());
  });

  it("switches to the member's own plan of the day, checked off for them alone", async () => {
    const onSetDone = vi.fn(async () => {});
    const mine = { dayId: "2026-06-02", stopName: "Sintra", groupStopName: "Sintra", stopChanged: false,
      updatedAt: "", activities: [{ placeId: "p-Monserrate", name: "Monserrate Palace", category: "garden",
        startTime: "10:00", endTime: "12:00", location: { lat: 38.79, lng: -9.42 } }] };
    companion({ onSetDone, myPlans: [mine] });
    await userEvent.click(screen.getByRole("button", { name: "My plan" }));
    expect(screen.getByText("0 of 1 done")).toBeInTheDocument();
    expect(within(screen.getByTestId("map")).getByRole("button", { name: "Pin Monserrate Palace" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Monserrate Palace done" }));
    expect(onSetDone).toHaveBeenCalledWith(2, "p-Monserrate", "mine", true);
  });

  it("is only a schedule to look at without traveling mode", () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-06-02T12:00:00")} />);
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Finish/ })).toBeNull();
  });
});

describe("reviewing places while traveling (Story 5)", () => {
  const STARTED = { ...TRIP, status: "traveling", currentDay: 2, completedDays: {} } as unknown as TripResponse;
  const travel = {
    status: "traveling" as const, currentDay: 2, totalDays: 3, version: 3, completedDays: {},
    checkoffs: [{ scope: "group" as const, day: 2, activityKey: "p-Quinta da Regaleira", name: "Quinta da Regaleira",
                  checkedAt: "2026-06-02T15:00:00", checkedBy: "uid-2", checkedByUsername: "ana" }],
  };
  const reviews = {
    reviews: [{ activityKey: "p-Quinta da Regaleira", placeName: "Quinta da Regaleira", day: 2, uid: "uid-2",
      username: "ana", stars: 4, text: "The well!", createdAt: "2026-06-02T16:00:00Z", updatedAt: "2026-06-02T16:00:00Z" }],
    places: { "p-Quinta da Regaleira": { average: 4, count: 1 } },
  };

  it("asks for stars and a review right after a place is checked off", async () => {
    const onSaveReview = vi.fn(async () => {});
    render(<TripCompanion trip={STARTED} plan={PLAN} now={at("2026-07-01T12:00:00")} travel={travel}
      onSetDone={vi.fn(async () => {})} reviews={reviews} myUid="uid-1" onSaveReview={onSaveReview} />);
    await userEvent.click(screen.getByRole("checkbox", { name: "Pena Palace done" }));
    const form = await screen.findByRole("form", { name: "Review Pena Palace" });
    await userEvent.click(within(form).getByRole("radio", { name: /^5 stars/ }));
    await userEvent.type(within(form).getByLabelText("Your review of Pena Palace"), "Like a fairy tale");
    await userEvent.click(within(form).getByRole("button", { name: "Save review" }));
    expect(onSaveReview).toHaveBeenCalledWith("p-Pena Palace", 5, "Like a fairy tale");
    await waitFor(() => expect(screen.queryByRole("form", { name: "Review Pena Palace" })).toBeNull());
  });

  it("shows each place's average with its stop, and lets a checked-off one be reviewed later", async () => {
    render(<TripCompanion trip={STARTED} plan={PLAN} now={at("2026-07-01T12:00:00")} travel={travel}
      onSetDone={vi.fn(async () => {})} reviews={reviews} myUid="uid-1" onSaveReview={vi.fn(async () => {})} />);
    expect(screen.getByRole("button", { name: /4\.0/ })).toHaveTextContent("· 1 review");
    // Checked off by someone else, not reviewed by this member yet: they can.
    await userEvent.click(screen.getByRole("button", { name: "Review it" }));
    expect(screen.getByText("How was Quinta da Regaleira?")).toBeInTheDocument();
  });

  it("doesn't ask when the check-off is undone", async () => {
    render(<TripCompanion trip={STARTED} plan={PLAN} now={at("2026-07-01T12:00:00")} travel={travel}
      onSetDone={vi.fn(async () => {})} reviews={reviews} myUid="uid-1" onSaveReview={vi.fn(async () => {})} />);
    await userEvent.click(screen.getByRole("checkbox", { name: "Quinta da Regaleira done" }));
    expect(screen.queryByRole("form")).toBeNull();
  });
});

describe("an ended trip, seen whole", () => {
  it("has All days, as the planner does: every day's stops in order, and the whole trip on the map", async () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-07-01T10:00:00")} readOnly />);
    await userEvent.click(screen.getByRole("tab", { name: /^All days/ }));
    expect(screen.getByRole("tab", { name: /^All days/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("map")).toHaveAttribute("data-day", "all");
    const whole = screen.getByRole("region", { name: "The whole trip" });
    expect(within(whole).getAllByRole("heading", { level: 3 }).map((h) => h.textContent?.split(/(?<=Day \d)/)[0]))
      .toEqual(["Day 1", "Day 2", "Day 3"]);
    expect(within(whole).getAllByRole("button", { name: /^Show / }).map((b) => b.getAttribute("aria-label"))).toEqual([
      "Show Belém Tower on the map", "Show Jerónimos Monastery on the map",
      "Show Pena Palace on the map", "Show Quinta da Regaleira on the map"]);
    expect(within(whole).getByText("Nothing planned.")).toBeInTheDocument(); // day 3

    await userEvent.click(within(whole).getByRole("button", { name: "Show Pena Palace on the map" }));
    expect(screen.getByTestId("map")).toHaveAttribute("data-picked", "Pena Palace");

    // A day's heading goes to that day.
    await userEvent.click(within(whole).getByRole("button", { name: "Day 2" }));
    expect(screen.getByTestId("map")).toHaveAttribute("data-day", "2");
    expect(screen.getByRole("tab", { name: /^Day 2/ })).toHaveAttribute("aria-selected", "true");
  });

  it("isn't offered while the trip is still on", () => {
    render(<TripCompanion trip={TRIP} plan={PLAN} now={at("2026-06-01T10:00:00")} />);
    expect(screen.queryByRole("tab", { name: /^All days/ })).toBeNull();
  });
});

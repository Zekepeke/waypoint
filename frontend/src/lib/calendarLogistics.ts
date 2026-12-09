import type {
  FlightRouteResult,
  HotelOption,
  HotelSearchResponse,
  PinnedItem,
  PlanDay,
  SideTripFlights,
  StayHotels,
} from "@/lib/api";

/**
 * What a trip's days hold besides its visits, for the calendar: the flights (each segment when its times are known),
 * the long drives of road-trip and driven side-trip days, and where each night is slept (check in, the nights
 * between, check out).
 */
export type LogisticsKind = "flight" | "drive" | "checkin" | "night" | "checkout";

export interface CalendarLogisticsItem {
  id: string;
  kind: LogisticsKind;
  /** YYYY-MM-DD: the day it's on. */
  date: string;
  /** Before the day's visits (a morning flight, a drive, checking out) or after them (an evening flight, the night). */
  when: "start" | "end";
  /** "HH:MM", when known. */
  time?: string | null;
  endTime?: string | null;
  title: string;
  detail?: string | null;
  durationText?: string | null;
  priceUsd?: number | null;
  /** The price is Waypoint's estimate, not a fare (a flight leg no provider had). */
  priceEstimated?: boolean;
}

export interface LogisticsInputs {
  /** The trip's days, in order (YYYY-MM-DD). */
  dates: string[];
  tripType: string | null | undefined;
  homeFlight?: FlightRouteResult | null;
  /** The trip's own ends, for the flight home when its times aren't known. */
  originName?: string | null;
  destinationName?: string | null;
  sideTripFlights?: SideTripFlights | null;
  /** The flight picked for an extra-destination leg (by index) in place of the one found. */
  sideLegPicks?: Record<number, FlightRouteResult>;
  planDays?: PlanDay[];
  hotelsEnabled?: boolean;
  /** Every place the trip sleeps, with the chosen hotel. */
  stays?: StayHotels[] | null;
  /** A single-destination trip's one hotel, for when it has no stays. */
  hotelOptions?: HotelSearchResponse | null;
  /** The trip's pinned items: its imported flights and hotels are the trip's own, in place of the suggested ones
   * (whatever the suggestion settings). */
  pinnedItems?: PinnedItem[] | null;
}

const LATE_FROM = 15 * 60; // a flight leaving at 3 PM or later goes after the day's visits

function minutes(time: string): number {
  const [h, m] = time.split(":").map((p) => parseInt(p, 10));
  return (h || 0) * 60 + (m || 0);
}

function datePart(iso?: string | null): string | null {
  return iso && /^\d{4}-\d{2}-\d{2}/.test(iso) ? iso.slice(0, 10) : null;
}

function timePart(iso?: string | null): string | null {
  const m = iso ? /T(\d{2}:\d{2})/.exec(iso) : null;
  return m ? m[1] : null;
}

function cityOf(name?: string | null): string {
  return (name ?? "").split(",")[0].trim();
}

function formatDrive(min: number): string {
  const h = Math.floor(min / 60);
  const m = Math.round(min % 60);
  return h > 0 ? (m > 0 ? `${h} hr ${m} min` : `${h} hr${h > 1 ? "s" : ""}`) : `${m} min`;
}

/** One flight: a calendar item per segment when its times are known, else one on `fallbackDate`. */
function flightItems(
  idPrefix: string,
  flight: FlightRouteResult,
  fallbackDate: string,
  dates: string[],
  fallbackTitle: string
): CalendarLogisticsItem[] {
  const onTrip = (d: string | null) => (d && dates.includes(d) ? d : fallbackDate);
  const segments = flight.segments ?? [];
  if (segments.length > 0) {
    return segments.map((seg, i) => {
      const time = timePart(seg.departingAt);
      return {
        id: `${idPrefix}-seg${i}`,
        kind: "flight",
        date: onTrip(datePart(seg.departingAt)),
        when: time != null && minutes(time) >= LATE_FROM ? "end" : "start",
        time,
        endTime: timePart(seg.arrivingAt),
        title: `Flight ${seg.origin.iata} → ${seg.destination.iata}`,
        detail: [seg.airline || flight.airline, seg.flightNumber].filter(Boolean).join(" "),
        durationText: seg.duration || null,
        priceUsd: i === 0 ? flight.priceUsd ?? null : null,
        priceEstimated: Boolean(flight.estimated),
      };
    });
  }
  return [
    {
      id: `${idPrefix}-out`,
      kind: "flight",
      date: fallbackDate,
      when: "start",
      title: fallbackTitle || `Flight ${flight.originAirport.iata} → ${flight.destinationAirport.iata}`,
      detail: [flight.airline, flight.flightNumber].filter(Boolean).join(" "),
      durationText: flight.durationText || null,
      priceUsd: flight.priceUsd ?? null,
      priceEstimated: Boolean(flight.estimated),
    },
  ];
}

/** The flight back on a round trip: found and priced with the outbound. With its own segments kept (searches since
 * they were), a row per segment with its times, like the way there; otherwise one row, its times left to booking. */
function returnItem(id: string, date: string, from: string, to: string, flight: FlightRouteResult | null): CalendarLogisticsItem[] {
  const back = flight?.returnSegments ?? [];
  if (flight && back.length > 0) {
    return back.map((seg, i) => {
      const time = timePart(seg.departingAt);
      return {
        id: `${id}-seg${i}`,
        kind: "flight",
        date,
        when: time != null && minutes(time) >= LATE_FROM ? "end" : "start",
        time,
        endTime: timePart(seg.arrivingAt),
        title: `Flight ${seg.origin.iata} → ${seg.destination.iata}`,
        detail: [seg.airline || flight.airline, seg.flightNumber].filter(Boolean).join(" "),
        durationText: seg.duration || null,
      };
    });
  }
  return [{
    id,
    kind: "flight",
    date,
    when: "end",
    title: `Return flight ${from} → ${to}`,
    detail: flight ? `${flight.airline}, in the round-trip fare · times on booking` : "Times on booking",
    durationText: flight?.durationText ?? null,
  }];
}

function hotelLine(hotel: HotelOption | null, place: string): string {
  return hotel ? hotel.name : `a hotel in ${cityOf(place)}`;
}

function stayItems(
  id: string,
  place: string,
  hotel: HotelOption | null,
  checkIn: string,
  checkOut: string,
  nightDates: string[],
  dates: string[]
): CalendarLogisticsItem[] {
  const out: CalendarLogisticsItem[] = [];
  const nights = nightDates.length;
  const where = hotelLine(hotel, place);
  if (dates.includes(checkIn)) {
    out.push({
      id: `${id}-in`,
      kind: "checkin",
      date: checkIn,
      when: "end",
      title: `Check in: ${where}`,
      detail: `${cityOf(place)} · ${nights} night${nights === 1 ? "" : "s"}`,
      priceUsd: hotel?.totalPriceUsd ?? null,
    });
  }
  for (const d of nightDates) {
    if (d === checkIn || !dates.includes(d)) continue;
    out.push({ id: `${id}-night-${d}`, kind: "night", date: d, when: "end", title: `Night at ${where}`, detail: cityOf(place) });
  }
  if (dates.includes(checkOut)) {
    out.push({ id: `${id}-out`, kind: "checkout", date: checkOut, when: "start", title: `Check out: ${where}`, detail: cityOf(place) });
  }
  return out;
}

/** "Booked · Confirmation SKY4R7" */
function bookedDetail(item: PinnedItem, ...more: (string | null | undefined)[]): string {
  const number = item.booking?.confirmationNumber;
  return [...more.filter(Boolean), "Booked", number ? `Confirmation ${number}` : null].filter(Boolean).join(" · ");
}

/** An imported flight on its day, at its booked times. */
function bookedFlightItem(item: PinnedItem): CalendarLogisticsItem {
  const flight = item.booking?.flight;
  const route = flight?.fromAirport && flight.toAirport ? `${flight.fromAirport} → ${flight.toAirport}` : null;
  return {
    id: `booking-${item.id}`,
    kind: "flight",
    date: item.date,
    when: minutes(item.startTime) >= LATE_FROM ? "end" : "start",
    time: item.startTime,
    endTime: item.booking?.endTime ?? item.endTime,
    title: route ? `Flight ${route}` : item.title,
    detail: bookedDetail(item, [flight?.airline, flight?.flightNumber].filter(Boolean).join(" ") || null),
  };
}

/** Imported hotels' check-in (at its time), nights and check-out (at its time), on the trip's dates. A date two of
 * them share keeps the one checked into first. */
function bookedStayItems(stays: PinnedItem[], dates: string[]): CalendarLogisticsItem[] {
  const out: CalendarLogisticsItem[] = [];
  const taken = new Set<string>();
  for (const item of [...stays].sort((a, b) => a.date.localeCompare(b.date))) {
    const booking = item.booking!;
    const checkOut = booking.endDate && booking.endDate > item.date ? booking.endDate : null;
    const nights = checkOut ? nightsBetween(item.date, checkOut, dates) : [item.date];
    const add = (entry: CalendarLogisticsItem) => {
      if (!dates.includes(entry.date) || taken.has(`${entry.date}-${entry.kind}`)) return;
      taken.add(`${entry.date}-${entry.kind}`);
      out.push(entry);
    };
    add({
      id: `booking-${item.id}-in`, kind: "checkin", date: item.date, when: "end", time: item.startTime,
      title: `Check in: ${item.title}`,
      detail: bookedDetail(item, checkOut ? `${nights.length} night${nights.length === 1 ? "" : "s"}` : null),
    });
    for (const d of nights) {
      if (d !== item.date) {
        add({ id: `booking-${item.id}-night-${d}`, kind: "night", date: d, when: "end", title: `Night at ${item.title}`,
              detail: "Booked" });
      }
    }
    if (checkOut) {
      add({ id: `booking-${item.id}-out`, kind: "checkout", date: checkOut, when: "start", time: booking.endTime ?? null,
            title: `Check out: ${item.title}`, detail: bookedDetail(item) });
    }
  }
  return out;
}

function nightsBetween(checkIn: string, checkOut: string, dates: string[]): string[] {
  return dates.filter((d) => d >= checkIn && d < checkOut);
}

/** Every flight, drive and night of the trip, by day (YYYY-MM-DD), in the order they happen within it. */
export function buildTripLogistics(input: LogisticsInputs): Map<string, CalendarLogisticsItem[]> {
  const { dates } = input;
  const items: CalendarLogisticsItem[] = [];
  const first = dates[0];
  const last = dates[dates.length - 1];
  if (!first || !last) return new Map();

  // Imported bookings: their flights, and the hotels in place of the suggested ones on the dates they cover.
  const bookedFlights = (input.pinnedItems ?? []).filter((i) => i.kind === "booking" && i.booking?.type === "flight");
  const bookedStays = (input.pinnedItems ?? []).filter((i) => i.kind === "booking" && i.booking?.type === "hotel");
  for (const item of bookedFlights) {
    if (!dates.includes(item.date)) continue;
    items.push(bookedFlightItem(item));
  }

  // The flight there (destination trips); the one back is added after the side trips' (below). A booked one is in
  // the imported flights already.
  const home = input.homeFlight ?? null;
  const homeBooked = home?.provider === "booking";
  if (input.tripType === "destination" && home && !homeBooked) {
    items.push(...flightItems("home", home, first, dates, `Flight to ${cityOf(input.destinationName)}`));
  }

  // The flights to the extra destinations.
  const side = input.sideTripFlights;
  if (input.tripType === "destination" && side?.mode === "flight") {
    for (const leg of side.legs) {
      const flight = input.sideLegPicks?.[leg.index] ?? leg.flight ?? null;
      const depart = dates.includes(leg.departDate) ? leg.departDate : null;
      if (flight && depart) {
        items.push(...flightItems(`leg${leg.index}`, flight, depart, dates, `Flight to ${cityOf(leg.destination)}`));
      } else if (depart) {
        items.push({ id: `leg${leg.index}-none`, kind: "flight", date: depart, when: "start",
                     title: `Flight ${cityOf(leg.origin)} → ${cityOf(leg.destination)}`, detail: "No flight found yet" });
      }
      if (leg.kind === "round_trip" && leg.returnDate && dates.includes(leg.returnDate)) {
        items.push(...returnItem(`leg${leg.index}-return`, leg.returnDate,
                              flight?.destinationAirport.iata || cityOf(leg.destination),
                              flight?.originAirport.iata || cityOf(leg.origin), flight));
      }
    }
  }

  // The flight home, after any flight back from the last extra destination on the same day (the day home holds both:
  // back to the main destination, then home from there).
  // A booked flight on the last day is the way home; a booked flight there is one way, so without one the way home
  // isn't booked yet.
  const bookedHome = bookedFlights.some((i) => i.date === last);
  if (input.tripType === "destination" && home && last !== first && !bookedHome) {
    const back = returnItem("home-return", last, home.destinationAirport.iata || cityOf(input.destinationName),
                            home.originAirport.iata || cityOf(input.originName), homeBooked ? null : home);
    items.push(...(homeBooked ? back.map((b) => ({ ...b, detail: "Not booked yet" })) : back));
  }

  // The long drives: a road trip's driving days, and a destination trip's driven side trips.
  for (const day of input.planDays ?? []) {
    if (day.kind !== "transit" || !dates.includes(day.date)) continue;
    const mins = day.driveMinutes ?? 0;
    if (mins <= 0) continue;
    const km = day.routeFromKm != null && day.routeToKm != null ? Math.max(0, day.routeToKm - day.routeFromKm) : null;
    const to = day.overnight || day.stopName;
    items.push({
      id: `drive-${day.date}`,
      kind: "drive",
      date: day.date,
      when: "start",
      title: to ? `Drive to ${cityOf(to)}` : "Driving day",
      detail: km != null && km > 0 ? `About ${Math.round(km * 0.621371).toLocaleString("en-US")} mi on the road` : null,
      durationText: formatDrive(mins),
    });
  }

  // Where each night is slept: a booked hotel's dates are its own, the suggested hotels' the rest.
  const booked = bookedStayItems(bookedStays, dates);
  const bookedDates = new Set(booked.map((i) => i.date));
  items.push(...booked);
  const suggestedFrom = items.length;
  if (input.hotelsEnabled !== false) {
    const stays = input.stays ?? [];
    if (stays.length > 0) {
      for (const st of stays) {
        const nightDates = st.dates?.length ? st.dates : nightsBetween(st.checkInDate, st.checkOutDate, dates);
        items.push(...stayItems(`stay-${st.checkInDate}-${st.kind}`, st.name, st.hotels.hotel ?? st.hotels.options[0] ?? null,
                                st.checkInDate, st.checkOutDate, nightDates, dates));
      }
    } else if (input.hotelOptions?.hasHotels && input.tripType === "destination") {
      const hotel = input.hotelOptions.hotel ?? input.hotelOptions.options[0] ?? null;
      items.push(...stayItems("stay-main", input.destinationName ?? "", hotel, first, last,
                              nightsBetween(first, last, dates), dates));
    }
  }

  // A suggested hotel's check-in, night or check-out on a date a booked hotel has is left out.
  for (let i = items.length - 1; i >= suggestedFrom; i--) {
    const item = items[i];
    if ((item.kind === "checkin" || item.kind === "night" || item.kind === "checkout") && bookedDates.has(item.date)) {
      items.splice(i, 1);
    }
  }

  const byDay = new Map<string, CalendarLogisticsItem[]>();
  for (const item of items) {
    const list = byDay.get(item.date) ?? [];
    list.push(item);
    byDay.set(item.date, list);
  }
  // Placed around the day's planned visits by their times, so the day reads in the order it happens.
  const visitStarts = new Map<string, string[]>();
  for (const day of input.planDays ?? []) {
    visitStarts.set(day.date?.slice(0, 10), (day.activities ?? []).map((a) => a.startTime));
  }
  for (const [date, list] of byDay) {
    byDay.set(date, placeAroundVisits(list, visitStarts.get(date) ?? []));
  }
  return byDay;
}

// Within a day: the morning first (check out, drives and flights by time), then the evening (flights by time,
// then the night's hotel).
const RANK: Record<LogisticsKind, number> = { checkout: 0, drive: 1, flight: 2, checkin: 3, night: 4 };

function inDayOrder(a: CalendarLogisticsItem, b: CalendarLogisticsItem): number {
  if (a.when !== b.when) return a.when === "start" ? -1 : 1;
  if (a.time && b.time && minutes(a.time) !== minutes(b.time)) return minutes(a.time) - minutes(b.time);
  return RANK[a.kind] - RANK[b.kind];
}

/**
 * A day's flights, drives and hotel entries placed around its visits (their "HH:MM" start times): anything with a
 * time before the first visit starts goes before the visits, anything at or after it goes after them. So an evening
 * flight that lands before a late visit shows above that visit, not below it. Items without a time keep their place,
 * and a day without timed visits keeps the usual morning/evening split.
 */
export function placeAroundVisits(
  items: CalendarLogisticsItem[],
  visitStarts: (string | null | undefined)[]
): CalendarLogisticsItem[] {
  const starts = visitStarts.filter((t): t is string => Boolean(t && /^\d{1,2}:\d{2}/.test(t))).map(minutes);
  const firstVisit = starts.length > 0 ? Math.min(...starts) : null;
  const placed = items.map((item) =>
    firstVisit != null && item.time
      ? { ...item, when: (minutes(item.time) < firstVisit ? "start" : "end") as CalendarLogisticsItem["when"] }
      : item
  );
  return placed.sort(inDayOrder);
}

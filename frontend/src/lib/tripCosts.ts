import type { BudgetSummary, FlightRouteResult, HotelOption } from "@/lib/api";

/** One place the trip sleeps, with the hotel chosen there (the traveler's pick, else the suggested one). */
export interface StayCost {
  name: string;
  checkInDate: string;
  nights: number;
  hotel: HotelOption | null;
}

/** A destination trip's way to its extra destinations: the flight chosen for each leg, or driven. */
export interface SideTripsCost {
  mode: "flight" | "road";
  legs: { label: string; flight: FlightRouteResult | null }[];
}

export interface TripCostInputs {
  summary: BudgetSummary;
  /** The flight home and back, when one with a real fare is chosen. */
  homeFlight?: FlightRouteResult | null;
  sideTrips?: SideTripsCost | null;
  /** Every stay, on trips that sleep in more than one place. */
  stays?: StayCost[] | null;
  /** The one hotel of a single-destination trip (its price covers the whole stay). */
  hotel?: HotelOption | null;
}

export interface TripCosts {
  /** Getting there and back: the real fare, else the plan's estimate. */
  homeUsd: number;
  homeIsFare: boolean;
  /** Reaching the extra destinations: real fares for the legs that have one, the estimate for the rest. */
  sideTripsUsd: number;
  sideLegsWithFare: number;
  sideLegs: number;
  transportUsd: number;
  /** Each traveler's share of the places to stay: every room's price over the travelers (a hotel's price is for
   * one room). Nights without a hotel price are at the plan's estimate, when it has one. */
  lodgingUsd: number;
  /** One room for the stays priced, and every room. */
  roomStayUsd: number;
  lodgingGroupUsd: number;
  travelers: number;
  rooms: number;
  /** Stays with a hotel price, and the nights of those without (estimated in lodgingUsd when there's an estimate). */
  staysPriced: number;
  unpricedNights: number;
}

export function fareOf(flight?: FlightRouteResult | null): number | null {
  if (!flight || !flight.isLive || (flight.provider !== "ignav" && flight.provider !== "duffel")) return null;
  return flight.priceUsd != null && flight.priceUsd > 0 ? flight.priceUsd : null;
}

function priceOf(hotel?: HotelOption | null): number | null {
  return hotel && hotel.totalPriceUsd != null && hotel.totalPriceUsd > 0 ? hotel.totalPriceUsd : null;
}

/** Who's going and how many rooms they share, from the plan's budget (the backend counts the trip's members and
 * rooms): at least one of each, and no more rooms than people. */
export function roomsOf(summary: BudgetSummary): { travelers: number; rooms: number } {
  const travelers = Math.max(1, summary.travelers ?? 1);
  return { travelers, rooms: Math.max(1, Math.min(summary.rooms ?? 1, travelers)) };
}

/**
 * The trip's flights and hotels as the traveler has them now: every leg's flight and every stay's hotel, real
 * fares and prices where there are some and the plan's estimates where not. Fares are per traveler; a hotel's price
 * is for one room, so each traveler pays the rooms over the travelers (backend: budget/lodging.py, same rule). The
 * plan's transport covers the flight home and the side trips together; `transport.sideTripsUsd` is the side trips'
 * share (0 on plans made before it was kept, whose estimate can't be split), and `sideTripsEstimateUsd` their
 * distance estimate when real fares already replaced some of it.
 */
export function tripCosts({ summary, homeFlight, sideTrips, stays, hotel }: TripCostInputs): TripCosts {
  const sideNow = Math.max(0, summary.transport.sideTripsUsd ?? 0);
  const sideEstimate = Math.max(0, summary.transport.sideTripsEstimateUsd ?? sideNow);
  const homeFare = fareOf(homeFlight);
  const homeUsd = homeFare ?? Math.max(0, summary.transport.usd - sideNow);

  let sideTripsUsd = sideNow;
  let sideLegsWithFare = 0;
  const legs = sideTrips?.mode === "flight" ? sideTrips.legs : [];
  if (legs.length > 0) {
    const fares = legs.map((leg) => fareOf(leg.flight));
    sideLegsWithFare = fares.filter((f) => f != null).length;
    if (sideLegsWithFare > 0) {
      const withoutFare = legs.length - sideLegsWithFare;
      sideTripsUsd =
        fares.reduce<number>((sum, f) => sum + (f ?? 0), 0) + (sideEstimate * withoutFare) / legs.length;
    }
  }

  let roomStayUsd = 0;
  let staysPriced = 0;
  let unpricedNights = 0;
  if (stays && stays.length > 0) {
    for (const stay of stays) {
      const price = priceOf(stay.hotel);
      if (price != null) {
        roomStayUsd += price;
        staysPriced += 1;
      } else {
        unpricedNights += stay.nights;
      }
    }
    // Nights without a hotel yet, at the plan's estimate for a room there (only alongside priced stays: with none
    // priced the tracker counts the plan's whole estimate instead).
    if (staysPriced > 0 && unpricedNights > 0) roomStayUsd += unpricedNights * (summary.lodgingPerNightUsd ?? 0);
  } else {
    const price = priceOf(hotel);
    if (price != null) {
      roomStayUsd = price;
      staysPriced = 1;
    }
  }
  const { travelers, rooms } = roomsOf(summary);
  const lodgingGroupUsd = roomStayUsd * rooms;

  return {
    homeUsd,
    homeIsFare: homeFare != null,
    sideTripsUsd,
    sideLegsWithFare,
    sideLegs: sideTrips?.legs.length ?? 0,
    transportUsd: homeUsd + sideTripsUsd,
    lodgingUsd: lodgingGroupUsd / travelers,
    roomStayUsd,
    lodgingGroupUsd,
    travelers,
    rooms,
    staysPriced,
    unpricedNights,
  };
}

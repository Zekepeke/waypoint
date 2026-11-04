/** Shared builders for the acceptance suite: a live flight, a priced hotel, a plan's budget summary. */
import type { BudgetSummary, FlightRouteResult, HotelOption } from "@/lib/api";

const ORD = { iata: "ORD", name: "O'Hare", latitude: 41.97, longitude: -87.9 };
const LAX = { iata: "LAX", name: "LAX", latitude: 33.94, longitude: -118.4 };

export function flight(
  airline: string,
  priceUsd: number,
  opts: { preferred?: boolean | null; departingAt?: string; arrivingAt?: string; number?: string } = {}
): FlightRouteResult {
  const number = opts.number ?? `${airline.slice(0, 2).toUpperCase()}${Math.round(priceUsd)}`;
  return {
    id: number,
    originAirport: ORD,
    destinationAirport: LAX,
    airline,
    flightNumber: number,
    priceUsd,
    priceFormatted: `$${priceUsd}`,
    durationText: "4h 35m",
    stops: 0,
    waypoints: [],
    isLive: true,
    provider: "ignav",
    preferred: opts.preferred,
    segments: [
      {
        origin: ORD,
        destination: LAX,
        airline,
        flightNumber: number,
        departingAt: opts.departingAt ?? "2026-12-04T08:05:00",
        arrivingAt: opts.arrivingAt ?? "2026-12-04T10:40:00",
        duration: "4h 35m",
      },
    ],
  } as FlightRouteResult;
}

export function hotel(name: string, totalPriceUsd: number): HotelOption {
  return {
    id: name,
    name,
    propertyType: "hotel",
    tier: "recommended",
    pricePerNightUsd: totalPriceUsd,
    totalPriceUsd,
    currency: "USD",
    provider: "osm_benchmark",
  } as unknown as HotelOption;
}

export function budget(transportUsd: number, sideTripsUsd = 0): BudgetSummary {
  return {
    status: "no_budget",
    totalUsd: transportUsd,
    transport: { kind: "flight", usd: transportUsd, note: "estimated from the distance", sideTripsUsd },
    activitiesUsd: 0,
    mealsUsd: 0,
    localTransitUsd: 0,
    fitted: false,
    days: [],
    lodgingIncluded: false,
    message: "",
  } as BudgetSummary;
}

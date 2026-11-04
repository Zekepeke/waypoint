import { describe, expect, it } from "vitest";

import type { BudgetSummary, FlightRouteResult, HotelOption } from "@/lib/api";
import { tripCosts } from "@/lib/tripCosts";

function summary(transportUsd: number, sideTripsUsd?: number): BudgetSummary {
  return {
    status: "no_budget", totalUsd: transportUsd, activitiesUsd: 0, mealsUsd: 0, localTransitUsd: 0,
    transport: { kind: "flight", usd: transportUsd, note: "estimate", sideTripsUsd },
  } as unknown as BudgetSummary;
}

function flight(priceUsd: number): FlightRouteResult {
  return { airline: "Delta", flightNumber: "DL1", priceUsd, isLive: true, provider: "ignav" } as unknown as FlightRouteResult;
}

function hotel(totalPriceUsd: number): HotelOption {
  return { id: `h${totalPriceUsd}`, name: `Hotel ${totalPriceUsd}`, totalPriceUsd } as unknown as HotelOption;
}

describe("tripCosts", () => {
  it("counts every stay's hotel, not just one", () => {
    const costs = tripCosts({
      summary: summary(300),
      stays: [
        { name: "Paris", checkInDate: "2026-06-01", nights: 3, hotel: hotel(600) },
        { name: "Nice", checkInDate: "2026-06-04", nights: 2, hotel: hotel(300) },
        { name: "En route", checkInDate: "2026-06-06", nights: 1, hotel: null },
      ],
    });
    expect(costs.lodgingUsd).toBe(900);
    expect(costs.staysPriced).toBe(2);
    expect(costs.unpricedNights).toBe(1);
  });

  it("keeps the side trips when the flight home has a real fare", () => {
    const costs = tripCosts({ summary: summary(900, 250), homeFlight: flight(700) });
    expect(costs.homeUsd).toBe(700);
    expect(costs.sideTripsUsd).toBe(250);
    expect(costs.transportUsd).toBe(950);
  });

  it("uses each side-trip leg's real fare, and the estimate's share for a leg without one", () => {
    const costs = tripCosts({
      summary: summary(900, 300),
      sideTrips: { mode: "flight", legs: [{ label: "A → B", flight: flight(120) }, { label: "B → A", flight: null }] },
    });
    expect(costs.homeUsd).toBe(600);
    expect(costs.sideTripsUsd).toBe(270); // 120 + half of 300
    expect(costs.sideLegsWithFare).toBe(1);
  });

  it("uses the single destination's hotel when the trip sleeps in one place", () => {
    expect(tripCosts({ summary: summary(400), hotel: hotel(800) }).lodgingUsd).toBe(800);
  });
});

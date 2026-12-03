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
  it("splits a room's price among the people sharing it", () => {
    // 3 travelers in 2 rooms: the $600 hotel is per room, so the group pays $1,200 and each traveler $400.
    const costs = tripCosts({ summary: { ...summary(300), travelers: 3, rooms: 2 }, hotel: hotel(600) });
    expect(costs.roomStayUsd).toBe(600);
    expect(costs.lodgingGroupUsd).toBe(1200);
    expect(costs.lodgingUsd).toBe(400);
  });

  it("prices nights without a hotel at the plan's estimate alongside the ones that have one", () => {
    const costs = tripCosts({
      summary: { ...summary(300), lodgingPerNightUsd: 80 },
      stays: [
        { name: "Paris", checkInDate: "2026-06-01", nights: 3, hotel: hotel(600) },
        { name: "En route", checkInDate: "2026-06-04", nights: 2, hotel: null },
      ],
    });
    expect(costs.lodgingUsd).toBe(600 + 2 * 80);
  });

  it("prices real side-trip fares against the estimate the plan kept", () => {
    // The plan already has one leg's fare in ($180 of its $300 side trips); the estimate was $400 for both legs.
    const s = { ...summary(1000, 300), transport: { kind: "flight", usd: 1000, note: "", sideTripsUsd: 300, sideTripsEstimateUsd: 400 } };
    const costs = tripCosts({
      summary: s as BudgetSummary,
      sideTrips: { mode: "flight", legs: [{ label: "A", flight: flight(150) }, { label: "B", flight: null }] },
    });
    expect(costs.sideTripsUsd).toBe(150 + 200);
    expect(costs.homeUsd).toBe(700);
  });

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

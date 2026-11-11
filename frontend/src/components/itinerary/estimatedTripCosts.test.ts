import { describe, expect, it } from "vitest";

import { liveTripBudget } from "@/components/itinerary/BudgetTracker";
import type { BudgetSummary, HotelOption } from "@/lib/api";

const NO_TRAVEL: BudgetSummary = {
  status: "no_budget",
  totalUsd: 300,
  transport: { kind: "none", usd: 0, note: "Travel suggestions disabled for this trip." },
  activitiesUsd: 200,
  mealsUsd: 100,
  localTransitUsd: 0,
  fitted: false,
  days: [],
  lodgingIncluded: false,
  message: "",
  transportEstimate: { kind: "flight", usd: 950, note: "Round-trip economy flight, about 7,000 km each way" },
  lodgingPerNightUsd: 165,
  lodgingEstimateUsd: 660,
};
const visits = [{ estimatedCostUsd: 200, isMeal: false }, { estimatedCostUsd: 100, isMeal: true }];

describe("a trip's cost when it leaves out travel or hotels", () => {
  it("counts the flight and hotels at their estimates, for every trip by default", () => {
    const { live, estimated } = liveTripBudget({ summary: NO_TRAVEL, visits });
    expect(estimated).toEqual({ transport: true, lodging: true });
    expect(live.transportUsd).toBe(950);
    expect(live.lodgingUsd).toBe(660);
    expect(live.totalUsd).toBe(300 + 950 + 660);
  });

  it("can leave the estimates out when asked", () => {
    const { live, estimated } = liveTripBudget({ summary: NO_TRAVEL, visits, estimateMissing: false });
    expect(estimated).toEqual({ transport: false, lodging: false });
    expect(live.totalUsd).toBe(300);
  });

  it("uses the trip's own flight when it suggests travel (no estimate is sent then)", () => {
    const withTravel = { ...NO_TRAVEL, transport: { kind: "flight" as const, usd: 700, note: "" }, transportEstimate: null };
    const { live, estimated } = liveTripBudget({ summary: withTravel, visits });
    expect(estimated.transport).toBe(false);
    expect(live.transportUsd).toBe(700);
  });

  it("uses a chosen hotel's price over the estimate", () => {
    const hotel = { id: "hotel-1", name: "Hotel", pricePerNightUsd: 200, totalPriceUsd: 800, tier: "recommended" } as HotelOption;
    const { live, estimated } = liveTripBudget({ summary: NO_TRAVEL, visits, hotel });
    expect(estimated.lodging).toBe(false);
    expect(live.lodgingUsd).toBe(800);
  });
});

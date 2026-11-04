/**
 * Acceptance: suggested flights and the cost tracker.
 * - a flight not on a preferred airline says so and offers the swap;
 * - the cost tracker counts the flight home, every side-trip flight and every stay's hotel.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import BudgetTracker from "@/components/itinerary/BudgetTracker";
import { PreferredAirlineNotice } from "@/components/planning/PlanningMapArea";
import { tripCosts } from "@/lib/tripCosts";

import { budget, flight, hotel } from "./fixtures";

vi.mock("next/dynamic", () => ({ default: () => () => <div data-testid="map" /> }));
vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null } }));

describe("a flight not on a preferred airline", () => {
  it("points to the preferred one found and swaps to it", () => {
    const onSwap = vi.fn();
    const shown = flight("Spirit Airlines", 180, { preferred: false });
    render(<PreferredAirlineNotice flight={shown} options={[shown, flight("Delta Air Lines", 240, { preferred: true })]}
                                   onSwap={onSwap} />);
    expect(screen.getByRole("status")).toHaveTextContent("Spirit Airlines isn't one of your preferred airlines");
    expect(screen.getByRole("status")).toHaveTextContent("A Delta Air Lines flight is available");
    fireEvent.click(screen.getByRole("button", { name: "Swap" }));
    expect(onSwap).toHaveBeenCalled();
  });

  it("says when no flight on a preferred airline was found, and still lets the options be seen", () => {
    const shown = flight("Spirit Airlines", 180, { preferred: false });
    render(<PreferredAirlineNotice flight={shown} options={[shown]} onSwap={() => {}} />);
    expect(screen.getByRole("status")).toHaveTextContent("No flights on your preferred airlines were found");
    expect(screen.getByRole("button", { name: "See options" })).toBeInTheDocument();
  });

  it("says nothing when the flight is on a preferred airline, or none is preferred", () => {
    const { container, rerender } = render(
      <PreferredAirlineNotice flight={flight("Delta Air Lines", 240, { preferred: true })} options={[]} />
    );
    expect(container).toBeEmptyDOMElement();
    rerender(<PreferredAirlineNotice flight={flight("Delta Air Lines", 240, { preferred: null })} options={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("the cost tracker", () => {
  const stays = [
    { name: "Los Angeles, CA", checkInDate: "2026-12-04", nights: 3, hotel: hotel("Downtown Inn", 600) },
    { name: "San Diego, CA", checkInDate: "2026-12-07", nights: 2, hotel: hotel("Harbor Hotel", 400) },
  ];
  const sideTrips = {
    mode: "flight" as const,
    legs: [{ label: "Los Angeles → San Diego", flight: flight("Alaska Airlines", 120) }],
  };

  it("adds up the flight home, each side-trip flight and every stay", () => {
    const costs = tripCosts({ summary: budget(900, 250), homeFlight: flight("Delta Air Lines", 500), sideTrips, stays });
    expect(costs.homeUsd).toBe(500);
    expect(costs.sideTripsUsd).toBe(120);
    expect(costs.lodgingUsd).toBe(1000);
    expect(costs.transportUsd).toBe(620);
  });

  it("shows plane and hotel costs in the total, with a line for each stay and side-trip flight", () => {
    render(
      <BudgetTracker summary={budget(900, 250)} visits={[]} flight={flight("Delta Air Lines", 500)} stays={stays}
                     sideTrips={sideTrips} />
    );
    const tracker = screen.getByRole("region", { name: "Trip budget" });
    expect(within(tracker).getByText("Lodging")).toBeInTheDocument();
    expect(within(tracker).getByText("Flights to extra destinations")).toBeInTheDocument();
    expect(within(tracker).getByText("$1,000")).toBeInTheDocument(); // both stays
    expect(within(tracker).getByText("Harbor Hotel", { exact: false })).toBeInTheDocument();
    expect(within(tracker).getByText("$1,620")).toBeInTheDocument(); // $500 + $120 + $1,000
  });
});

describe("the collapsed budget figure", () => {
  it("is the full cost the tracker counts, not the plan's own total without hotels", async () => {
    const { liveTripBudget } = await import("@/components/itinerary/BudgetTracker");
    const { default: PlanningHeader } = await import("@/components/planning/PlanningHeader");
    const summary = budget(900, 250);
    const stays = [{ name: "Los Angeles, CA", checkInDate: "2026-12-04", nights: 3, hotel: hotel("Downtown Inn", 600) }];
    const { live } = liveTripBudget({ summary, visits: [], homeFlight: flight("Delta Air Lines", 500), stays });
    expect(live.totalUsd).toBe(500 + 250 + 600); // the real fare home, the side trips' estimate, the hotel
    render(<PlanningHeader stopCount={2} onShare={() => {}} budgetSummary={summary} totalUsd={live.totalUsd}
                           onOpenBudget={() => {}} />);
    const pill = screen.getByRole("button", { name: "View budget breakdown" });
    expect(pill).toHaveTextContent("$1,350");
    expect(pill).not.toHaveTextContent("$900");
  });
});

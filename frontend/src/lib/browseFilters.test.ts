import { describe, expect, it } from "vitest";

import type { BrowseTrip } from "@/lib/api";
import { NO_FILTERS, matchesBrowseFilters, stylesInUse, tripRegions } from "@/lib/browseFilters";

function listed(destinationSummary: string, overrides: Partial<BrowseTrip> = {}): BrowseTrip {
  return {
    id: destinationSummary,
    name: "Trip",
    tripType: "destination",
    startDate: "2026-06-01",
    endDate: "2026-06-03",
    destinationSummary,
    pace: "moderate",
    styles: ["food"],
    updatedAt: "2026-05-01T00:00:00Z",
    ...overrides,
  };
}

describe("tripRegions", () => {
  it.each([
    // Summaries as they're stored on listed trips.
    ["Palermo, SIC, Italy → Milan, LOM, Italy", ["europe"]],
    ["San Diego, CA, United States of America → Seattle, WA, United States of America", ["north-america"]],
    ["Chicago, Illinois", ["north-america"]],
    ["Kyoto, Japan", ["asia"]],
    ["Cancún, ROO, Mexico", ["north-america"]],
    ["Bangkok, Thailand", ["asia"]],
    ["Glasgow, Scotland, United Kingdom", ["europe"]],
    ["Paris, France → Berlin, Germany", ["europe"]],
    ["Austin, TX", ["north-america"]],
    ["Cusco, Peru", ["latin-america"]],
    ["Sydney, Australia", ["oceania"]],
    ["Marrakesh, Morocco", ["africa-middle-east"]],
    ["Florence → Naples", []],
  ])("%s", (summary, regions) => {
    expect([...tripRegions(listed(summary))].sort()).toEqual(regions);
  });
});

describe("matchesBrowseFilters", () => {
  const lisbon = listed("Lisbon, Portugal", { styles: ["food", "museums"], budgetBand: "moderate" });

  it("lets everything through with no filters", () => {
    expect(matchesBrowseFilters(lisbon, NO_FILTERS)).toBe(true);
  });

  it("keeps trips in the region, with any chosen style, in the budget band", () => {
    expect(matchesBrowseFilters(lisbon, { ...NO_FILTERS, region: "europe" })).toBe(true);
    expect(matchesBrowseFilters(lisbon, { ...NO_FILTERS, region: "asia" })).toBe(false);
    expect(matchesBrowseFilters(lisbon, { ...NO_FILTERS, styles: ["nature", "museums"] })).toBe(true);
    expect(matchesBrowseFilters(lisbon, { ...NO_FILTERS, styles: ["nature"] })).toBe(false);
    expect(matchesBrowseFilters(lisbon, { ...NO_FILTERS, budget: "moderate" })).toBe(true);
    expect(matchesBrowseFilters(lisbon, { ...NO_FILTERS, budget: "budget" })).toBe(false);
  });

  it("shows a trip with no budget only under any budget", () => {
    expect(matchesBrowseFilters(listed("Lisbon, Portugal"), { ...NO_FILTERS, budget: "premium" })).toBe(false);
  });
});

it("offers the styles listed trips use, most common first", () => {
  expect(stylesInUse([listed("a", { styles: ["food", "nature"] }), listed("b", { styles: ["nature"] })])).toEqual([
    "nature",
    "food",
  ]);
});

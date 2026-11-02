import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import DayAccommodationBar from "@/components/planning/DayAccommodationBar";
import type { HotelOption } from "@/lib/api";

const hotel: HotelOption = {
  id: "h1", name: "Desert Inn", pricePerNightUsd: 90, totalPriceUsd: 90, tier: "recommended", provider: "osm_benchmark",
  priceFormatted: "$90",
};

const bar = (props: Partial<React.ComponentProps<typeof DayAccommodationBar>> = {}) =>
  render(<DayAccommodationBar dayNumber={2} totalDays={5} dayTitle="Day 2" dayDate="Nov 3" {...props} />);

describe("a day's hotel bar", () => {
  it("says hotels cannot be located, and offers no search, when the lookup found no lodging for the night", () => {
    bar({ unavailable: true });
    expect(screen.getByText("Hotels cannot be located currently")).toBeInTheDocument();
    expect(screen.queryByText(/Find hotels/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Add hotel for Night/)).not.toBeInTheDocument();
  });

  it("still invites a search while the lookup has not finished", () => {
    bar({ unavailable: false });
    expect(screen.queryByText("Hotels cannot be located currently")).not.toBeInTheDocument();
    expect(screen.getByText("Add hotel for Night 2")).toBeInTheDocument();
  });

  it("shows the hotel, not the message, when there is one", () => {
    bar({ unavailable: true, hotel });
    expect(screen.getByText("Desert Inn")).toBeInTheDocument();
    expect(screen.queryByText("Hotels cannot be located currently")).not.toBeInTheDocument();
  });

  it("does not claim the last day, which has no night, is missing a hotel", () => {
    bar({ dayNumber: 5, totalDays: 5, unavailable: true });
    expect(screen.queryByText("Hotels cannot be located currently")).not.toBeInTheDocument();
    expect(screen.getByText("Check-out / Departure Day")).toBeInTheDocument();
  });
});

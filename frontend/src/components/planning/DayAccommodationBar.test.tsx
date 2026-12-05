import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import DayAccommodationBar from "@/components/planning/DayAccommodationBar";
import type { HotelOption, HotelSearchResponse } from "@/lib/api";

const hotel = (id: string, name: string, tier = "recommended", price = 180): HotelOption =>
  ({ id, name, tier, pricePerNightUsd: price, totalPriceUsd: price * 2, provider: "osm_benchmark",
     bookingUrl: "https://example.com/book" }) as unknown as HotelOption;
const inn = hotel("h1", "Downtown Inn");
const harbor = hotel("h2", "Harbor Hotel", "luxury", 320);
const response = { hasHotels: true, hotel: inn, options: [inn, harbor], nights: 2, checkInDate: "2026-12-04",
                   checkOutDate: "2026-12-06", budgetOptions: [], recommendedOptions: [inn], luxuryOptions: [harbor] } as unknown as HotelSearchResponse;

describe("a day's hotel in the itinerary", () => {
  it("prompts whoever plans the trip to find a hotel, and nobody who can only look at it", () => {
    const { rerender, container } = render(<DayAccommodationBar dayNumber={1} totalDays={3} />);
    expect(screen.getByRole("button", { name: /Add hotel for Night 1/ })).toBeInTheDocument();
    rerender(<DayAccommodationBar dayNumber={1} totalDays={3} readOnly />);
    expect(container).toBeEmptyDOMElement();
    rerender(<DayAccommodationBar dayNumber={1} totalDays={3} hotelResponse={response} readOnly />);
    expect(screen.getByRole("button", { name: /Downtown Inn/ })).toBeInTheDocument();  // the hotel it has still shows
  });

  it("shows as a row with its night and price, and opens the hotel card", () => {
    render(<DayAccommodationBar dayNumber={1} totalDays={3} hotelResponse={response} />);
    const row = screen.getByRole("button", { name: /Downtown Inn/ });
    expect(row).toHaveTextContent("Night 1");
    expect(row).toHaveTextContent("$180/nt");
    fireEvent.click(row);
    expect(screen.getByText("Check-in")).toBeInTheDocument();
    expect(screen.getByText("2 nights")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Rates/ })).toHaveAttribute("href", "https://example.com/book");
  });

  it("swaps to another stay from the card's list", () => {
    const onHotelSelect = vi.fn();
    render(<DayAccommodationBar dayNumber={1} totalDays={3} hotelResponse={response} onHotelSelect={onHotelSelect} />);
    fireEvent.click(screen.getByRole("button", { name: /Downtown Inn/ }));
    fireEvent.click(screen.getByRole("button", { name: /Swap Hotel/ }));
    fireEvent.click(screen.getByRole("button", { name: "luxury" }));  // filtered to luxury stays
    fireEvent.click(screen.getByRole("button", { name: "Choose Harbor Hotel" }));
    expect(onHotelSelect).toHaveBeenCalledWith(harbor);
  });
});

const desertInn: HotelOption = {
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
    bar({ unavailable: true, hotel: desertInn });
    expect(screen.getByText("Desert Inn")).toBeInTheDocument();
    expect(screen.queryByText("Hotels cannot be located currently")).not.toBeInTheDocument();
  });

  it("does not claim the last day, which has no night, is missing a hotel", () => {
    bar({ dayNumber: 5, totalDays: 5, unavailable: true });
    expect(screen.queryByText("Hotels cannot be located currently")).not.toBeInTheDocument();
    expect(screen.getByText("Check-out / Departure Day")).toBeInTheDocument();
  });
});

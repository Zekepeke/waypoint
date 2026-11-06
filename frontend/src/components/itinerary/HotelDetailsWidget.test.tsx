import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import HotelDetailsWidget from "@/components/itinerary/HotelDetailsWidget";
import { getTripHotels, selectTripHotel, type HotelOption, type HotelSearchResponse } from "@/lib/api";

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null } }));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  getTripHotels: vi.fn(),
  selectTripHotel: vi.fn(),
}));

const hotel = (id: string, name: string): HotelOption =>
  ({ id, name, tier: "recommended", pricePerNightUsd: 180, totalPriceUsd: 720 }) as unknown as HotelOption;
const inn = hotel("h1", "Downtown Inn");
const response = { hasHotels: true, hotel: inn, options: [inn, hotel("h2", "Harbor Hotel")], nights: 4,
                   recommendedOptions: [inn] } as unknown as HotelSearchResponse;

describe("the hotel card", () => {
  beforeEach(() => {
    vi.mocked(selectTripHotel).mockReset().mockResolvedValue(response);
    vi.mocked(getTripHotels).mockReset().mockResolvedValue(response);
  });

  it("has no button inside another: the hotel's row opens its card, which holds Swap and the stays to swap to", () => {
    const { container } = render(<HotelDetailsWidget tripId="t1" hotelResponse={response} defaultExpanded={false} />);
    expect(container.querySelector("button button")).toBeNull();
    const row = screen.getByRole("button", { name: /Downtown Inn/ });
    expect(row).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(row);
    expect(row).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByRole("button", { name: /Swap Hotel/ }));
    expect(screen.getByRole("button", { name: "Choose Harbor Hotel" })).toBeInTheDocument();
    expect(screen.getByText("Chosen")).toBeInTheDocument();  // Downtown Inn, the stay now
    expect(container.querySelector("button button")).toBeNull();
  });

  it("leaves saving a pick to the page when it handles picks: one save, not two racing for the trip's version", () => {
    const onHotelSelect = vi.fn();
    render(<HotelDetailsWidget tripId="t1" hotelResponse={response} onHotelSelect={onHotelSelect} />);
    fireEvent.click(screen.getByRole("button", { name: /Swap Hotel/ }));
    fireEvent.click(screen.getByRole("button", { name: "Choose Harbor Hotel" }));
    expect(onHotelSelect).toHaveBeenCalledTimes(1);
    expect(onHotelSelect.mock.calls[0][0].name).toBe("Harbor Hotel");
    expect(selectTripHotel).not.toHaveBeenCalled();
  });

  it("saves a pick itself as the trip's hotel when nothing above it handles picks", () => {
    render(<HotelDetailsWidget tripId="t1" hotelResponse={response} />);
    fireEvent.click(screen.getByRole("button", { name: /Swap Hotel/ }));
    fireEvent.click(screen.getByRole("button", { name: "Choose Harbor Hotel" }));
    expect(selectTripHotel).toHaveBeenCalledWith("t1", { optionIndex: 1, hotelId: "h2" });
  });

  it("never reports the hotel it loads as one the traveler picked", async () => {
    const onHotelSelect = vi.fn();
    render(<HotelDetailsWidget tripId="t1" onHotelSelect={onHotelSelect} />);
    expect((await screen.findAllByText("Downtown Inn")).length).toBeGreaterThan(0);
    expect(onHotelSelect).not.toHaveBeenCalled();
    expect(selectTripHotel).not.toHaveBeenCalled();
  });
});

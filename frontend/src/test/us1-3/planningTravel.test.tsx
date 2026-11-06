/**
 * The planning page's flight and hotels:
 * - US2 AC3: a suggested flight and suggested hotels are shown for the trip;
 * - US2 AC4: clicking the flight or a hotel shows the options to swap to, and picking one swaps it.
 * (US2 AC4's flights to the additional destinations, and saving every pick, are in backend test_flights_and_hotels.py.)
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import HotelDetailsWidget from "@/components/itinerary/HotelDetailsWidget";
import DayAccommodationBar from "@/components/planning/DayAccommodationBar";
import PlanningMapArea from "@/components/planning/PlanningMapArea";
import type { FlightRouteResponse, HotelOption, HotelSearchResponse } from "@/lib/api";
import { flight } from "@/test/acceptance/fixtures";

vi.mock("next/dynamic", () => ({ default: () => () => <div data-testid="map" /> }));
vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null } }));

const delta = flight("Delta Air Lines", 500, { number: "DL100" });
const united = flight("United Airlines", 540, { number: "UA200" });
const flights: FlightRouteResponse = { hasFlight: true, flight: delta, options: [delta, united], provider: "ignav" };

const hotel = (id: string, name: string, tier: string, price: number): HotelOption =>
  ({ id, name, tier, pricePerNightUsd: price, totalPriceUsd: price * 4, provider: "osm_benchmark" }) as unknown as HotelOption;
const inn = hotel("h1", "Downtown Inn", "recommended", 180);
const hostel = hotel("h2", "Harbor Hostel", "budget", 60);
const hotels = { hasHotels: true, hotel: inn, options: [inn, hostel], nights: 4, budgetOptions: [hostel],
                 recommendedOptions: [inn], luxuryOptions: [] } as unknown as HotelSearchResponse;

function map(onFlightSelect = vi.fn()) {
  render(
    <PlanningMapArea
      locations={[]}
      selectedLocation={null}
      onSelectLocation={() => {}}
      tripType="destination"
      startCityName="Chicago"
      destinationCityName="Los Angeles"
      flightResponse={flights}
      selectedFlight={delta}
      onFlightSelect={onFlightSelect}
    />,
  );
  return onFlightSelect;
}

describe("US2 AC3: the planning page shows a suggested flight and hotels", () => {
  it("the map shows the suggested flight with its route and price", () => {
    map();
    const trigger = screen.getByRole("button", { name: "Open flight details" });
    expect(trigger).toHaveTextContent("ORD → LAX");
    expect(trigger).toHaveTextContent("$500");
    fireEvent.click(trigger);
    expect(screen.getByText("Delta Air Lines")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Book/ })).toBeInTheDocument();
  });

  it("each day shows its suggested hotel, and the trip budget the trip's", () => {
    render(<DayAccommodationBar dayNumber={1} totalDays={5} hotelResponse={hotels} />);
    expect(screen.getByRole("button", { name: /Downtown Inn/ })).toHaveTextContent("$180/nt");
    render(<HotelDetailsWidget tripId="t1" hotelResponse={hotels} />);
    expect(screen.getAllByText("Downtown Inn").length).toBeGreaterThan(1);
  });
});

describe("US2 AC4: clicking a flight or hotel shows its swaps", () => {
  it("the flight lists the other flights found, and picking one swaps it", () => {
    const onFlightSelect = map();
    fireEvent.click(screen.getByRole("button", { name: "Open flight details" }));
    fireEvent.click(screen.getByRole("button", { name: /Swap Flight/ }));
    expect(screen.getByText("Select Flight")).toBeInTheDocument();
    fireEvent.click(screen.getByText("United Airlines"));
    expect(onFlightSelect).toHaveBeenCalledWith(expect.objectContaining({ flightNumber: "UA200" }));
  });

  it("a hotel lists the other stays, and picking one swaps it", () => {
    const onHotelSelect = vi.fn();
    render(<DayAccommodationBar dayNumber={1} totalDays={5} hotelResponse={hotels} onHotelSelect={onHotelSelect} />);
    fireEvent.click(screen.getByRole("button", { name: /Downtown Inn/ }));
    fireEvent.click(screen.getByRole("button", { name: /Swap Hotel/ }));
    fireEvent.click(screen.getByRole("button", { name: "Choose Harbor Hostel" }));
    expect(onHotelSelect).toHaveBeenCalledWith(hostel);
  });
});

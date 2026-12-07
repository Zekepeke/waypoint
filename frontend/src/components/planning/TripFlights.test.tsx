import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { LegFlightCard, MainFlightCard } from "@/components/planning/TripFlights";
import type { SideTripLeg } from "@/lib/api";
import type { FlightLegView } from "@/lib/flightLegs";
import { flight } from "@/test/acceptance/fixtures";

const leg = (from: string, to: string, kind: FlightLegView["kind"]): FlightLegView =>
  ({ id: `${from}>${to}`, from, to, kind, label: `Flight ${from} → ${to}` });

describe("a flight between the days of the itinerary", () => {
  const iberia = flight("Iberia", 120, { number: "IB10" });
  const vueling = flight("Vueling", 90, { number: "VY20" });
  const side = { index: 0, kind: "one_way", origin: "Madrid", destination: "Paris", departDate: "2026-06-04",
                 hasFlight: true, flight: iberia, options: [iberia, vueling] } as SideTripLeg;

  it("shows its route and price closed, and opens to swap its flight", async () => {
    const onPick = vi.fn();
    render(<LegFlightCard leg={leg("Madrid", "Paris", "between")} match={{ leg: side, reversed: false }} onPick={onPick} />);
    const row = screen.getByRole("button", { name: "Open Flight Madrid → Paris" });
    expect(row).toHaveTextContent("Madrid → Paris");
    expect(row).toHaveTextContent("$120");
    await userEvent.click(row);
    await userEvent.click(screen.getByRole("button", { name: /Swap Flight/ }));
    await userEvent.click(screen.getByRole("button", { name: /Vueling/ }));
    expect(onPick).toHaveBeenCalledWith(0, vueling);
  });

  it("highlights its path on the map when asked", async () => {
    const onShowOnMap = vi.fn();
    render(<LegFlightCard leg={leg("Madrid", "Paris", "between")} onPick={vi.fn()} onShowOnMap={onShowOnMap} />);
    await userEvent.click(screen.getByRole("button", { name: "Open Flight Madrid → Paris" }));
    expect(screen.getByText("No flight has been found for this leg yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show on the map" }));
    expect(onShowOnMap).toHaveBeenCalledTimes(1);
  });

  it("the flight home, after the last day, is on the trip's round-trip fare", async () => {
    render(<LegFlightCard leg={leg("Los Angeles", "Chicago", "back")} onPick={vi.fn()} homeFlight={iberia} />);
    await userEvent.click(screen.getByRole("button", { name: "Open Flight Los Angeles → Chicago" }));
    expect(screen.getByText(/round-trip/)).toHaveTextContent("back from LAX to ORD");
  });
});

describe("the flight there, to someone who can only look at the trip", () => {
  it("isn't shown when the trip has no flight: there's nothing to look at, and no flight to search for", () => {
    const { container } = render(
      <MainFlightCard tripType="destination" startCityName="Chicago" destinationCityName="Rome" startDate="2027-05-14" />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("offers a search to whoever can pick the flight", async () => {
    render(<MainFlightCard tripType="destination" startCityName="Chicago" destinationCityName="Rome"
                           startDate="2027-05-14" onFlightSelect={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Open flight details" }));
    expect(screen.getByRole("button", { name: "Search flight options" })).toBeInTheDocument();
  });

  it("shows the flight the trip has, without a way to change it", async () => {
    render(<MainFlightCard tripType="destination" startDate="2027-05-14" selectedFlight={flight("Iberia", 120)} />);
    await userEvent.click(screen.getByRole("button", { name: "Open flight details" }));
    expect(screen.getAllByText(/Iberia/).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: /Search flight options|Swap Flight/ })).not.toBeInTheDocument();
  });
});

describe("searching for the flight there again", () => {
  const open = () => userEvent.click(screen.getByRole("button", { name: "Open flight details" }));
  const noFlight = { hasFlight: false, fallbackReason: "No flights found" };

  it("runs the search, and the card shows the flight the trip now has", async () => {
    const found = flight("Avianca", 389, { number: "AV581" });
    const onSearchFlights = vi.fn().mockResolvedValue({ hasFlight: true, flight: found, options: [found] });
    const { rerender } = render(
      <MainFlightCard tripType="destination" startCityName="Chicago" destinationCityName="Guatemala City"
                      flightResponse={noFlight} onFlightSelect={vi.fn()} onSearchFlights={onSearchFlights} />,
    );
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Search flight options" }));
    expect(onSearchFlights).toHaveBeenCalledTimes(1);
    // The page saves what was found on the trip and hands it back.
    rerender(
      <MainFlightCard tripType="destination" startCityName="Chicago" destinationCityName="Guatemala City"
                      flightResponse={{ hasFlight: true, flight: found, options: [found] }} onFlightSelect={vi.fn()}
                      onSearchFlights={onSearchFlights} />,
    );
    expect(screen.getAllByText(/Avianca/).length).toBeGreaterThan(0);
  });

  it("says so when the search finds nothing", async () => {
    render(
      <MainFlightCard tripType="destination" startCityName="Chicago" destinationCityName="Guatemala City"
                      flightResponse={noFlight} onFlightSelect={vi.fn()}
                      onSearchFlights={vi.fn().mockResolvedValue(noFlight)} />,
    );
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Search flight options" }));
    expect(await screen.findByRole("status")).toHaveTextContent("No flights were found for this route.");
  });

  it("shows why a search didn't run (too many in a minute)", async () => {
    const tooFast = new Error("You're searching faster than we can keep up. Try again in about 20 seconds.");
    render(
      <MainFlightCard tripType="destination" startCityName="Chicago" destinationCityName="Guatemala City"
                      flightResponse={noFlight} onFlightSelect={vi.fn()}
                      onSearchFlights={vi.fn().mockRejectedValue(tooFast)} />,
    );
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Search flight options" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/searching faster than we can keep up/);
  });
});

describe("a flight Waypoint estimated", () => {
  const estimate = { ...flight("Estimated flight", 1240, { number: "" }), isLive: false, provider: "estimate",
                     estimated: true } as const;

  it("labels its price as an estimate, not a fare", async () => {
    render(<MainFlightCard tripType="destination" startDate="2027-05-14" selectedFlight={estimate} />);
    const row = screen.getByRole("button", { name: "Open flight details" });
    expect(row).toHaveTextContent("Est. $1240");
    await userEvent.click(row);
    expect(screen.getByText("Estimated price per traveler, not a fare")).toBeInTheDocument();
  });

  it("leaves a real fare unlabeled", async () => {
    render(<MainFlightCard tripType="destination" startDate="2027-05-14" selectedFlight={flight("Iberia", 120)} />);
    const row = screen.getByRole("button", { name: "Open flight details" });
    expect(row).toHaveTextContent("$120");
    expect(row).not.toHaveTextContent("Est.");
    await userEvent.click(row);
    expect(screen.getByText("per traveler")).toBeInTheDocument();
  });
});

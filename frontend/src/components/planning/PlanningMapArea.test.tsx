import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import PlanningMapArea from "@/components/planning/PlanningMapArea";

vi.mock("next/dynamic", () => ({ default: () => () => <div data-testid="map" /> }));
vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null } }));

describe("the planning map", () => {
  it("has no button of its own to add a suggested place: each place's card has one (SuggestedPlacesPanel)", () => {
    render(
      <PlanningMapArea
        locations={[]}
        selectedLocation={null}
        onSelectLocation={() => {}}
        tripType="road_trip"
        startCityName="Dallas"
        destinationCityName="Los Angeles"
      />,
    );
    expect(screen.queryByRole("button", { name: /Add additional Location/ })).not.toBeInTheDocument();
  });

  it("shows the flight widget, unless it's a community trip opened from Browse Trips", () => {
    const props = {
      locations: [], selectedLocation: null, onSelectLocation: () => {}, tripType: "destination" as const,
      startCityName: "Dallas", destinationCityName: "Paris",
    };
    const { rerender } = render(<PlanningMapArea {...props} />);
    expect(screen.getByRole("button", { name: "Open flight details" })).toBeInTheDocument();
    rerender(<PlanningMapArea {...props} hideFlights />);
    expect(screen.queryByRole("button", { name: "Open flight details" })).not.toBeInTheDocument();
  });
});

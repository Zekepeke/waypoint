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
});

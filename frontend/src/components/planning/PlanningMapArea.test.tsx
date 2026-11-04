import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import PlanningMapArea from "@/components/planning/PlanningMapArea";

vi.mock("next/dynamic", () => ({ default: () => () => <div data-testid="map" /> }));
vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null } }));

const area = (addLocation: React.ComponentProps<typeof PlanningMapArea>["addLocation"]) =>
  render(
    <PlanningMapArea
      locations={[]}
      selectedLocation={null}
      onSelectLocation={() => {}}
      tripType="road_trip"
      startCityName="Dallas"
      destinationCityName="Los Angeles"
      addLocation={addLocation}
    />,
  );

describe("adding a picked suggested place from the map", () => {
  it("shows the button while a place is picked and adds it when pressed", () => {
    const onAdd = vi.fn();
    area({ name: "Phoenix", busy: false, error: null, onAdd });
    fireEvent.click(screen.getByRole("button", { name: /Add additional Location/ }));
    expect(onAdd).toHaveBeenCalledTimes(1);
  });

  it("says it is adding while it does, and shows why it couldn't", () => {
    const { unmount } = area({ name: "Phoenix", busy: true, error: null, onAdd: () => {} });
    expect(screen.getByRole("button", { name: /Adding Phoenix/ })).toBeDisabled();
    unmount();
    area({ name: "Phoenix", busy: false, error: "Couldn't find Phoenix as a place to add.", onAdd: () => {} });
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't find Phoenix");
  });

  it("isn't there when no place is picked", () => {
    area(null);
    expect(screen.queryByRole("button", { name: /Add additional Location/ })).not.toBeInTheDocument();
  });
});

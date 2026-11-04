import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SuggestedPlacesPanel from "@/components/planning/SuggestedPlacesPanel";
import { getTripSuggestedPlaces } from "@/lib/api";

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null } }));
vi.mock("@/components/PlaceImage", () => ({ default: () => <div data-testid="place-image" /> }));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  getTripSuggestedPlaces: vi.fn(),
}));

const fetchPlaces = vi.mocked(getTripSuggestedPlaces);

describe("suggested cities and parks", () => {
  beforeEach(() => fetchPlaces.mockReset());

  it("lists each place with what draws people there and how far it is off the road", async () => {
    fetchPlaces.mockResolvedValue({
      places: [
        { placeId: "wd_Q16556", name: "Phoenix", latitude: 33.4, longitude: -112.07, kind: "city",
          reason: "Major city", distanceKm: 26, alongKm: 1417 },
        { placeId: "wd_Q1", name: "Joshua Tree National Park", latitude: 33.9, longitude: -115.9, kind: "park",
          reason: "National park", distanceKm: 0.5, alongKm: 1774 },
      ],
    });
    render(<SuggestedPlacesPanel tripId="t1" tripType="road_trip" />);
    expect(await screen.findByText("Phoenix")).toBeInTheDocument();
    expect(screen.getByText("Major city")).toBeInTheDocument();
    expect(screen.getByText("880 mi into the drive · 16 mi off the road")).toBeInTheDocument();
    expect(screen.getByText("Park")).toBeInTheDocument();
    expect(screen.getByText(/on the way/)).toBeInTheDocument();
  });

  it("says why there are none when the backend explains, and says so when the request fails", async () => {
    fetchPlaces.mockResolvedValueOnce({ places: [], note: "Suggested cities and parks are available for trips in the United States for now." });
    const { unmount } = render(<SuggestedPlacesPanel tripId="t2" tripType="destination" />);
    expect(await screen.findByText(/available for trips in the United States/)).toBeInTheDocument();
    unmount();
    fetchPlaces.mockRejectedValueOnce(new Error("down"));
    render(<SuggestedPlacesPanel tripId="t3" tripType="destination" />);
    expect(await screen.findByText(/Couldn't load suggestions/)).toBeInTheDocument();
  });

  it("picks a place to show on the map, and unpicks it when pressed again", async () => {
    const phoenix = { placeId: "wd_Q16556", name: "Phoenix", latitude: 33.4, longitude: -112.07, kind: "city" as const,
      reason: "Major city", distanceKm: 26, alongKm: 1417 };
    fetchPlaces.mockResolvedValue({ places: [phoenix] });
    const onSelect = vi.fn();
    const { rerender } = render(<SuggestedPlacesPanel tripId="t4" tripType="road_trip" onSelect={onSelect} />);
    fireEvent.click(await screen.findByRole("button", { name: /Phoenix/ }));
    expect(onSelect).toHaveBeenLastCalledWith(phoenix);
    rerender(<SuggestedPlacesPanel tripId="t4" tripType="road_trip" selectedId="wd_Q16556" onSelect={onSelect} />);
    const card = screen.getByRole("button", { name: /Phoenix/ });
    expect(card).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(card);
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });
});

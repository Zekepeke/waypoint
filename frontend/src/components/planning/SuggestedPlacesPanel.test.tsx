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
    fetchPlaces.mockResolvedValueOnce({ places: [], note: "There's no list of cities and parks to suggest around this trip yet." });
    const { unmount } = render(<SuggestedPlacesPanel tripId="t2" tripType="destination" />);
    expect(await screen.findByText(/no list of cities and parks to suggest/)).toBeInTheDocument();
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

describe("adding a suggested place", () => {
  const phoenix = { placeId: "wd_Q16556", name: "Phoenix", latitude: 33.4, longitude: -112.07, kind: "city" as const,
    reason: "Major city", distanceKm: 26, alongKm: 1417 };

  beforeEach(() => fetchPlaces.mockReset());

  it("adds a place from its own card's button, without picking it on the map", async () => {
    fetchPlaces.mockResolvedValue({ places: [phoenix] });
    const onAdd = vi.fn();
    const onSelect = vi.fn();
    render(<SuggestedPlacesPanel tripId="t5" tripType="road_trip" onAdd={onAdd} onSelect={onSelect} />);
    fireEvent.click(await screen.findByRole("button", { name: "Add Phoenix to the trip" }));
    expect(onAdd).toHaveBeenCalledWith(phoenix);
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("shows the place being added, and why it couldn't be", async () => {
    fetchPlaces.mockResolvedValue({ places: [phoenix] });
    const { rerender } = render(
      <SuggestedPlacesPanel tripId="t6" tripType="road_trip" onAdd={vi.fn()} adding={{ placeId: "wd_Q16556", error: null }} />
    );
    expect(await screen.findByRole("button", { name: "Add Phoenix to the trip" })).toBeDisabled();
    expect(screen.getByText("Adding…")).toBeInTheDocument();
    rerender(<SuggestedPlacesPanel tripId="t6" tripType="road_trip" onAdd={vi.fn()}
                                   adding={{ placeId: "wd_Q16556", error: "Couldn't find Phoenix" }} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't find Phoenix");
  });

  it("has no add button for someone who can't change the trip", async () => {
    fetchPlaces.mockResolvedValue({ places: [phoenix] });
    render(<SuggestedPlacesPanel tripId="t7" tripType="road_trip" />);
    expect(await screen.findByText("Phoenix")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add Phoenix to the trip" })).toBeNull();
  });
});

describe("the suggested places' photos", () => {
  beforeEach(() => fetchPlaces.mockReset());

  it("opening the list again asks for nothing: the places and their stored photos are kept", async () => {
    fetchPlaces.mockResolvedValue({ places: [{ placeId: "wd_Q60", name: "New York City", latitude: 40.7, longitude: -74,
      kind: "city", reason: "Major city", distanceKm: 150, imageUrl: "https://upload.wikimedia.org/nyc.jpg",
      photoChecked: true }] });
    const first = render(<SuggestedPlacesPanel tripId="t8" tripType="destination" />);
    expect(await screen.findByText("New York City")).toBeInTheDocument();
    first.unmount();
    render(<SuggestedPlacesPanel tripId="t8" tripType="destination" />);
    expect(screen.getByText("New York City")).toBeInTheDocument();  // at once, from what was loaded
    expect(fetchPlaces).toHaveBeenCalledTimes(1);
  });
});

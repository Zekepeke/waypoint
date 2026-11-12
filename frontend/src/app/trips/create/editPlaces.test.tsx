import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import CreateTripPage from "@/app/trips/create/page";
import { signedIn } from "@/test/authContext";
import { setPathname } from "@/test/navigation";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

const api = vi.hoisted(() => ({ trip: {} as Record<string, unknown> }));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  getTrip: vi.fn(async () => api.trip),
  fetchLocationAutocomplete: vi.fn(async () => ({ items: [], complete: true })),
  validateRoadTripRoute: vi.fn(async () => ({ valid: true })),
}));

const base = {
  id: "trip-1", name: "Southwest", startDate: "2026-06-01", endDate: "2026-06-07", version: 3,
  preferences: { budget: 1500, pace: "moderate", styles: ["food"] }, mustVisit: [],
  tripMembers: { "uid-1": { userId: "uid-1", username: "traveler", role: "owner", joinedAt: "2026-05-01T00:00:00Z" } },
};

/** Whether the place's field can't be changed: it's inside a disabled fieldset. */
function locked(name: string): boolean {
  const shown = screen.getAllByText(new RegExp(`^${name}`))[0];
  return Boolean(shown.closest("fieldset:disabled"));
}

async function editing(trip: Record<string, unknown>) {
  api.trip = { ...base, ...trip };
  signedIn();
  setPathname("/trips/create", "edit=trip-1");
  render(<CreateTripPage />);
  await screen.findByText(/You're editing/);
}

describe("editing a trip's places before it's planned again", () => {
  it("lets a destination trip's additional stops be removed and added, its start and destination staying", async () => {
    await editing({
      tripType: "destination", startingCity: "Dallas, TX", startingCityPlaceId: "dal",
      primaryDestination: "Albuquerque, NM", primaryDestinationPlaceId: "abq",
      additionalStops: ["Santa Fe, NM"], additionalStopPlaceIds: ["sf"],
    });
    expect(screen.getByRole("button", { name: /^Remove Santa Fe/ })).toBeEnabled();
    expect(screen.getByPlaceholderText("Search another stop...")).toBeEnabled();
    expect(locked("Dallas")).toBe(true);
    expect(locked("Albuquerque")).toBe(true);
    expect(screen.getByRole("button", { name: /^Remove Santa Fe/ }).closest("fieldset:disabled")).toBeNull();
    expect(screen.getByText(/additional stops, then save to regenerate/)).toBeInTheDocument();
  });

  it("lets a road trip's stops along the way be removed and added, its start and end staying", async () => {
    await editing({
      tripType: "road_trip", startingCity: "Dallas, TX", startingCityPlaceId: "dal",
      endingCity: "Los Angeles, CA", endingCityPlaceId: "la",
      stopsAlongWay: ["Phoenix, AZ"], stopsAlongWayPlaceIds: ["phx"],
    });
    expect(screen.getByRole("button", { name: /^Remove Phoenix/ })).toBeEnabled();
    expect(screen.getByPlaceholderText("Search waypoint or attraction...")).toBeEnabled();
    expect(locked("Dallas")).toBe(true);
    expect(locked("Los Angeles")).toBe(true);
    expect(screen.getByRole("button", { name: /^Remove Phoenix/ }).closest("fieldset:disabled")).toBeNull();
  });
});

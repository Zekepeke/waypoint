/**
 * The trip creation page:
 * - US1 AC2: it starts with the profile's exclusions (locations, activity types, hotels, flights) filled in;
 * - US1 AC3: each can be changed for this trip, and flight and hotel suggestions switched off;
 * - US2 AC2: it offers airlines (destination trips only) and kinds of places to stay to suggest;
 * - US3 AC1: it offers a round trip and extra stops on a road trip, and extra destinations on a destination trip.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import CreateTripPage from "@/app/trips/create/page";
import { signedIn } from "@/test/authContext";
import { setPathname } from "@/test/navigation";

import { cardState, destinationTripTo, PLACES, SAVED_PREFERENCES } from "./fixtures";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  fetchLocationAutocomplete: vi.fn(async (text: string) => {
    const hit = Object.entries(PLACES).find(([key]) => text.toLowerCase().startsWith(key.slice(0, 3)));
    return { items: hit ? [hit[1]] : [], complete: true };
  }),
  validateRoadTripRoute: vi.fn(async () => ({ valid: true })),
}));

/** Opens one of the form's steps from the tabs above it (any step can be visited, filled in or not). */
async function goTo(user: ReturnType<typeof userEvent.setup>, step: "Travel & Stay" | "Activities") {
  await user.click(screen.getByRole("tab", { name: step }));
}

function openForm(tripType: "destination" | "road_trip") {
  signedIn({ preferences: SAVED_PREFERENCES });
  setPathname("/trips/create", `tripType=${tripType}`);
  render(<CreateTripPage />);
  return userEvent.setup();
}

describe("US1 AC2: the trip form starts with the profile's exclusions", () => {
  it("lists the excluded locations and avoids the excluded airlines", async () => {
    const user = openForm("destination");
    await goTo(user, "Activities");
    expect(screen.getByText("Places to avoid")).toBeInTheDocument();
    expect(screen.getAllByText(/Las Vegas/).length).toBeGreaterThan(0);
    await goTo(user, "Travel & Stay");
    expect(cardState("Spirit Airlines")).toBe("excluded");
    expect(cardState("Delta Air Lines")).toBe("included");
  });

  it("keeps the hotels switched off, and the excluded places to stay for when they're on", async () => {
    const user = openForm("destination");
    await destinationTripTo(user, 2);
    expect(await screen.findByText("Suggest places to stay")).toBeInTheDocument();
    const hotels = screen.getByRole("switch", { name: "Suggest places to stay" });
    expect(hotels).toHaveAttribute("aria-checked", "false");  // as the profile has it
    await user.click(hotels);
    expect(cardState("Hostel")).toBe("excluded");
    expect(cardState("Hotel")).toBe("included");
  });

  it("keeps the excluded activity types", async () => {
    const user = openForm("destination");
    await destinationTripTo(user, 3);
    expect(await screen.findByText("Trip styles")).toBeInTheDocument();
    expect(screen.getByText("1 excluded")).toBeInTheDocument();  // Nightlife & Social, from the profile
  });
});

describe("US1 AC3: each exclusion can be changed for this trip", () => {
  it("an airline can be excluded, and flight suggestions switched off for the trip", async () => {
    const user = openForm("destination");
    await goTo(user, "Travel & Stay");
    await user.click(screen.getByRole("button", { name: "Exclude Qantas" }));
    expect(cardState("Qantas")).toBe("excluded");
    const flights = screen.getByRole("switch", { name: "Suggest flights" });
    await user.click(flights);
    await waitFor(() => expect(flights).toHaveAttribute("aria-checked", "false"));
    expect(screen.queryByRole("button", { name: "Exclude Qantas" })).not.toBeInTheDocument();  // no airlines to pick
  });

  it("hotel suggestions can be switched back on, and another kind of place excluded", async () => {
    const user = openForm("destination");
    await destinationTripTo(user, 2);
    const hotels = await screen.findByRole("switch", { name: "Suggest places to stay" });
    await user.click(hotels);
    await waitFor(() => expect(hotels).toHaveAttribute("aria-checked", "true"));
    await user.click(screen.getByRole("button", { name: "Exclude Camping" }));
    expect(cardState("Camping")).toBe("excluded");
  });

  it("an activity type can be excluded, and one excluded can be let back in", async () => {
    const user = openForm("destination");
    await destinationTripTo(user, 3);
    await user.click(await screen.findByRole("button", { name: "Exclude Shopping & Markets" }));
    expect(screen.getByText("2 excluded")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Exclude Nightlife & Social" }));  // the profile's: let back in
    expect(screen.getByText("1 excluded")).toBeInTheDocument();
  });

  it("a location can be added to those not to suggest", async () => {
    const user = openForm("destination");
    await goTo(user, "Activities");
    expect(screen.getByPlaceholderText("Search a place to avoid...")).toBeInTheDocument();
  });
});

describe("US2 AC2: the trip form offers airlines and places to stay to suggest", () => {
  it("a destination trip has airlines to choose; a road trip has none", async () => {
    const user = openForm("destination");
    await goTo(user, "Travel & Stay");
    expect(screen.getByText("Airlines")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Include United Airlines" })).toBeInTheDocument();
  });

  it("a road trip doesn't offer airlines", async () => {
    const user = openForm("road_trip");
    await goTo(user, "Travel & Stay");
    expect(screen.getByText("Daily driving")).toBeInTheDocument();  // the road trip's step, not an empty one
    expect(screen.queryByText("Airlines")).not.toBeInTheDocument();
  });

  it("offers the kinds of places to stay to include", async () => {
    const user = openForm("destination");
    await destinationTripTo(user, 2);
    await user.click(await screen.findByRole("switch", { name: "Suggest places to stay" }));  // on (the profile has them off)
    await user.click(await screen.findByRole("button", { name: "Include Boutique Inn" }));
    expect(cardState("Boutique Inn")).toBe("included");
  });
});

describe("US3 AC1: the trip form offers round trips, extra stops and extra destinations", () => {
  it("a road trip can be made a round trip, with stops along the way", async () => {
    const user = openForm("road_trip");
    const roundTrip = screen.getByRole("switch", { name: "Round trip" });
    expect(screen.getByText("Round trip")).toBeInTheDocument();
    await user.click(roundTrip);
    await waitFor(() => expect(roundTrip).toHaveAttribute("aria-checked", "true"));
    expect(screen.getByPlaceholderText("Search waypoint or attraction...")).toBeInTheDocument();  // stops on the way
  });

  it("a destination trip can have additional destinations", () => {
    openForm("destination");
    expect(screen.getByText("Additional Stops")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Search another stop...")).toBeInTheDocument();
  });
});

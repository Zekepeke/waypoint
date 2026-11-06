/**
 * US1 AC1 and US2 AC1: the preferences page has the options to not suggest locations, activity types, hotels and
 * flights (switching flight and hotel suggestions off), and to prefer airlines and kinds of places to stay.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ProfilePage from "@/app/profile/page";
import { signedIn } from "@/test/authContext";
import { setPathname } from "@/test/navigation";

import { cardState, SAVED_PREFERENCES } from "./fixtures";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

async function openTripPreferences() {
  signedIn({ preferences: SAVED_PREFERENCES });
  setPathname("/profile", "");
  render(<ProfilePage />);
  fireEvent.click(await screen.findByRole("button", { name: /Trip Preferences/ }));
}

describe("US1 AC1: the preferences page offers everything not to suggest", () => {
  beforeEach(openTripPreferences);

  it("has locations to not suggest, with the ones saved listed", () => {
    expect(screen.getByText("Locations to Not Suggest")).toBeInTheDocument();
    expect(screen.getByText(/Las Vegas/)).toBeInTheDocument();
  });

  it("has activity types that can be excluded", () => {
    expect(screen.getByText("Trip Style Preferences")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Exclude Nightlife/ })).toBeInTheDocument();
  });

  it("has kinds of places to stay and airlines that can be excluded, with the saved ones excluded", () => {
    expect(screen.getByText("Accommodation Preferences")).toBeInTheDocument();
    expect(cardState("Hostel")).toBe("excluded");
    expect(screen.getByText("Airline Preferences")).toBeInTheDocument();
    expect(cardState("Spirit Airlines")).toBe("excluded");
  });

  it("can switch flight and hotel suggestions off", () => {
    expect(screen.getByText("Travel & Hotel Suggestions")).toBeInTheDocument();
    const switches = screen.getAllByRole("switch");
    expect(switches).toHaveLength(2);  // flights, hotels
    expect(switches.map((s) => s.getAttribute("aria-checked"))).toEqual(["true", "false"]);  // as saved
  });
});

describe("US2 AC1: the preferences page lets airlines and places to stay be preferred", () => {
  beforeEach(openTripPreferences);

  it("shows the preferred airline and kind of place to stay, and more can be added", () => {
    expect(cardState("Delta Air Lines")).toBe("included");
    expect(cardState("Hotel")).toBe("included");
    fireEvent.click(screen.getByRole("button", { name: "Include United Airlines" }));
    expect(cardState("United Airlines")).toBe("included");
    expect(cardState("Delta Air Lines")).toBe("included");  // several airlines can be preferred
  });
});

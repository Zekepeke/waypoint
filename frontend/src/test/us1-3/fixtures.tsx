/** Shared set-up for the US1-3 suite: a traveler whose profile has every kind of exclusion and preference. */
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect } from "vitest";
import type userEvent from "@testing-library/user-event";

import type { UserPreferences } from "@/lib/api";

export const SAVED_PREFERENCES: UserPreferences = {
  excludedStyles: ["nightlife"],
  excludedLocations: [{ placeId: "place_vegas", name: "Las Vegas", description: "Las Vegas, Nevada, United States" }],
  excludedAirlines: ["Spirit Airlines"],
  preferredAirlines: ["Delta Air Lines"],
  preferredAirline: "Delta Air Lines",
  accommodations: ["Hotel"],
  excludedAccommodations: ["Hostel"],
  suggestHotels: false,
  suggestTransport: true,
};

export const PLACES: Record<string, { placeId: string; name: string; description: string }> = {
  chicago: { placeId: "place_chicago", name: "Chicago", description: "Chicago, Illinois, United States" },
  london: { placeId: "place_london", name: "London", description: "London, England, United Kingdom" },
  dallas: { placeId: "place_dallas", name: "Dallas", description: "Dallas, Texas, United States" },
  austin: { placeId: "place_austin", name: "Austin", description: "Austin, Texas, United States" },
};

export async function pick(user: ReturnType<typeof userEvent.setup>, id: string, typed: string, name: string) {
  await user.type(document.getElementById(id) as HTMLInputElement, typed);
  const suggestion = await screen.findByRole("button", { name: new RegExp(`^${name}`) }, { timeout: 4000 });
  await user.click(suggestion);
}

/** An include/exclude card's state, from its accessible name ("Spirit Airlines: excluded"). */
export function cardState(label: string): string | null {
  const card = Array.from(document.querySelectorAll("[aria-label]")).find((el) =>
    (el.getAttribute("aria-label") ?? "").startsWith(`${label}: `)
  );
  return card ? (card.getAttribute("aria-label") ?? "").slice(label.length + 2) : null;
}

/** Fills step one of a destination trip (Chicago to London) and continues to the given step. */
export async function destinationTripTo(user: ReturnType<typeof userEvent.setup>, step: number) {
  await user.type(screen.getByPlaceholderText(/Summer in Spain/), "London week");
  await pick(user, "starting-city-dest", "Chicago", "Chicago");
  await pick(user, "primary-destination", "London", "London");
  const [start, end] = document.querySelectorAll<HTMLInputElement>('input[type="date"]');
  fireEvent.change(start, { target: { value: "2027-06-01" } });
  fireEvent.change(end, { target: { value: "2027-06-07" } });
  fireEvent.change(screen.getByPlaceholderText("e.g. 4500"), { target: { value: "4000" } });
  for (let at = 1; at < step; at++) {
    await user.click(screen.getByRole("button", { name: /Continue/ }));
  }
  await waitFor(() => expect(screen.queryByText(/required\.|Please choose a verified/)).not.toBeInTheDocument());
}

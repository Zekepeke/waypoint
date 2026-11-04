import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import CreateTripPage from "@/app/trips/create/page";
import { signedIn } from "@/test/authContext";
import { setPathname } from "@/test/navigation";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

const places: Record<string, { placeId: string; name: string; description: string }> = {
  dallas: { placeId: "place_dallas", name: "Dallas", description: "Dallas, Texas, United States" },
  durango: { placeId: "place_durango", name: "Durango", description: "Durango, Colorado, United States" },
};

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  fetchLocationAutocomplete: vi.fn(async (text: string) => {
    const hit = Object.entries(places).find(([key]) => text.toLowerCase().startsWith(key.slice(0, 3)));
    return { items: hit ? [hit[1]] : [], complete: true };
  }),
  validateRoadTripRoute: vi.fn(async () => ({ valid: true })),
}));

async function pick(user: ReturnType<typeof userEvent.setup>, id: string, typed: string, name: string) {
  await user.type(document.getElementById(id) as HTMLInputElement, typed);
  const suggestion = await screen.findByRole("button", { name: new RegExp(`^${name}`) }, { timeout: 4000 });
  await user.click(suggestion);
}

const toggle = () => screen.getByRole("switch");
const destinationShown = () => document.getElementById("ending-city") !== null || screen.queryAllByText("Durango").length > 0;

describe("a round trip keeps the destination the traveler chose", () => {
  async function setUp() {
    signedIn();
    setPathname("/trips/create", "tripType=road_trip");
    const user = userEvent.setup();
    render(<CreateTripPage />);
    return user;
  }

  it("turning Round Trip on does not replace the destination with the starting city", async () => {
    const user = await setUp();
    await pick(user, "starting-city", "Dallas", "Dallas");
    await pick(user, "ending-city", "Durango", "Durango");
    expect(screen.getAllByText("Durango").length).toBeGreaterThan(0);

    await user.click(toggle());
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-checked", "true"));

    expect(screen.getAllByText("Durango").length).toBeGreaterThan(0);  // still the destination
    expect(screen.getByText("Destination")).toBeInTheDocument();       // and the field is the destination picker
    expect(screen.queryByPlaceholderText(/Same as starting city/)).not.toBeInTheDocument();
    expect(screen.queryByText("Automatic for round trips")).not.toBeInTheDocument();
    expect(screen.getAllByText("Dallas").length).toBeGreaterThan(0);   // the starting city is untouched too
  });

  it("the destination can be chosen after the toggle is on, and turning it off again keeps it", async () => {
    const user = await setUp();
    await pick(user, "starting-city", "Dallas", "Dallas");
    await user.click(toggle());
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-checked", "true"));

    expect(document.getElementById("ending-city")).not.toBeDisabled();  // not locked to the starting city
    await pick(user, "ending-city", "Durango", "Durango");
    expect(screen.getAllByText("Durango").length).toBeGreaterThan(0);

    await user.click(toggle());
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-checked", "false"));
    expect(screen.getAllByText("Durango").length).toBeGreaterThan(0);
    expect(screen.getByText("Ending City")).toBeInTheDocument();
  });

  it("with no destination chosen the field is empty and ready, not filled with the starting city", async () => {
    const user = await setUp();
    await pick(user, "starting-city", "Dallas", "Dallas");
    await user.click(toggle());
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-checked", "true"));
    expect(document.getElementById("ending-city")).toBeInTheDocument();  // the search box, so nothing is chosen
    expect(screen.queryAllByText("Durango")).toHaveLength(0);
    expect(destinationShown()).toBe(true);
  });
});

/** The review step's summary, and what the form starts with from the link that opened it. */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import CreateTripPage from "@/app/trips/create/page";
import { signedIn } from "@/test/authContext";
import { setPathname } from "@/test/navigation";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  fetchLocationAutocomplete: vi.fn(async () => ({ items: [], complete: true })),
  validateRoadTripRoute: vi.fn(async () => ({ valid: true })),
}));

const heading = (text: string) => screen.getByRole("heading", { level: 1, name: text });

function open(query: string) {
  signedIn();
  setPathname("/trips/create", query);
  render(<CreateTripPage />);
  return userEvent.setup();
}

describe("the review step", () => {
  it("sums the trip up, each row opening the step that changes it", async () => {
    const user = open("tripType=destination&name=Lisbon%20week&budget=2500&style=food");
    await user.click(screen.getByRole("tab", { name: "Review" }));
    expect(heading("Review your trip")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Lisbon week" })).toBeInTheDocument();
    expect(screen.getByText("$2,500")).toBeInTheDocument();
    expect(screen.getByText("Food & Dining")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Edit stay" }));
    expect(heading("Travel & Stay")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Review" }));
    await user.click(screen.getByRole("button", { name: "Edit styles" }));
    expect(heading("What to do")).toBeInTheDocument();
  });
});

describe("a style from the home page's filters", () => {
  it("shows as chosen, though the home page names it differently", async () => {
    const user = open("style=outdoors");
    await user.click(screen.getByRole("tab", { name: "Activities" }));
    expect(screen.getByRole("button", { name: "Nature & Outdoors: included" })).toBeInTheDocument();
  });
});

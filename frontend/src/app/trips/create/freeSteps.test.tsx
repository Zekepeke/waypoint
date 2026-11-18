/**
 * The trip form's steps can be visited in any order without filling anything in. What's missing is checked when
 * the trip is created, on the review page, and nothing is sent to the backend until it's all there.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CreateTripPage from "@/app/trips/create/page";
import { createTrip } from "@/lib/api";
import { signedIn } from "@/test/authContext";
import { setPathname } from "@/test/navigation";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  createTrip: vi.fn(),
  fetchLocationAutocomplete: vi.fn(async () => ({ items: [], complete: true })),
  validateRoadTripRoute: vi.fn(async () => ({ valid: true })),
}));

const heading = (text: string) => screen.getByRole("heading", { level: 1, name: text });
const step = (label: string) => fireEvent.click(screen.getByText(label));

describe("moving through the trip form freely", () => {
  beforeEach(() => {
    vi.mocked(createTrip).mockReset();
    signedIn();
    setPathname("/trips/create", "tripType=destination");
    render(<CreateTripPage />);
  });

  it("Continue goes on with nothing filled in, and the step buttons go anywhere", async () => {
    await userEvent.click(screen.getByRole("button", { name: /Continue/ }));
    expect(heading("Travel & Stay")).toBeInTheDocument();
    expect(screen.queryByText(/Trip name is required/)).not.toBeInTheDocument();  // no errors on the way
    step("Review");
    expect(heading("Review your trip")).toBeInTheDocument();
    step("Trip Basics");
    expect(screen.getByPlaceholderText(/Summer in Spain/)).toBeInTheDocument();
  });

  it("creating it lists what's missing on the review page, and sends nothing", async () => {
    step("Review");
    await userEvent.click(screen.getByRole("button", { name: "Open trip plan" }));
    const list = screen.getByRole("alert", { name: "What the trip still needs" });
    expect(within(list).getByText("Trip name:")).toBeInTheDocument();
    expect(within(list).getByText("Destination:")).toBeInTheDocument();
    expect(within(list).getByText("Starting city:")).toBeInTheDocument();
    expect(within(list).getByText("Budget:")).toBeInTheDocument();
    expect(heading("Review your trip")).toBeInTheDocument();  // still on the review page
    expect(createTrip).not.toHaveBeenCalled();
  });

  it("each problem links to its step, where its field says what's wrong, and fixing it clears it", async () => {
    step("Review");
    await userEvent.click(screen.getByRole("button", { name: "Open trip plan" }));
    await userEvent.click(within(screen.getByRole("alert", { name: "What the trip still needs" }))
      .getAllByRole("button", { name: /Fix in Trip Basics/ })[0]);
    expect(screen.getAllByText("Trip name is required.").length).toBeGreaterThan(0);  // on its field
    await userEvent.type(screen.getByPlaceholderText(/Summer in Spain/), "London week");
    expect(screen.queryAllByText("Trip name is required.")).toHaveLength(0);
    step("Review");
    const list = screen.getByRole("alert", { name: "What the trip still needs" });
    expect(within(list).queryByText("Trip name:")).not.toBeInTheDocument();  // fixed, so off the list
    expect(within(list).getByText("Destination:")).toBeInTheDocument();
  });
});

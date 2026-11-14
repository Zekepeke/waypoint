import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CopyTripDialog from "@/components/CopyTripDialog";
import { ApiError, PLAN_GENERATION_FAILED_CODE, type TripResponse } from "@/lib/api";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
const copyTrip = vi.fn();
const generateTripPlan = vi.fn();
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  copyTrip: (...args: unknown[]) => copyTrip(...args),
  generateTripPlan: (...args: unknown[]) => generateTripPlan(...args),
  fetchLocationAutocomplete: vi.fn(async (text: string) => ({
    items: text.toLowerCase().startsWith("bos")
      ? [{ placeId: "osm_boston", name: "Boston", description: "Boston, Massachusetts, United States" }]
      : [],
    complete: true,
  })),
}));

const LISBON = {
  id: "premade-lisbon",
  name: "Five days in Lisbon",
  tripType: "destination",
  startDate: "2000-01-03", // a shared trip's stand-in dates: five days
  endDate: "2000-01-07",
  preferences: { suggestHotels: false, suggestTransport: true },
  startingCity: "Chicago, Illinois",
  startingCityPlaceId: "osm_chicago",
} as unknown as TripResponse;

const start = () => screen.getByLabelText("Start date") as HTMLInputElement;
const end = () => screen.getByLabelText("End date") as HTMLInputElement;
const copyButton = () => screen.getByRole("button", { name: /Copy trip|Copying|Planning/ });

describe("CopyTripDialog", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 4, 1, 9)); // May 1, 2026
    push.mockReset();
    copyTrip.mockReset();
    generateTripPlan.mockReset();
  });
  afterEach(() => vi.useRealTimers());

  it("starts two weeks out, as long as the original, with its suggestions as they were", () => {
    render(<CopyTripDialog open trip={LISBON} onClose={() => {}} />);
    expect(start().value).toBe("2026-05-15");
    expect(end().value).toBe("2026-05-19");
    expect(end().min).toBe("2026-05-19");
    expect(screen.getByRole("checkbox", { name: "Suggest flights" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Suggest hotels" })).not.toBeChecked();
  });

  it("keeps the trip at least as long when the start moves, and won't copy a shorter one", () => {
    render(<CopyTripDialog open trip={LISBON} onClose={() => {}} />);
    fireEvent.change(start(), { target: { value: "2026-06-10" } });
    expect(end().value).toBe("2026-06-14");

    fireEvent.change(end(), { target: { value: "2026-06-12" } });
    expect(screen.getByRole("alert")).toHaveTextContent("at least 5 days");
    expect(copyButton()).toBeDisabled();
  });

  it("copies the trip with its plan and opens the copy", async () => {
    copyTrip.mockResolvedValue({ trip: { id: "copy-1" }, planCopied: true });
    render(<CopyTripDialog open trip={LISBON} onClose={() => {}} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Suggest hotels" }));
    await act(async () => fireEvent.click(copyButton()));
    expect(copyTrip).toHaveBeenCalledWith("premade-lisbon", {
      startDate: "2026-05-15", endDate: "2026-05-19", suggestHotels: true, suggestTransport: true,
    });
    expect(generateTripPlan).not.toHaveBeenCalled();
    expect(push).toHaveBeenCalledWith("/trip-planning?id=copy-1");
  });

  it("plans a longer copy for its dates before opening it", async () => {
    copyTrip.mockResolvedValue({ trip: { id: "copy-2" }, planCopied: false });
    generateTripPlan.mockResolvedValue({});
    render(<CopyTripDialog open trip={LISBON} onClose={() => {}} />);
    fireEvent.change(end(), { target: { value: "2026-05-22" } });
    await act(async () => fireEvent.click(copyButton()));
    expect(generateTripPlan).toHaveBeenCalledWith("copy-2");
    expect(push).toHaveBeenCalledWith("/trip-planning?id=copy-2");
  });

  it("opens the copy when its plan can't be made, so trying again doesn't make a second copy", async () => {
    copyTrip.mockResolvedValue({ trip: { id: "copy-6" }, planCopied: false });
    generateTripPlan.mockRejectedValue(
      new ApiError(502, PLAN_GENERATION_FAILED_CODE, "We couldn't generate your plan. Try again."),
    );
    render(<CopyTripDialog open trip={LISBON} onClose={() => {}} />);
    fireEvent.change(end(), { target: { value: "2026-05-22" } });
    await act(async () => fireEvent.click(copyButton()));
    expect(copyTrip).toHaveBeenCalledTimes(1);
    expect(push).toHaveBeenCalledWith("/trip-planning?id=copy-6");
  });

  it("has no flight option for a road trip, and copies it without flights", async () => {
    copyTrip.mockResolvedValue({ trip: { id: "copy-3" }, planCopied: true });
    render(<CopyTripDialog open trip={{ ...LISBON, tripType: "road_trip" } as TripResponse} onClose={() => {}} />);
    expect(screen.queryByRole("checkbox", { name: "Suggest flights" })).not.toBeInTheDocument();
    await act(async () => fireEvent.click(copyButton()));
    expect(copyTrip.mock.calls[0][1].suggestTransport).toBe(false);
  });

  it("says why when the copy fails, and stays open", async () => {
    copyTrip.mockRejectedValue(new Error("This trip needs at least 5 days, as many as the trip it copies."));
    render(<CopyTripDialog open trip={LISBON} onClose={() => {}} />);
    await act(async () => fireEvent.click(copyButton()));
    expect(screen.getByRole("alert")).toHaveTextContent("at least 5 days");
    expect(push).not.toHaveBeenCalled();
  });

  it("keeps the original's starting city by default", async () => {
    copyTrip.mockResolvedValue({ trip: { id: "copy-4" }, planCopied: true });
    render(<CopyTripDialog open trip={LISBON} onClose={() => {}} />);
    expect(screen.getByRole("radio", { name: "Keep the original: Chicago, Illinois" })).toBeChecked();
    await act(async () => fireEvent.click(copyButton()));
    expect(copyTrip.mock.calls[0][1]).not.toHaveProperty("startingCity");
  });

  it("asks for a new starting city when leaving from somewhere else, and keeps the plan (no new one made)", async () => {
    vi.useRealTimers(); // the place search waits on timers
    copyTrip.mockResolvedValue({ trip: { id: "copy-5" }, planCopied: true });
    generateTripPlan.mockResolvedValue({});
    const user = userEvent.setup();
    render(<CopyTripDialog open trip={LISBON} onClose={() => {}} />);
    await user.click(screen.getByRole("radio", { name: "Leave from somewhere else" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose the city the trip leaves from");
    expect(copyButton()).toBeDisabled();

    await user.type(document.getElementById("copy-departure-city") as HTMLInputElement, "Bos");
    await user.click(await screen.findByRole("button", { name: /^Boston/ }, { timeout: 4000 }));
    await user.click(copyButton());
    expect(copyTrip.mock.calls[0][1]).toMatchObject({
      startingCity: "Boston, Massachusetts, United States", startingCityPlaceId: "osm_boston",
    });
    expect(generateTripPlan).not.toHaveBeenCalled();
  });

  it("asks a road trip nothing about where it leaves from (it starts at its first stop)", () => {
    render(<CopyTripDialog open trip={{ ...LISBON, tripType: "road_trip" } as TripResponse} onClose={() => {}} />);
    expect(screen.queryByText("Leaving from")).not.toBeInTheDocument();
  });
});

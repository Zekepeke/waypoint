import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import BookFlightButton, { FALLBACK_NOTE, PARTIAL_NOTE, googleFlightsUrl } from "@/components/planning/BookFlightButton";
import type { FlightBookingLink } from "@/lib/api";
import { flight } from "@/test/acceptance/fixtures";

const getFlightBookingLink = vi.fn<(tripId: string, flightId: string) => Promise<FlightBookingLink>>();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  getFlightBookingLink: (tripId: string, flightId: string) => getFlightBookingLink(tripId, flightId),
}));

const delta = flight("Delta", 320, { number: "DL1" });
const SEARCH = "https://www.google.com/travel/flights?q=Flights%20to%20LAX%20from%20ORD%20on%202026-12-04";

/** A stand-in for the tab window.open gives back: where it was sent, and what it showed meanwhile. */
function fakeTab() {
  const tab = {
    closed: false,
    opener: {} as unknown,
    location: { href: "about:blank" },
    document: { title: "", body: { style: { cssText: "" }, textContent: "" } },
  };
  return tab;
}

describe("Book on a trip's flight", () => {
  let tab: ReturnType<typeof fakeTab>;
  let open: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    tab = fakeTab();
    open = vi.fn(() => tab);
    vi.stubGlobal("open", open);
    getFlightBookingLink.mockReset();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("opens the tab in the tap, then sends it to the airline's link and names the airline", async () => {
    let answer: (link: FlightBookingLink) => void = () => {};
    getFlightBookingLink.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    render(<BookFlightButton tripId="trip-1" flight={delta} />);

    await userEvent.click(screen.getByRole("button", { name: /Book/ }));
    // Opened before the lookup answered (iOS Safari blocks a tab opened later), cut off from Waypoint.
    expect(open).toHaveBeenCalledWith("about:blank", "_blank");
    expect(tab.opener).toBeNull();
    expect(tab.document.body.textContent).toMatch(/Finding where to book/);
    expect(screen.getByRole("button", { name: /Opening/ })).toBeDisabled();
    expect(getFlightBookingLink).toHaveBeenCalledWith("trip-1", "DL1");

    answer({ url: "https://www.delta.com/book/x", provider: "Delta", fallback: false, partial: false });
    await waitFor(() => expect(tab.location.href).toBe("https://www.delta.com/book/x"));
    expect(screen.getByRole("button", { name: "Book on Delta" })).toBeEnabled();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("says when it's opening Google Flights instead", async () => {
    getFlightBookingLink.mockResolvedValue({ url: SEARCH, provider: "Google Flights", fallback: true, partial: false });
    render(<BookFlightButton tripId="trip-1" flight={delta} />);
    await userEvent.click(screen.getByRole("button", { name: /Book/ }));

    await waitFor(() => expect(tab.location.href).toBe(SEARCH));
    expect(screen.getByRole("status")).toHaveTextContent(FALLBACK_NOTE);
    expect(screen.getByRole("button", { name: "Book" })).toBeInTheDocument(); // not "Book on Google Flights"
  });

  it("says when the link books only the flight out", async () => {
    getFlightBookingLink.mockResolvedValue({ url: "https://www.delta.com/out", provider: "Delta", fallback: false, partial: true });
    render(<BookFlightButton tripId="trip-1" flight={delta} />);
    await userEvent.click(screen.getByRole("button", { name: /Book/ }));

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(PARTIAL_NOTE));
  });

  it("never leaves the tab blank when the lookup fails", async () => {
    getFlightBookingLink.mockRejectedValue(new Error("Error: API connection error. Try Again Later."));
    render(<BookFlightButton tripId="trip-1" flight={delta} />);
    await userEvent.click(screen.getByRole("button", { name: /Book/ }));

    await waitFor(() => expect(tab.location.href).toBe(SEARCH));
    expect(screen.getByRole("status")).toHaveTextContent(FALLBACK_NOTE);
  });

  it("goes from this tab when no new tab could be opened", async () => {
    vi.stubGlobal("open", vi.fn(() => null));
    const assign = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({ ...window.location, assign } as Location);
    getFlightBookingLink.mockResolvedValue({ url: "https://www.delta.com/book/x", provider: "Delta", fallback: false, partial: false });
    render(<BookFlightButton tripId="trip-1" flight={delta} />);
    await userEvent.click(screen.getByRole("button", { name: /Book/ }));

    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://www.delta.com/book/x"));
  });

  it("is a plain Google Flights link without a trip, or for an estimated flight", () => {
    const { rerender } = render(<BookFlightButton flight={delta} />);
    expect(screen.getByRole("link", { name: /Book/ })).toHaveAttribute("href", SEARCH);

    rerender(<BookFlightButton tripId="trip-1" flight={{ ...delta, estimated: true }} />);
    expect(screen.getByRole("link", { name: /Book/ })).toHaveAttribute("href", SEARCH);
    expect(getFlightBookingLink).not.toHaveBeenCalled();
  });

  it("searches from the flight's own day, or the trip's when the flight has no time", () => {
    expect(googleFlightsUrl(delta)).toBe(SEARCH);
    const untimed = { ...delta, segments: [] };
    expect(googleFlightsUrl(untimed, "2027-01-02")).toBe(
      "https://www.google.com/travel/flights?q=Flights%20to%20LAX%20from%20ORD%20on%202027-01-02");
  });
});

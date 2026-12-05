import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import NearbyEventsDialog, {
  CONFLICT_MESSAGE,
  NONE_MESSAGE,
  SAMPLE_MESSAGE,
  SAMPLE_TITLE,
  UNAVAILABLE_MESSAGE,
} from "@/components/events/NearbyEventsDialog";
import { ApiError, type TripEvent, type TripEventsResponse } from "@/lib/api";

const getDayEvents = vi.fn();
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getDayEvents: (...args: unknown[]) => getDayEvents(...args),
}));

const OPERA: TripEvent = {
  id: "ev1", name: "Opera night", url: "https://www.ticketmaster.com/event/ev1", image: null,
  venue: { name: "Gran Teatre del Liceu", lat: 41.3806, lng: 2.1735, placeId: "tm_v1" },
  localDate: "2026-11-03", localTime: "19:30", timeTBA: false, timezone: "Europe/Madrid",
  classification: "music", priceRange: { min: 35, max: 120, currency: "EUR" },
};
const FESTIVAL: TripEvent = {
  ...OPERA, id: "ev2", name: "Street festival", localTime: null, timeTBA: true, classification: "other", priceRange: null,
};

function listing(events: TripEvent[], available = true): TripEventsResponse {
  return { date: "2026-11-03", events, available, reason: available ? null : "not_configured", source: "fixture" };
}

const onAdd = vi.fn();

function open(pinnedEventIds: ReadonlySet<string> = new Set()) {
  render(
    <NearbyEventsDialog open onClose={() => {}} tripId="trip-1" date="2026-11-03" dayLabel="Day 2 · Barcelona"
                        pinnedEventIds={pinnedEventIds} onAdd={onAdd} />,
  );
}

beforeEach(() => {
  getDayEvents.mockReset();
  onAdd.mockReset();
});

describe("NearbyEventsDialog", () => {
  it("labels sample events as samples, and only them", async () => {
    getDayEvents.mockResolvedValue({ ...listing([OPERA]), source: "sample" });
    open();
    await screen.findAllByTestId("event-card");
    expect(screen.getByRole("heading", { name: SAMPLE_TITLE })).toBeInTheDocument();
    expect(screen.getByText(SAMPLE_MESSAGE)).toBeInTheDocument();
  });

  it("doesn't call live events samples", async () => {
    getDayEvents.mockResolvedValue({ ...listing([OPERA]), source: "ticketmaster" });
    open();
    await screen.findAllByTestId("event-card");
    expect(screen.getByRole("heading", { name: "Events nearby" })).toBeInTheDocument();
    expect(screen.queryByText(SAMPLE_MESSAGE)).not.toBeInTheDocument();
  });

  it("lists the day's events with their time (or Time TBA), venue, type, price and ticket link", async () => {
    getDayEvents.mockResolvedValue(listing([OPERA, FESTIVAL]));
    open();
    expect(screen.getByText("Looking for events…")).toBeInTheDocument();
    const cards = await screen.findAllByTestId("event-card");
    expect(getDayEvents).toHaveBeenCalledWith("trip-1", "2026-11-03");
    const opera = within(cards[0]);
    expect(opera.getByText("Opera night")).toBeInTheDocument();
    expect(opera.getByText("Gran Teatre del Liceu")).toBeInTheDocument();
    expect(opera.getByText("7:30 PM")).toBeInTheDocument();
    expect(opera.getAllByText("Music").length).toBeGreaterThan(0);
    expect(opera.getByText("€35–€120")).toBeInTheDocument();
    expect(opera.getByRole("link", { name: "Tickets on Ticketmaster" })).toHaveAttribute("href", OPERA.url);
    expect(within(cards[1]).getByText("Time TBA")).toBeInTheDocument();
  });

  it("shows an event already pinned on the trip as added, and can't add it again", async () => {
    getDayEvents.mockResolvedValue(listing([OPERA, FESTIVAL]));
    open(new Set([OPERA.id]));
    const [opera, festival] = await screen.findAllByTestId("event-card");
    expect(within(opera).getByText("Added")).toBeInTheDocument();
    expect(within(opera).getByRole("button", { name: "Add to plan" })).toBeDisabled();
    expect(within(festival).queryByText("Added")).not.toBeInTheDocument();
    expect(within(festival).getByRole("button", { name: "Add to plan" })).toBeEnabled();
  });

  it.each([
    [listing([]), NONE_MESSAGE],
    [listing([], false), UNAVAILABLE_MESSAGE],
  ])("says when there's nothing to show", async (response, message) => {
    getDayEvents.mockResolvedValue(response);
    open();
    expect(await screen.findByText(message)).toBeInTheDocument();
  });

  it("says events aren't available when the request fails", async () => {
    getDayEvents.mockRejectedValue(new ApiError(0, "API_UNREACHABLE", "offline"));
    open();
    expect(await screen.findByText(UNAVAILABLE_MESSAGE)).toBeInTheDocument();
  });

  it("adds an event at its time, ending 2.5 hours later unless changed", async () => {
    getDayEvents.mockResolvedValue(listing([OPERA]));
    onAdd.mockResolvedValue({});
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add to plan" }));
    expect(screen.getByLabelText("Starts")).toHaveValue("19:30");
    expect(screen.getByLabelText("Ends")).toHaveValue("22:00");
    await userEvent.click(within(screen.getByTestId("confirm-add")).getByRole("button", { name: "Add to plan" }));
    expect(onAdd).toHaveBeenCalledWith({
      title: "Opera night", date: "2026-11-03", startTime: "19:30", endTime: "22:00", timezone: "Europe/Madrid",
      venue: OPERA.venue, kind: "event", sourceRef: { provider: "ticketmaster", id: "ev1", url: OPERA.url },
    });
  });

  it("needs a start time for an event whose time isn't announced", async () => {
    getDayEvents.mockResolvedValue(listing([FESTIVAL]));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add to plan" }));
    await userEvent.click(within(screen.getByTestId("confirm-add")).getByRole("button", { name: "Add to plan" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Pick the time it starts.");
    expect(onAdd).not.toHaveBeenCalled();
  });

  it("shows a refusal in plain words and stays open to fix it", async () => {
    getDayEvents.mockResolvedValue(listing([OPERA]));
    const message = "You'll be about 326 km away from Gran Teatre del Liceu that day.";
    onAdd.mockRejectedValue(new ApiError(422, "venue_unreachable", message));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add to plan" }));
    await userEvent.click(within(screen.getByTestId("confirm-add")).getByRole("button", { name: "Add to plan" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(screen.getByTestId("confirm-add")).toBeInTheDocument();
    expect(within(screen.getByTestId("confirm-add")).getByRole("button", { name: "Add to plan" })).toBeEnabled();
  });

  it("asks to try again when the trip changed meanwhile", async () => {
    getDayEvents.mockResolvedValue(listing([OPERA]));
    onAdd.mockRejectedValue(new ApiError(409, "trip_conflict", "stale", null, 7));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add to plan" }));
    await userEvent.click(within(screen.getByTestId("confirm-add")).getByRole("button", { name: "Add to plan" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(CONFLICT_MESSAGE);
  });
});

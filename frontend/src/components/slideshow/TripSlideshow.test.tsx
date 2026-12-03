import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import TripSlideshow, { SLIDE_MS } from "@/components/slideshow/TripSlideshow";
import type { AlbumPhoto, PlanDay, PlanStop } from "@/lib/api";

vi.mock("@/lib/albumPhoto", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/albumPhoto")>()),
  albumImage: vi.fn(async (_trip: string, id: string) => `blob:${id}`),
}));

const TRIP = { name: "Lisbon", startDate: "2026-06-01", endDate: "2026-06-02" };
const PLAN = {
  days: [{ date: "2026-06-01", dayIndex: 0, kind: "explore", stopName: "Lisbon", activities: [
    { placeId: "belem", name: "Belém Tower", category: "sight", startTime: "09:00", endTime: "10:00" },
    { placeId: "alfama", name: "Alfama", category: "sight", startTime: "12:00", endTime: "13:00" },
  ] }] as unknown as PlanDay[],
  stops: [] as PlanStop[],
};
const photo = (id: string, by: string, place: string | null, takenAt: string, caption: string | null = null): AlbumPhoto => ({
  id, day: 1, takenAt, location: place ? { name: place, placeId: place === "Alfama" ? "alfama" : "belem" } : null,
  caption, width: 800, height: 600, uploadedBy: by, uploadedByUsername: by === "me" ? "me" : "ana",
  createdAt: "2026-06-05T00:00:00Z",
} as AlbumPhoto);
const PHOTOS = [
  photo("a", "me", "Alfama", "2026-06-01T12:30:00"),
  photo("b", "me", "Belém Tower", "2026-06-01T09:30:00", "The tower at dawn"),
  photo("c", "friend", null, "2026-06-01T11:00:00"),
];

afterEach(() => vi.useRealTimers());

describe("the trip's photo slideshow", () => {
  it("shows the traveler's own photos first, in the trip's order, and steps through them", async () => {
    render(<TripSlideshow tripId="t1" trip={TRIP} plan={PLAN} photos={PHOTOS} myUid="me" onClose={vi.fn()} />);
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
    expect(screen.getByText("Belém Tower")).toBeInTheDocument();
    expect(screen.getByText("The tower at dawn")).toBeInTheDocument();
    expect(screen.getByText(/Day 1 · Mon, Jun 1/)).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: "The tower at dawn" })).toHaveAttribute("src", "blob:b");
    await userEvent.click(screen.getByRole("button", { name: "Next photo" }));
    expect(screen.getByText("Alfama")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next photo" })).toBeDisabled();
  });

  it("shows everyone's, with a photo between places where it was taken", async () => {
    render(<TripSlideshow tripId="t1" trip={TRIP} plan={PLAN} photos={PHOTOS} myUid="me" onClose={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Everyone's (3)" }));
    expect(screen.getByText("1 / 3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next photo" }));
    expect(screen.getByText("Along the way")).toBeInTheDocument();
    expect(screen.getByText("@ana")).toBeInTheDocument();
  });

  it("can be closed at the end without watching it again", () => {
    vi.useFakeTimers();
    const onClose = vi.fn();
    render(<TripSlideshow tripId="t1" trip={TRIP} plan={PLAN} photos={PHOTOS} myUid="me" onClose={onClose} />);
    act(() => { vi.advanceTimersByTime(SLIDE_MS); }); // a photo at a time, each timer set as the last one ends
    act(() => { vi.advanceTimersByTime(SLIDE_MS); });
    expect(screen.getByText("That's the trip.")).toBeInTheDocument();
    act(() => { screen.getByRole("button", { name: "Close" }).click(); });
    expect(onClose).toHaveBeenCalledTimes(1);
    act(() => { screen.getByRole("button", { name: "Close the slideshow" }).click(); }); // the ✕ still works too
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("plays on its own, and stops at the end", () => {
    vi.useFakeTimers();
    render(<TripSlideshow tripId="t1" trip={TRIP} plan={PLAN} photos={PHOTOS} myUid="me" onClose={vi.fn()} />);
    act(() => { vi.advanceTimersByTime(SLIDE_MS); });
    expect(screen.getByText("2 / 2")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(SLIDE_MS); });
    expect(screen.getByText("That's the trip.")).toBeInTheDocument();
    act(() => { screen.getByRole("button", { name: "Watch again" }).click(); });
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
  });

  it("closes with Escape, and says so when there are no photos", async () => {
    const onClose = vi.fn();
    render(<TripSlideshow tripId="t1" trip={TRIP} plan={PLAN} photos={[]} myUid="me" onClose={onClose} />);
    expect(screen.getByText("No photos were added to this trip.")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });
});

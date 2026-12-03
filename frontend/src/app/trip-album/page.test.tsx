import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { signedIn } from "@/test/authContext";
import { router, setPathname } from "@/test/navigation";

import TripAlbumPage from "./page";

// The album page with the backend and the browser's photo work as stand-ins: jsdom can't decode or compress a
// picture, so prepareAlbumPhoto (lib/albumPhoto.ts, tested on its own) hands back what a real photo would.

vi.mock("next/navigation", () => import("@/test/navigation"));
vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
// The trip's schedule and map (its own tests): a stand-in that says which trip it shows, and that it's on day 2.
vi.mock("@/components/trip/TripCompanion", async () => {
  const { useEffect } = await import("react");
  return {
    default: function Companion({ trip, onDayChange, onWriteAbout, readOnly, travel, onSetDone, onFinishDay, reviews,
      onSaveReview }: {
      trip: { name: string }; onDayChange?: (d: number) => void; onWriteAbout?: (place: unknown) => void;
      readOnly?: boolean; travel?: { currentDay: number | null; checkoffs: unknown[] } | null;
      onSetDone?: (day: number, key: string, scope: string, done: boolean) => Promise<void>;
      onFinishDay?: (day: number) => Promise<void>;
      reviews?: { reviews: unknown[] } | null; onSaveReview?: (key: string, stars: number, text: string) => Promise<void>;
    }) {
      useEffect(() => onDayChange?.(2), [onDayChange]);
      return (
        <div data-testid="companion" data-readonly={readOnly ? "yes" : "no"}
          data-day={travel?.currentDay ?? ""} data-checked={travel?.checkoffs.length ?? 0}
          data-reviews={reviews?.reviews.length ?? 0}>
          <button type="button" onClick={() => void onSaveReview?.("belem", 5, "Lovely")}>Review Belém Tower</button>
          Plan of {trip.name}
          {/* Traveling mode: checking off the day's first activity, and finishing the day */}
          <button type="button" onClick={() => void onSetDone?.(travel?.currentDay ?? 1, "belem", "group", true)}>
            Check off Belém Tower
          </button>
          <button type="button"
            onClick={() => onFinishDay?.(travel?.currentDay ?? 1).catch((e: Error) => { (window as { lastError?: string }).lastError = e.message; })}>
            Finish the day
          </button>
          {/* An activity's card on the map: "Write about it" */}
          <button type="button" onClick={() => onWriteAbout?.({ id: "x", name: "Belém Tower", placeId: "belem", dayNumber: 1 })}>
            Write about Belém Tower
          </button>
        </div>
      );
    },
  };
});

const api = vi.hoisted(() => ({
  getTripWorkspace: vi.fn(),
  getTripAlbum: vi.fn(),
  addAlbumPhoto: vi.fn(),
  deleteAlbumPhoto: vi.fn(),
  fetchAlbumImage: vi.fn(),
  setTripFinished: vi.fn(),
  endTrip: vi.fn(),
  finishTravelDay: vi.fn(),
  getTripJournal: vi.fn(),
  addJournalEntry: vi.fn(),
  deleteJournalEntry: vi.fn(),
  downloadTripMemories: vi.fn(),
  saveFinalJournalEntry: vi.fn(),
  getTripMembers: vi.fn(),
}));
vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }));

const travelApi = vi.hoisted(() => ({
  getTravelState: vi.fn(), setActivityDone: vi.fn(), getPlaceReviews: vi.fn(), savePlaceReview: vi.fn(),
  deletePlaceReview: vi.fn(), getTripReviews: vi.fn(), saveTripReview: vi.fn(),
}));
vi.mock("@/lib/travel", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/travel")>()), ...travelApi }));
vi.mock("@/lib/personalPlans", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/personalPlans")>()),
  fetchPersonalPlans: vi.fn(async () => []),
}));

/** The trip's travel state (Story 5): on day 2 of 3, day 1 finished, nothing checked off yet. */
const travelState = (extra: Record<string, unknown> = {}) => ({
  status: "traveling", currentDay: 2, totalDays: 3, completedDays: { "1": { at: "2026-06-01T21:00:00Z", by: "uid-2" } },
  checkoffs: [], version: 4, ...extra,
});

const prepare = vi.hoisted(() => vi.fn());
vi.mock("@/lib/albumPhoto", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/albumPhoto")>()),
  prepareAlbumPhoto: prepare,
}));

const WORKSPACE = {
  trip: {
    id: "trip-1", name: "Lisbon with friends", tripType: "destination", startDate: "2026-06-01", endDate: "2026-06-03",
    destinationSummary: "Lisbon", additionalStops: [], stopsAlongWay: [], preferences: {}, isRoundTrip: false,
    visibility: "private", createdAt: "", updatedAt: "", shareLink: null, packingList: [], finishedAt: "2026-05-30T10:00:00Z",
    tripMembers: { "uid-1": { userId: "uid-1", username: "traveler", role: "editor" },
                   "uid-2": { userId: "uid-2", username: "ana", role: "owner" } },
  },
  plan: {
    tripId: "trip-1", status: "complete", legs: [], suggestions: [],
    stops: [{ index: 0, query: "Lisbon", name: "Lisbon", placeId: "lisbon", location: { lat: 38.72, lng: -9.14 }, radiusKm: 10 }],
    days: [{ date: "2026-06-01", dayIndex: 0, kind: "explore", stopName: "Lisbon", activities: [
      { placeId: "belem", name: "Belém Tower", category: "landmark", startTime: "10:00", endTime: "11:00",
        location: { lat: 38.6916, lng: -9.216 } }] }],
  },
};

const photo = (id: string, extra: Record<string, unknown> = {}) => ({
  id, day: 1, takenAt: null, location: { name: "Belém Tower" }, caption: null, width: 800, height: 600,
  uploadedBy: "uid-2", uploadedByUsername: "ana", createdAt: "2026-06-01T10:00:00Z", ...extra,
});

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  Object.values(travelApi).forEach((f) => f.mockReset());
  travelApi.getTravelState.mockResolvedValue(travelState());
  travelApi.getPlaceReviews.mockResolvedValue({ reviews: [], places: {} });
  travelApi.getTripReviews.mockResolvedValue({ reviews: [], mine: null, average: null, count: 0 });
  travelApi.saveTripReview.mockImplementation(async (_id: string, stars: number, text: string) => {
    const mine = { uid: "uid-1", username: "traveler", stars, text, createdAt: "", updatedAt: "" };
    return { reviews: [mine], mine, average: stars, count: 1 };
  });
  prepare.mockReset();
  signedIn();
  setPathname("/trip-album", "id=trip-1");
  api.getTripWorkspace.mockResolvedValue(WORKSPACE);
  api.getTripAlbum.mockResolvedValue({ photos: [photo("a1"), photo("a2", { day: null, location: null })], remaining: 10 });
  api.fetchAlbumImage.mockResolvedValue(new Blob(["x"], { type: "image/jpeg" }));
  api.getTripJournal.mockResolvedValue({ entries: [] });
  globalThis.URL.createObjectURL = vi.fn(() => "blob:preview");
  globalThis.URL.revokeObjectURL = vi.fn();
});

/** The page, on its Photos tab (it opens on the trip's plan). */
async function renderPhotos() {
  render(<TripAlbumPage />);
  await userEvent.click(await screen.findByRole("tab", { name: /^Photos/ }));
}

/** The page, on its Journal tab. */
async function renderJournal() {
  render(<TripAlbumPage />);
  await userEvent.click(await screen.findByRole("tab", { name: /^Journal/ }));
}

/** The + button, then "Add photos": the uploader, in its pop-up. */
async function openAddPhotos() {
  await userEvent.click(await screen.findByRole("button", { name: "Add to the album" }));
  await userEvent.click(screen.getByRole("menuitem", { name: /Add photos/ }));
  return screen.findByLabelText("Choose photos to add");
}

const file = (name = "IMG_0001.jpg") => new File([new Uint8Array([0xff, 0xd8, 0xff])], name, { type: "image/jpeg" });

describe("a trip's shared photo album", () => {
  it("shows everyone's photos by day", async () => {
    await renderPhotos();
    expect(await screen.findByRole("heading", { level: 1, name: "Lisbon with friends" })).toBeInTheDocument();
    const day1 = screen.getByRole("region", { name: /^Day 1 · Mon, Jun 1/ });
    expect(within(day1).getByRole("button", { name: "Open photo at Belém Tower" })).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Other moments" })).getAllByRole("button")).toHaveLength(1);
    expect(screen.getByRole("tab", { name: "Journal" })).toBeInTheDocument(); // entries on their own tab
    expect(screen.getByText("2 photos from everyone on the trip")).toBeInTheDocument();
    expect(screen.queryByText("Your trip")).not.toBeInTheDocument(); // just its name, dates and places
    expect(screen.getByText("Jun 1 – Jun 3 · Lisbon")).toBeInTheDocument();
  });

  it("fills a new photo's day and place from the photo, and uploads it with them", async () => {
    prepare.mockResolvedValue({ blob: new Blob(["small"]), width: 2000, height: 1500, previewUrl: "blob:p",
      takenAt: "2026-06-01T10:20:00", gps: { lat: 38.692, lng: -9.215 } });
    api.addAlbumPhoto.mockResolvedValue(photo("new", { uploadedBy: "uid-1", caption: "Sunset" }));
    await renderPhotos();
    const input = await openAddPhotos();
    fireEvent.change(input, { target: { files: [file()] } });

    const day = await within(await screen.findByRole("dialog", { name: "Add photos" })).findByRole("combobox", { name: /^Day/ });
    expect(day).toHaveValue("1");
    expect(within(screen.getByRole("dialog", { name: "Add photos" })).getByText(/^Day/, { selector: ".wp-label" }))
      .toHaveTextContent("from the photo");
    expect(within(screen.getByRole("dialog", { name: "Add photos" })).getByRole("combobox", { name: /^Place/ })).toHaveValue("belem");
    await userEvent.type(screen.getByRole("textbox", { name: "Caption" }), "Sunset");
    await userEvent.click(screen.getByRole("button", { name: "Upload 1 photo" }));

    await waitFor(() => expect(api.addAlbumPhoto).toHaveBeenCalledTimes(1));
    const [tripId, blob, details] = api.addAlbumPhoto.mock.calls[0];
    expect(tripId).toBe("trip-1");
    expect(blob).toBeInstanceOf(Blob);
    expect(details).toEqual({ day: 1, takenAt: "2026-06-01T10:20:00", caption: "Sunset",
      location: { name: "Belém Tower", placeId: "belem", lat: 38.6916, lng: -9.216 } });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add photos" })).toBeNull()); // done: out of the list
    expect(screen.getByText("3 photos from everyone on the trip")).toBeInTheDocument();
  });

  it("sets the day to match the planned location when found in photo GPS even if date is missing or unmatched", async () => {
    // 1st photo: GPS at Belém Tower (planned on Day 1), but no date at all
    prepare.mockResolvedValueOnce({
      blob: new Blob(["small"]),
      width: 2000,
      height: 1500,
      previewUrl: "blob:p1",
      takenAt: null,
      gps: { lat: 38.692, lng: -9.215 },
    });
    // 2nd photo: GPS at Belém Tower, but with an unmatched date (e.g. from 2024, way before trip)
    prepare.mockResolvedValueOnce({
      blob: new Blob(["small"]),
      width: 2000,
      height: 1500,
      previewUrl: "blob:p2",
      takenAt: "2024-01-15T12:00:00",
      gps: { lat: 38.692, lng: -9.215 },
    });

    await renderPhotos();
    const input = await openAddPhotos();
    fireEvent.change(input, { target: { files: [file("no-date.jpg"), file("unmatched-date.jpg")] } });

    const dialog = await screen.findByRole("dialog", { name: "Add photos" });
    const daySelects = await within(dialog).findAllByRole("combobox", { name: /^Day/ });
    expect(daySelects).toHaveLength(2);
    // Both should match Day 1 because Belém Tower is planned on Day 1
    expect(daySelects[0]).toHaveValue("1");
    expect(daySelects[1]).toHaveValue("1");
    const placeSelects = within(dialog).getAllByRole("combobox", { name: /^Place/ });
    expect(placeSelects[0]).toHaveValue("belem");
    expect(placeSelects[1]).toHaveValue("belem");
  });

  it("lets a place be typed when it isn't one of the trip's", async () => {
    prepare.mockResolvedValue({ blob: new Blob(["small"]), width: 2000, height: 1500, previewUrl: "blob:p",
      takenAt: null, gps: null });
    api.addAlbumPhoto.mockResolvedValue(photo("new"));
    await renderPhotos();
    fireEvent.change(await openAddPhotos(), { target: { files: [file()] } });
    const place = await within(await screen.findByRole("dialog", { name: "Add photos" })).findByRole("combobox", { name: /^Place/ });
    expect(within(screen.getByRole("dialog", { name: "Add photos" })).getByRole("combobox", { name: /^Day/ })).toHaveValue(""); // nothing to go on: left to the traveler
    await userEvent.selectOptions(place, "Somewhere else…");
    await userEvent.type(screen.getByRole("textbox", { name: "Where it was taken" }), "Our hostel");
    await userEvent.click(screen.getByRole("button", { name: "Upload 1 photo" }));
    await waitFor(() => expect(api.addAlbumPhoto.mock.calls[0][2].location).toEqual({ name: "Our hostel", lat: null, lng: null }));
  });

  it("says why a file can't be added, and doesn't upload it", async () => {
    const { TripPhotoError } = await import("@/lib/tripPhoto");
    prepare.mockRejectedValue(new TripPhotoError("Only JPEG, PNG or WebP photos can be used."));
    await renderPhotos();
    fireEvent.change(await openAddPhotos(), { target: { files: [file("doc.pdf")] } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Only JPEG, PNG or WebP photos can be used.");
    expect(screen.getByRole("button", { name: "Upload 0 photos" })).toBeDisabled();
  });

  it("doesn't offer to remove someone else's photo", async () => {
    await renderPhotos();
    await userEvent.click(await screen.findByRole("button", { name: "Open photo at Belém Tower" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Added by @ana");
    expect(screen.queryByRole("button", { name: "Remove photo" })).toBeNull(); // ana's, and we're an editor
  });

  it("lets whoever added a photo remove it", async () => {
    api.getTripAlbum.mockResolvedValue({ photos: [photo("mine", { uploadedBy: "uid-1" })], remaining: 10 });
    api.deleteAlbumPhoto.mockResolvedValue(undefined);
    await renderPhotos();
    await userEvent.click(await screen.findByRole("button", { name: "Open photo at Belém Tower" }));
    await userEvent.click(await screen.findByRole("button", { name: "Remove photo" }));
    await waitFor(() => expect(api.deleteAlbumPhoto).toHaveBeenCalledWith("trip-1", "mine"));
    await waitFor(() => expect(screen.getByText("No photos yet. Add the first with the + button.")).toBeInTheDocument());
  });

  it("is only for the people on the trip", async () => {
    const { ApiError } = await import("@/lib/api");
    api.getTripAlbum.mockRejectedValue(new ApiError(403, "not_a_member", "nope"));
    render(<TripAlbumPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Only the people on this trip can see its photo album.");
  });

  it("opens on the trip's plan (schedule and map), its photos a tab away", async () => {
    render(<TripAlbumPage />);
    expect(await screen.findByTestId("companion")).toHaveTextContent("Plan of Lisbon with friends");
    expect(screen.getByRole("tab", { name: "Today" })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByLabelText("Choose photos to add")).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Photos (2)" }));
    expect(screen.queryByTestId("companion")).toBeNull();
    expect(screen.getByRole("button", { name: "Add to the album" })).toBeInTheDocument();
  });

  it("opens the album only once the trip's plan is finished", async () => {
    api.getTripWorkspace.mockResolvedValue({ ...WORKSPACE, trip: { ...WORKSPACE.trip, finishedAt: null } });
    render(<TripAlbumPage />);
    expect(await screen.findByText("The trip and its photo album open once the trip is started.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the planner" })).toHaveAttribute("href", "/trip-planning?id=trip-1");
    expect(screen.queryByLabelText("Choose photos to add")).toBeNull();
  });

  it("lets the trip's owner take it back to planning", async () => {
    signedIn({ userId: "uid-2" });
    api.setTripFinished.mockResolvedValue({ ...WORKSPACE.trip, finishedAt: null });
    const owned = { ...WORKSPACE, trip: { ...WORKSPACE.trip,
      tripMembers: { "uid-1": { userId: "uid-1", username: "traveler", role: "owner" } } } };
    api.getTripWorkspace.mockResolvedValue(owned);
    render(<TripAlbumPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Back to planning" }));
    await waitFor(() => expect(api.setTripFinished).toHaveBeenCalledWith("trip-1", false));
    expect(router.push).toHaveBeenCalledWith("/trip-planning?id=trip-1");
  });

  it("doesn't offer an editor the way back to planning", async () => {
    render(<TripAlbumPage />);
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("button", { name: "Back to planning" })).toBeNull();
  });

  it("adds from a round + button that opens to photos or a journal entry", async () => {
    await renderPhotos();
    expect(screen.queryByLabelText("Choose photos to add")).toBeNull(); // no add-photos area on the page
    const plus = screen.getByRole("button", { name: "Add to the album" });
    expect(plus.closest(".wp-fab")).not.toBeNull();
    await userEvent.click(plus);
    const menu = screen.getByRole("menu", { name: "Add to the album" });
    expect(within(menu).getAllByRole("menuitem").map((b) => b.textContent?.trim())).toEqual([
      "Add photos", "Write a journal entry"]);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("has Add photos and Add journal entry on the tabs' line, to the right, on every tab", async () => {
    render(<TripAlbumPage />);
    for (const tab of [/^Today/, /^Photos/, /^Journal/]) {
      await userEvent.click(await screen.findByRole("tab", { name: tab }));
      const row = screen.getByRole("tablist", { name: "Trip" }).parentElement!;
      expect(within(row).getByRole("button", { name: "Add photos" })).toBeInTheDocument();
      expect(within(row).getByRole("button", { name: "Add journal entry" })).toBeInTheDocument();
    }
    await userEvent.click(screen.getByRole("button", { name: "Add photos" }));
    expect(await screen.findByLabelText("Choose photos to add")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Close|Cancel/ }));
    await userEvent.click(screen.getByRole("button", { name: "Add journal entry" }));
    expect(await screen.findByRole("dialog", { name: "Write a journal entry" })).toBeInTheDocument();
  });

  it("writes a journal entry with its day and place, shown with that day's photos", async () => {
    api.addJournalEntry.mockResolvedValue({ id: "j1", text: "Got lost in Alfama. Best mistake.", day: 1,
      location: { name: "Belém Tower" }, createdBy: "uid-1", createdByUsername: "traveler", createdAt: "2026-06-01T20:00:00Z" });
    await renderPhotos();
    await userEvent.click(screen.getByRole("button", { name: "Add to the album" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /Write a journal entry/ }));
    const dialog = screen.getByRole("dialog", { name: "Write a journal entry" });
    expect(within(dialog).getByRole("button", { name: "Save entry" })).toBeDisabled(); // nothing written yet
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Journal entry" }), "Got lost in Alfama. Best mistake.");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Day" }), "1");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Place" }), "belem");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save entry" }));
    await waitFor(() => expect(api.addJournalEntry).toHaveBeenCalledWith("trip-1", {
      text: "Got lost in Alfama. Best mistake.", day: 1,
      location: { name: "Belém Tower", placeId: "belem", lat: 38.6916, lng: -9.216 },
      isShared: true }));
    expect(screen.queryByRole("dialog", { name: "Write a journal entry" })).toBeNull();
    // On the Journal tab, not among the photos.
    expect(screen.queryByText("Got lost in Alfama. Best mistake.")).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Journal (1)" }));
    const day1 = screen.getByRole("region", { name: /^Day 1/ });
    expect(within(day1).getByText("Got lost in Alfama. Best mistake.")).toBeInTheDocument();
    expect(screen.getByText("1 journal entry from everyone on the trip")).toBeInTheDocument();
  });

  it("writes a personal journal entry when chosen, and displays Personal badge", async () => {
    api.addJournalEntry.mockResolvedValue({
      id: "j-personal",
      text: "Secret personal reflection",
      day: 1,
      location: null,
      isShared: false,
      createdBy: "uid-1",
      createdByUsername: "traveler",
      createdAt: "2026-06-01T21:00:00Z",
    });
    await renderPhotos();
    await userEvent.click(screen.getByRole("button", { name: "Add to the album" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /Write a journal entry/ }));
    const dialog = screen.getByRole("dialog", { name: "Write a journal entry" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Journal entry" }), "Secret personal reflection");
    await userEvent.click(within(dialog).getByRole("radio", { name: /Personal only/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save entry" }));

    await waitFor(() => expect(api.addJournalEntry).toHaveBeenCalledWith("trip-1", {
      text: "Secret personal reflection",
      day: null,
      location: null,
      isShared: false,
    }));

    await userEvent.click(screen.getByRole("tab", { name: "Journal (1)" }));
    expect(screen.getByText("Personal")).toBeInTheDocument();
  });

  it("filters journal entries by visibility (all, shared, personal)", async () => {
    api.getTripJournal.mockResolvedValue({
      entries: [
        { id: "s1", text: "Group hike was awesome", day: 1, location: null, isShared: true, createdBy: "uid-2", createdByUsername: "ana", createdAt: "2026-06-01T10:00:00Z" },
        { id: "p1", text: "Feeling tired today", day: 1, location: null, isShared: false, createdBy: "uid-1", createdByUsername: "traveler", createdAt: "2026-06-01T11:00:00Z" },
      ],
    });
    await renderJournal();
    expect(screen.getByText("Group hike was awesome")).toBeInTheDocument();
    expect(screen.getByText("Feeling tired today")).toBeInTheDocument();

    const visibilitySelect = screen.getByRole("combobox", { name: "Visibility" });
    await userEvent.selectOptions(visibilitySelect, "shared");
    expect(screen.getByText("Group hike was awesome")).toBeInTheDocument();
    expect(screen.queryByText("Feeling tired today")).toBeNull();

    await userEvent.selectOptions(visibilitySelect, "personal");
    expect(screen.queryByText("Group hike was awesome")).toBeNull();
    expect(screen.getByText("Feeling tired today")).toBeInTheDocument();
  });

  it("lets whoever wrote an entry remove it, from its page", async () => {
    api.getTripJournal.mockResolvedValue({ entries: [
      { id: "mine", text: "Mine", day: 1, location: null, createdBy: "uid-1", createdByUsername: "traveler", createdAt: "" },
      { id: "ana", text: "Ana's", day: 1, location: null, createdBy: "uid-2", createdByUsername: "ana", createdAt: "" },
    ] });
    api.deleteJournalEntry.mockResolvedValue(undefined);
    await renderJournal();
    const [mine, anas] = await screen.findAllByRole("button", { name: /^Open journal entry/ });
    await userEvent.click(anas);
    expect(screen.queryByRole("button", { name: "Remove entry" })).toBeNull(); // ana's: we're an editor
    await userEvent.keyboard("{Escape}");
    await userEvent.click(mine);
    await userEvent.click(screen.getByRole("button", { name: "Remove entry" }));
    await waitFor(() => expect(api.deleteJournalEntry).toHaveBeenCalledWith("trip-1", "mine"));
    expect(screen.queryByText("Mine")).toBeNull();
  });

  it("has no by day / by place switch: the filters do that", async () => {
    await renderPhotos();
    expect(screen.queryByRole("group", { name: "Group photos by" })).toBeNull();
    expect(screen.queryByRole("button", { name: "By place" })).toBeNull();
    expect(screen.getByRole("group", { name: "Filter the album" })).toBeInTheDocument();
  });

  it("filters the album by day, by place, or both, and clears", async () => {
    api.getTripAlbum.mockResolvedValue({ photos: [
      photo("a", { day: 1, location: { name: "Belém Tower" } }),
      photo("b", { day: 2, location: { name: "Sintra" } }),
      photo("c", { day: 2, location: { name: "Belém Tower" } }),
    ], remaining: 10 });
    api.getTripJournal.mockResolvedValue({ entries: [
      { id: "j", text: "Palace day", day: 2, location: { name: "Sintra" }, createdBy: "uid-2", createdByUsername: "ana", createdAt: "" },
    ] });
    await renderPhotos();
    const filters = screen.getByRole("group", { name: "Filter the album" });
    const tiles = () => screen.queryAllByRole("button", { name: /^Open photo/ }).map((b) => b.getAttribute("aria-label"));
    expect(tiles()).toHaveLength(3);

    await userEvent.selectOptions(within(filters).getByRole("combobox", { name: "Day" }), "2");
    expect(tiles()).toEqual(["Open photo at Sintra", "Open photo at Belém Tower"]);

    await userEvent.selectOptions(within(filters).getByRole("combobox", { name: "Place" }), "Belém Tower");
    expect(tiles()).toEqual(["Open photo at Belém Tower"]); // day 2 and Belém Tower

    await userEvent.selectOptions(within(filters).getByRole("combobox", { name: "Day" }), "3");
    expect(screen.getByText("Nothing from that day or place yet.")).toBeInTheDocument();

    await userEvent.click(within(filters).getByRole("button", { name: "Clear filters" }));
    expect(tiles()).toHaveLength(3);
    expect(within(filters).queryByRole("button", { name: "Clear filters" })).toBeNull();
  });

  it("opens an activity's entry as a page, with the photos from that place that day", async () => {
    api.getTripAlbum.mockResolvedValue({ photos: [
      photo("same", { day: 2, location: { name: "Sintra" } }),
      photo("other", { day: 2, location: { name: "Cascais" } }),
      photo("day1", { day: 1, location: { name: "Sintra" } }),
    ], remaining: 10 });
    api.getTripJournal.mockResolvedValue({ entries: [
      { id: "j", text: "Palace day", day: 2, location: { name: "Sintra" }, createdBy: "uid-2", createdByUsername: "ana", createdAt: "" },
    ] });
    await renderJournal();
    const card = await screen.findByRole("button", { name: "Open journal entry at Sintra" });
    expect(card).toHaveTextContent("1 photo"); // it says it has photos
    await userEvent.click(card);
    const dialog = screen.getByRole("dialog", { name: "Sintra" });
    expect(within(dialog).getByRole("article", { name: "Journal entry" })).toHaveClass("wp-paper"); // a sheet of paper
    expect(within(dialog).getByText("Palace day")).toBeInTheDocument();
    const shown = within(dialog).getByRole("list", { name: "Photos at Sintra" });
    expect(within(shown).getAllByRole("button")).toHaveLength(1); // Sintra on day 2: not Cascais, not day 1's
    await userEvent.click(within(shown).getByRole("button"));
    expect(screen.getByRole("dialog", { name: "Sintra" })).not.toHaveTextContent("Palace day"); // the photo, opened
  });

  it("opens a day's entry with all of that day's photos, and one with none just as its page", async () => {
    api.getTripAlbum.mockResolvedValue({ photos: [
      photo("a", { day: 2, location: { name: "Sintra" } }),
      photo("b", { day: 2, location: { name: "Cascais" } }),
    ], remaining: 10 });
    api.getTripJournal.mockResolvedValue({ entries: [
      { id: "d", text: "What a day", day: 2, location: null, createdBy: "uid-2", createdByUsername: "ana", createdAt: "" },
      { id: "e", text: "Quiet one", day: 3, location: null, createdBy: "uid-2", createdByUsername: "ana", createdAt: "" },
    ] });
    await renderJournal();
    const [day2, day3] = await screen.findAllByRole("button", { name: "Open journal entry" });
    await userEvent.click(day2);
    expect(within(screen.getByRole("list", { name: "Photos from that day" })).getAllByRole("button")).toHaveLength(2);
    await userEvent.keyboard("{Escape}");
    await userEvent.click(day3);
    expect(screen.getByRole("article", { name: "Journal entry" })).toHaveTextContent("Quiet one");
    expect(screen.queryByRole("list", { name: "Photos from that day" })).toBeNull();
  });

  it("adds photos and journal entries from the Plan tab too, about the day it's showing", async () => {
    prepare.mockResolvedValue({ blob: new Blob(["small"]), width: 2000, height: 1500, previewUrl: "blob:p",
      takenAt: null, gps: null }); // nothing in the photo to go on
    render(<TripAlbumPage />);
    await screen.findByTestId("companion");
    expect(screen.getByRole("tab", { name: "Today" })).toHaveAttribute("aria-selected", "true");

    // A journal entry: about the day the plan shows.
    await userEvent.click(screen.getByRole("button", { name: "Add to the album" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /Write a journal entry/ }));
    expect(within(screen.getByRole("dialog", { name: "Write a journal entry" })).getByRole("combobox", { name: "Day" }))
      .toHaveValue("2");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    // A photo without a date of its own: that day too, and not said to be "from the photo".
    await userEvent.click(screen.getByRole("button", { name: "Add to the album" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /Add photos/ }));
    fireEvent.change(await screen.findByLabelText("Choose photos to add"), { target: { files: [file()] } });
    const dialog = screen.getByRole("dialog", { name: "Add photos" });
    expect(await within(dialog).findByRole("combobox", { name: /^Day/ })).toHaveValue("2");
    expect(within(dialog).queryByText(/from the photo/)).toBeNull();
  });

  it("lists a photo's places by the day picked first, and clears one not on a newly picked day", async () => {
    const two = { ...WORKSPACE, plan: { ...WORKSPACE.plan, days: [
      ...WORKSPACE.plan.days,
      { date: "2026-06-02", dayIndex: 1, kind: "explore", stopName: "Sintra", activities: [
        { placeId: "pena", name: "Pena Palace", category: "landmark", startTime: "10:00", endTime: "12:00",
          location: { lat: 38.78, lng: -9.39 } }] },
    ] } };
    api.getTripWorkspace.mockResolvedValue(two);
    prepare.mockResolvedValue({ blob: new Blob(["small"]), width: 2000, height: 1500, previewUrl: "blob:p",
      takenAt: null, gps: null });
    await renderPhotos();
    fireEvent.change(await openAddPhotos(), { target: { files: [file()] } });
    const dialog = screen.getByRole("dialog", { name: "Add photos" });
    const day = await within(dialog).findByRole("combobox", { name: /^Day/ });
    const place = within(dialog).getByRole("combobox", { name: /^Place/ });
    const options = () => within(place).getAllByRole("option").map((o) => o.textContent);
    expect(options()).toEqual(["No place", "Belém Tower", "Pena Palace", "Lisbon", "Somewhere else…"]); // no day: all

    await userEvent.selectOptions(day, "2");
    expect(options()).toEqual(["No place", "Pena Palace", "Lisbon", "Somewhere else…"]); // day 2's, and the destination
    await userEvent.selectOptions(place, "pena");
    await userEvent.selectOptions(day, "1");
    expect(place).toHaveValue(""); // Pena Palace isn't on day 1
    expect(options()).toEqual(["No place", "Belém Tower", "Lisbon", "Somewhere else…"]);
  });

  it("shows everyone's new photos and entries without a reload, when the page is back on screen", async () => {
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
    let visibility = "visible";
    await renderPhotos();
    expect(screen.getAllByRole("button", { name: /^Open photo/ })).toHaveLength(2);
    api.getTripAlbum.mockResolvedValue({ photos: [photo("a1"), photo("a2", { day: null, location: null }),
      photo("ana-new", { location: { name: "Sintra" } })], remaining: 9 });
    api.getTripJournal.mockResolvedValue({ entries: [
      { id: "n", text: "From Ana", day: 1, location: null, createdBy: "uid-2", createdByUsername: "ana", createdAt: "" }] });

    visibility = "hidden";
    const calls = api.getTripAlbum.mock.calls.length;
    await act(async () => document.dispatchEvent(new Event("visibilitychange")));
    expect(api.getTripAlbum.mock.calls.length).toBe(calls); // not while it's hidden

    visibility = "visible";
    await act(async () => document.dispatchEvent(new Event("visibilitychange")));
    expect(await screen.findByRole("button", { name: "Open photo at Sintra" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Journal (1)" })).toBeInTheDocument();
  });

  it("lists a journal entry's places by its day, in the day's order, and clears one not on a new day", async () => {
    const plan = { ...WORKSPACE.plan, days: [
      { date: "2026-06-01", dayIndex: 0, kind: "explore", stopName: "Lisbon", activities: [
        { placeId: "zz", name: "Zoo", category: "zoo", startTime: "09:00", endTime: "10:00", location: { lat: 38.74, lng: -9.17 } },
        { placeId: "belem", name: "Belém Tower", category: "landmark", startTime: "11:00", endTime: "12:00", location: { lat: 38.69, lng: -9.21 } },
      ] },
      { date: "2026-06-02", dayIndex: 1, kind: "explore", stopName: "Sintra", activities: [
        { placeId: "pena", name: "Pena Palace", category: "landmark", startTime: "10:00", endTime: "12:00", location: { lat: 38.78, lng: -9.39 } },
      ] },
    ] };
    api.getTripWorkspace.mockResolvedValue({ ...WORKSPACE, plan });
    await renderPhotos();
    await userEvent.click(screen.getByRole("button", { name: "Add to the album" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /Write a journal entry/ }));
    const dialog = screen.getByRole("dialog", { name: "Write a journal entry" });
    const place = within(dialog).getByRole("combobox", { name: "Place" });
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Day" }), "1");
    expect(within(place).getAllByRole("option").map((o) => o.textContent))
      .toEqual(["No place", "Zoo", "Belém Tower", "Lisbon", "Somewhere else…"]); // day 1's, in its order
    await userEvent.selectOptions(place, "belem");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Day" }), "2");
    expect(place).toHaveValue("");
  });

  it("orders a day's entries by its activities, the ones about no activity last", async () => {
    const plan = { ...WORKSPACE.plan, days: [{ date: "2026-06-01", dayIndex: 0, kind: "explore", stopName: "Lisbon", activities: [
      { placeId: "zz", name: "Zoo", category: "zoo", startTime: "09:00", endTime: "10:00", location: { lat: 38.74, lng: -9.17 } },
      { placeId: "belem", name: "Belém Tower", category: "landmark", startTime: "11:00", endTime: "12:00", location: { lat: 38.69, lng: -9.21 } },
    ] }] };
    api.getTripWorkspace.mockResolvedValue({ ...WORKSPACE, plan });
    const at = (name: string | null, id: string, createdAt: string) => ({ id, text: id, day: 1,
      location: name ? { name } : null, createdBy: "uid-2", createdByUsername: "ana", createdAt });
    api.getTripJournal.mockResolvedValue({ entries: [
      at(null, "the day", "2026-06-01T08:00:00Z"), at("Belém Tower", "tower", "2026-06-01T09:00:00Z"),
      at("Zoo", "zoo", "2026-06-01T10:00:00Z"), at("Our hostel", "hostel", "2026-06-01T07:00:00Z"),
    ] });
    await renderJournal();
    const day1 = await screen.findByRole("region", { name: /^Day 1/ });
    expect(within(day1).getAllByRole("button", { name: /^Open journal entry/ }).map((b) => b.textContent?.split("@")[0]))
      .toEqual(["zoo", "tower", "hostel", "the day"]); // its activities in order, then the rest, oldest first
  });

  it("writes about an activity from its card on the map, its day and place already picked", async () => {
    render(<TripAlbumPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Write about Belém Tower" }));
    const dialog = screen.getByRole("dialog", { name: "Write a journal entry" });
    expect(within(dialog).getByRole("combobox", { name: "Day" })).toHaveValue("1");
    expect(within(dialog).getByRole("combobox", { name: "Place" })).toHaveValue("belem");
  });

  describe("how far into the trip it is", () => {
    it("shows the day the travelers are on and the days finished, as a bar", async () => {
      render(<TripAlbumPage />);
      const bar = await screen.findByRole("progressbar", { name: "How far into the trip" });
      expect(bar).toHaveAttribute("aria-valuetext", "Day 2 of 3");
      expect(bar).toHaveAttribute("aria-valuenow", "1");
      expect(screen.getByText("1 of 3 days finished · 1 to go")).toBeInTheDocument();
    });

    it("says when it's complete", async () => {
      travelApi.getTravelState.mockResolvedValue(travelState({ status: "completed", currentDay: 3 }));
      render(<TripAlbumPage />);
      expect(await screen.findByRole("progressbar")).toHaveAttribute("aria-valuetext", "Trip complete");
      expect(screen.getByText(/Trip Concluded/)).toBeInTheDocument();
      expect(screen.queryByText(/This trip is complete/)).toBeNull();
      expect(screen.queryByText(/Preserved/)).toBeNull();
    });
  });

  describe("traveling mode", () => {
    it("opens the Today tab on the day the travelers are on", async () => {
      render(<TripAlbumPage />);
      expect(await screen.findByRole("tab", { name: "Today" })).toHaveAttribute("aria-selected", "true");
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-day", "2"));
    });

    it("checks off an activity and shows the trip's new state", async () => {
      const done = { scope: "group", day: 2, activityKey: "belem", name: "Belém Tower", checkedAt: "2026-06-02T10:00:00Z",
                     checkedBy: "uid-1", checkedByUsername: "traveler" };
      travelApi.setActivityDone.mockResolvedValue(travelState({ checkoffs: [done] }));
      render(<TripAlbumPage />);
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-day", "2"));
      await userEvent.click(screen.getByRole("button", { name: "Check off Belém Tower" }));
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-checked", "1"));
      expect(travelApi.setActivityDone).toHaveBeenCalledWith("trip-1", 2, "belem", "group", true);
    });

    it("when check-offs overlap, waits for the last, then asks for the state that has them all", async () => {
      const done = (key: string) => ({ scope: "group", day: 2, activityKey: key, name: key, checkedAt: "2026-06-02T10:00:00Z",
                                       checkedBy: "uid-1", checkedByUsername: "traveler" });
      const answers: ((v: unknown) => void)[] = [];
      travelApi.setActivityDone.mockImplementation(() => new Promise((resolve) => answers.push(resolve)));
      render(<TripAlbumPage />);
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-day", "2"));
      const loads = travelApi.getTravelState.mock.calls.length;
      await userEvent.click(screen.getByRole("button", { name: "Check off Belém Tower" }));
      await userEvent.click(screen.getByRole("button", { name: "Check off Belém Tower" }));
      // The first answered is from before the second was saved: not shown.
      await act(async () => answers[0](travelState({ checkoffs: [done("belem")] })));
      expect(screen.getByTestId("companion")).toHaveAttribute("data-checked", "0");
      travelApi.getTravelState.mockResolvedValue(travelState({ checkoffs: [done("belem"), done("tower")] }));
      await act(async () => answers[1](travelState({ checkoffs: [done("belem")] })));
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-checked", "2"));
      expect(travelApi.getTravelState.mock.calls.length).toBe(loads + 1);
    });

    it("finishing the day moves the trip on to the next one", async () => {
      api.finishTravelDay.mockResolvedValue({ ...WORKSPACE.trip, status: "traveling", currentDay: 3, version: 5,
        completedDays: { "1": { at: "", by: "uid-2" }, "2": { at: "", by: "uid-1" } } });
      render(<TripAlbumPage />);
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-day", "2"));
      await userEvent.click(screen.getByRole("button", { name: "Finish the day" }));
      await waitFor(() => expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "Day 3 of 3"));
      expect(api.finishTravelDay).toHaveBeenCalledWith("trip-1", 2);
      expect(screen.getByTestId("companion")).toHaveAttribute("data-day", "3");
    });

    it("finishing the last day completes the trip", async () => {
      travelApi.getTravelState.mockResolvedValue(travelState({ currentDay: 3 }));
      api.finishTravelDay.mockResolvedValue({ ...WORKSPACE.trip, status: "completed", currentDay: 3,
        endedAt: "2026-06-03T21:00:00Z", completedDays: { "1": { at: "", by: "" }, "2": { at: "", by: "" }, "3": { at: "", by: "" } } });
      render(<TripAlbumPage />);
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-day", "3"));
      await userEvent.click(screen.getByRole("button", { name: "Finish the day" }));
      // The last day: the member rates the trip (and its places, if they like) before it's finished.
      const dialog = await screen.findByRole("dialog", { name: "Wrap up the trip" });
      expect(api.finishTravelDay).not.toHaveBeenCalled();
      await userEvent.click(within(dialog).getByRole("button", { name: "Rate and finish the trip" }));
      expect(within(dialog).getByRole("alert")).toHaveTextContent("Give the trip 1 to 5 stars first.");
      expect(api.finishTravelDay).not.toHaveBeenCalled();
      await userEvent.click(within(dialog).getAllByRole("radio", { name: /^5 stars/ })[0]);  // the trip's
      await userEvent.click(within(dialog).getAllByRole("radio", { name: /^4 stars/ })[1]);  // Belém Tower's
      travelApi.savePlaceReview.mockResolvedValue({ reviews: [], places: {} });
      await userEvent.click(within(dialog).getByRole("button", { name: "Rate and finish the trip" }));
      await waitFor(() => expect(api.finishTravelDay).toHaveBeenCalledWith("trip-1", 3));
      expect(travelApi.saveTripReview).toHaveBeenCalledWith("trip-1", 5, "", null);
      expect(travelApi.savePlaceReview).toHaveBeenCalledWith("trip-1", "belem", 4, "");
      expect(await screen.findByText(/Trip Concluded/)).toBeInTheDocument();
      expect(screen.queryByText(/This trip is complete/)).toBeNull();
      expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "Trip complete");
      expect(screen.getByTestId("companion")).toHaveAttribute("data-readonly", "yes");
    });

    it("loads the places' reviews and saves the member's own", async () => {
      const saved = { activityKey: "belem", placeName: "Belém Tower", day: 2, uid: "uid-1", username: "traveler",
                      stars: 5, text: "Lovely", createdAt: "", updatedAt: "" };
      travelApi.savePlaceReview.mockResolvedValue({ reviews: [saved], places: { belem: { average: 5, count: 1 } } });
      render(<TripAlbumPage />);
      await waitFor(() => expect(travelApi.getPlaceReviews).toHaveBeenCalledWith("trip-1"));
      await userEvent.click(await screen.findByRole("button", { name: "Review Belém Tower" }));
      expect(travelApi.savePlaceReview).toHaveBeenCalledWith("trip-1", "belem", 5, "Lovely");
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-reviews", "1"));
    });

    it("catches up when someone else finished the day first", async () => {
      const { ApiError } = await import("@/lib/api");
      api.finishTravelDay.mockRejectedValue(new ApiError(409, "DAY_NOT_CURRENT", "That day isn't the trip's current day."));
      render(<TripAlbumPage />);
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-day", "2"));
      travelApi.getTravelState.mockResolvedValue(travelState({ currentDay: 3 }));
      await userEvent.click(screen.getByRole("button", { name: "Finish the day" }));
      await waitFor(() => expect(screen.getByTestId("companion")).toHaveAttribute("data-day", "3"));
      expect((window as { lastError?: string }).lastError).toMatch(/already finished that day/);
    });
  });

  it("shows who added each photo as their profile circle, on the album only", async () => {
    const withPhoto = { ...WORKSPACE, trip: { ...WORKSPACE.trip, tripMembers: { ...WORKSPACE.trip.tripMembers,
      "uid-2": { userId: "uid-2", username: "ana", role: "owner", photoUrl: "https://example.com/ana.jpg" } } } };
    api.getTripWorkspace.mockResolvedValue(withPhoto);
    api.getTripAlbum.mockResolvedValue({ photos: [photo("a1"), photo("a2", { uploadedBy: "gone", uploadedByUsername: "sam" })],
      remaining: 10 });
    const { container } = render(<TripAlbumPage />);
    await userEvent.click(await screen.findByRole("tab", { name: /Photos/ }));
    const circles = [...container.querySelectorAll(".wp-album-tile .wp-album-tile-by")];
    expect(circles.map((c) => c.getAttribute("title"))).toEqual(["Added by @ana", "Added by @sam"]);
    expect(circles[0].tagName).toBe("IMG"); // their profile photo
    expect(circles[0]).toHaveAttribute("src", "https://example.com/ana.jpg");
    expect(circles[1].textContent).toBe("S"); // someone who's left: their initial
    // Not part of the photo: the opened photo is just the picture.
    await userEvent.click(screen.getAllByRole("button", { name: /^Open photo/ })[0]);
    expect(screen.getByRole("dialog").querySelector(".wp-album-tile-by")).toBeNull();
  });

  describe("the group's ratings and downloads", () => {
    it("shows the trip's rating, each place's group score and the group's favorite", async () => {
      const review = (uid: string, stars: number, text = "") => ({ activityKey: "belem", placeName: "Belém Tower", day: 1,
        uid, username: uid, stars, text, createdAt: "2026-06-02T10:00:00Z", updatedAt: "2026-06-02T10:00:00Z" });
      travelApi.getPlaceReviews.mockResolvedValue({ reviews: [review("uid-1", 5, "Stunning"), review("uid-2", 4)],
        places: { belem: { average: 4.5, count: 2 } } });
      travelApi.getTripReviews.mockResolvedValue({ reviews: [{ uid: "uid-2", username: "ana", stars: 4, text: "Great",
        createdAt: "", updatedAt: "" }], mine: null, average: 4, count: 1 });
      render(<TripAlbumPage />);
      await userEvent.click(await screen.findByRole("tab", { name: /Reviews/ }));
      expect(screen.getByText(/🏆 Belém Tower/)).toBeInTheDocument();
      expect(screen.getByRole("list", { name: "Each place's group score" })).toHaveTextContent("Belém Tower4.5");
      expect(screen.getByText("from 1 member")).toBeInTheDocument();
      expect(screen.getByText(/Stunning/)).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Rate the trip and its places" }));
      expect(screen.getByRole("dialog", { name: "Rate the trip" })).toBeInTheDocument();
    });

    it("keeps the member's final entry in the journal, after every day's, and edits it from the wrap-up", async () => {
      const final = { id: "f1", text: "What a trip", day: null, location: null, isShared: false, isFinal: true,
        createdBy: "uid-1", createdByUsername: "traveler", createdAt: "2026-06-03T20:00:00Z" };
      api.getTripJournal.mockResolvedValue({ entries: [
        { id: "j1", text: "Pastéis", day: 1, location: null, isShared: true, createdBy: "uid-2",
          createdByUsername: "ana", createdAt: "2026-06-01T12:00:00Z" }, final] });
      api.deleteJournalEntry.mockResolvedValue(undefined);
      render(<TripAlbumPage />);
      await userEvent.click(await screen.findByRole("tab", { name: /Journal/ }));
      const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
      expect(headings.at(-1)).toBe("Final thoughts");
      expect(headings).toContain("Day 1 · Mon, Jun 1");

      await userEvent.click(screen.getByRole("tab", { name: /Reviews/ }));
      await userEvent.click(screen.getByRole("button", { name: "Rate the trip and its places" }));
      const dialog = screen.getByRole("dialog", { name: "Rate the trip" });
      const box = within(dialog).getByLabelText("Your final journal entry");
      expect(box).toHaveValue("What a trip");
      expect(within(dialog).getByRole("checkbox", { name: /Share it with the group/ })).not.toBeChecked();
      await userEvent.clear(box);
      await userEvent.click(within(dialog).getAllByRole("radio", { name: /^4 stars/ })[0]);
      await userEvent.click(within(dialog).getByRole("button", { name: "Save ratings" }));
      await waitFor(() => expect(api.deleteJournalEntry).toHaveBeenCalledWith("trip-1", "f1"));
      expect(api.saveFinalJournalEntry).not.toHaveBeenCalled();
    });

    it("downloads every photo, and the journal as documents", async () => {
      api.getTripJournal.mockResolvedValue({ entries: [{ id: "j1", text: "Pastéis", day: 1, location: null, isShared: true,
        createdBy: "uid-1", createdByUsername: "traveler", createdAt: "2026-06-01T12:00:00Z" }] });
      api.downloadTripMemories.mockResolvedValue(undefined);
      render(<TripAlbumPage />);
      await userEvent.click(await screen.findByRole("tab", { name: /Photos/ }));
      await userEvent.click(screen.getByRole("button", { name: "Download all photos" }));
      expect(api.downloadTripMemories).toHaveBeenCalledWith("trip-1", "album");
      await userEvent.click(screen.getByRole("tab", { name: /Journal/ }));
      await userEvent.click(screen.getByRole("button", { name: "Download journal (.docx)" }));
      expect(api.downloadTripMemories).toHaveBeenCalledWith("trip-1", "journal");
    });
  });

  describe("ending the trip for good", () => {
    const owned = { ...WORKSPACE, trip: { ...WORKSPACE.trip,
      tripMembers: { "uid-1": { userId: "uid-1", username: "traveler", role: "owner" } } } };

    it("the owner rates the trip, then ends it and goes on to its review", async () => {
      api.getTripWorkspace.mockResolvedValue(owned);
      api.endTrip.mockResolvedValue({ ...owned.trip, endedAt: "2026-06-04T10:00:00Z" });
      render(<TripAlbumPage />);
      await userEvent.click(await screen.findByRole("button", { name: "End trip early" }));
      const dialog = screen.getByRole("dialog", { name: "Wrap up and end the trip early?" });
      expect(dialog).toHaveTextContent("This cannot be undone.");
      expect(dialog).not.toHaveTextContent("Rate the trip before it ends");
      expect(within(dialog).getByRole("radiogroup", { name: "Stars for Belém Tower" })).toBeInTheDocument();
      await userEvent.click(within(dialog).getByRole("button", { name: "Not yet" }));
      expect(api.endTrip).not.toHaveBeenCalled();

      await userEvent.click(screen.getByRole("button", { name: "End trip early" }));
      const again = screen.getByRole("dialog", { name: "Wrap up and end the trip early?" });
      await userEvent.click(within(again).getByRole("button", { name: "Rate and end trip" }));
      expect(api.endTrip).not.toHaveBeenCalled();  // not rated yet
      await userEvent.click(within(again).getAllByRole("radio", { name: /^3 stars/ })[0]);
      await userEvent.type(within(again).getByLabelText("Your final journal entry"), "Too short!");
      api.saveFinalJournalEntry.mockResolvedValue({ id: "f1", text: "Too short!", day: null, location: null,
        isShared: true, isFinal: true, createdBy: "uid-1", createdByUsername: "traveler", createdAt: "" });
      // Their one favorite activity: picking it again unpicks it, then it's picked once more.
      const heart = within(again).getByRole("button", { name: "Make Belém Tower your favorite" });
      await userEvent.click(heart);
      expect(within(again).getByRole("button", { name: "Belém Tower is your favorite" })).toHaveAttribute("aria-pressed", "true");
      await userEvent.click(within(again).getByRole("button", { name: "Belém Tower is your favorite" }));
      await userEvent.click(within(again).getByRole("button", { name: "Make Belém Tower your favorite" }));
      await userEvent.click(within(again).getByRole("button", { name: "Rate and end trip" }));
      await waitFor(() => expect(api.endTrip).toHaveBeenCalledWith("trip-1"));
      expect(travelApi.saveTripReview).toHaveBeenCalledWith("trip-1", 3, "", "belem");
      expect(api.saveFinalJournalEntry).toHaveBeenCalledWith("trip-1", "Too short!", true);
      expect(travelApi.savePlaceReview).not.toHaveBeenCalled();  // no place rated: none sent
      expect(router.push).toHaveBeenCalledWith("/trip-review?id=trip-1");
    });

    it("says why when it couldn't be ended", async () => {
      api.getTripWorkspace.mockResolvedValue(owned);
      api.endTrip.mockRejectedValue(new Error("offline"));
      render(<TripAlbumPage />);
      await userEvent.click(await screen.findByRole("button", { name: "End trip early" }));
      const dialog = screen.getByRole("dialog");
      await userEvent.click(within(dialog).getAllByRole("radio", { name: /^5 stars/ })[0]);
      await userEvent.click(within(dialog).getByRole("button", { name: "Rate and end trip" }));
      expect(await within(dialog).findByRole("alert")).toHaveTextContent("couldn't end the trip");
      expect(router.push).not.toHaveBeenCalledWith("/trip-review?id=trip-1");
    });

    it("any member ends it, for everyone; going back to planning stays the owner's", async () => {
      render(<TripAlbumPage />);  // uid-1 is an editor here
      expect(await screen.findByRole("button", { name: "End trip early" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Download photos & journal" })).toBeNull(); // once it's finished
      expect(screen.queryByRole("button", { name: "Back to planning" })).toBeNull();
    });

    it("while the trip is on, its members are managed as while it's planned", async () => {
      const owned = { ...WORKSPACE, trip: { ...WORKSPACE.trip,
        tripMembers: { "uid-1": { userId: "uid-1", username: "traveler", role: "owner" },
                       "uid-2": { userId: "uid-2", username: "ana", role: "editor" } } } };
      api.getTripWorkspace.mockResolvedValue(owned);
      api.getTripMembers.mockResolvedValue({
        members: [{ uid: "uid-1", username: "traveler", role: "owner", joinedAt: "" },
                  { uid: "uid-2", username: "ana", role: "editor", joinedAt: "" }],
        pendingInvites: [{ uid: "uid-3", username: "sam" }],
      });
      render(<TripAlbumPage />);
      await userEvent.click(await screen.findByRole("button", { name: "Members" }));
      const dialog = screen.getByRole("dialog", { name: "Members" });
      expect(await within(dialog).findByText("@ana")).toBeInTheDocument();
      expect(within(dialog).getByText("@sam")).toBeInTheDocument(); // invited, not joined yet
      expect(within(dialog).getByRole("searchbox", { name: "Invite people" })).toBeInTheDocument(); // the owner invites
      expect(api.getTripMembers).toHaveBeenCalledWith("trip-1");
    });

    it("once ended, it's final: no more ratings, and the slideshow is beside Trip Wrapped", async () => {
      api.getTripWorkspace.mockResolvedValue({ ...WORKSPACE, trip: { ...WORKSPACE.trip, endedAt: "2026-06-04T10:00:00Z", status: "completed" } });
      travelApi.getTravelState.mockResolvedValue(travelState({ status: "completed" }));
      render(<TripAlbumPage />);
      expect(await screen.findByRole("link", { name: "Photo slideshow" })).toHaveAttribute("href", "/trip-slideshow?id=trip-1");
      expect(screen.getByRole("link", { name: "Open Trip Wrapped" })).toBeInTheDocument();
      api.downloadTripMemories.mockResolvedValue(undefined);
      await userEvent.click(screen.getByRole("button", { name: "Download photos & journal" }));
      expect(api.downloadTripMemories).toHaveBeenCalledWith("trip-1", "memories");
      expect(screen.queryByRole("button", { name: "End trip early" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Members" })).toBeNull(); // its people are final too
      await userEvent.click(screen.getByRole("tab", { name: /Reviews/ }));
      expect(screen.queryByRole("button", { name: /Rate the trip|Change your ratings/ })).toBeNull();
    });

    it("an ended trip is kept as it was: nothing to add, remove, or take back to planning", async () => {
      api.getTripWorkspace.mockResolvedValue({ ...owned, trip: { ...owned.trip, endedAt: "2026-06-04T10:00:00Z" } });
      render(<TripAlbumPage />);
      expect(await screen.findByText(/Trip Concluded/)).toBeInTheDocument();
      expect(screen.queryByText(/This trip is complete/)).toBeNull();
      expect(screen.getByRole("link", { name: "Open Trip Wrapped" })).toHaveAttribute("href", "/trip-wrapped?id=trip-1");
      expect(screen.getByRole("button", { name: "Share trip" })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Review the trip" })).toBeNull();
      expect(screen.getByTestId("companion")).toHaveAttribute("data-readonly", "yes"); // no photo or entry from a card
      expect(screen.queryByRole("button", { name: "Add to the album" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Add photos" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Add journal entry" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Back to planning" })).toBeNull();
      expect(screen.queryByRole("button", { name: "End trip early" })).toBeNull();
      expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "Trip complete");
      await userEvent.click(screen.getByRole("tab", { name: /^Photos/ }));
      await userEvent.click(screen.getByRole("button", { name: "Open photo at Belém Tower" }));
      expect(screen.queryByRole("button", { name: "Remove photo" })).toBeNull();
    });

    it("does not show Trip Wrapped button while trip is active and not yet ended", async () => {
      api.getTripWorkspace.mockResolvedValue(owned);
      render(<TripAlbumPage />);
      await screen.findByRole("heading", { level: 1 });
      expect(screen.queryByText(/Open Trip Wrapped/i)).toBeNull();
      expect(screen.queryByText(/✨ Trip Wrapped/i)).toBeNull();
    });
  });
});


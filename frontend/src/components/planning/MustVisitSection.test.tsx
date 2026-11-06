import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import MustVisitSection from "@/components/planning/MustVisitSection";
import { ApiError, type MustVisitPlace, type MustVisitResult, type TripResponse } from "@/lib/api";

const api = vi.hoisted(() => ({
  addTripMustVisit: vi.fn(),
  removeTripMustVisit: vi.fn(),
  searchMustVisitPlaces: vi.fn(),
}));

vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }));

const CONTEXT = { tripType: "destination" as const, roundTrip: false, stops: [{ placeId: "osm_R1", name: "Rome" }] };

function place(over: Partial<MustVisitPlace> & Pick<MustVisitPlace, "placeId" | "name">): MustVisitPlace {
  return { id: `id-${over.placeId}`, addedBy: "me", addedByUsername: "me_user", ...over };
}

function tripWith(mustVisit: MustVisitPlace[], version = 3): TripResponse {
  return { id: "t1", version, mustVisit } as unknown as TripResponse;
}

const MINE = place({ placeId: "a", name: "Colosseum" });
const THEIRS = place({ placeId: "b", name: "Pantheon", addedBy: "other", addedByUsername: "dylan_w" });

function renderSection(props: Partial<React.ComponentProps<typeof MustVisitSection>> = {}) {
  const onTripChange = vi.fn();
  render(
    <MustVisitSection
      tripId="t1"
      trip={tripWith([MINE, THEIRS])}
      currentUserId="me"
      context={CONTEXT}
      canEdit
      results={[]}
      onTripChange={onTripChange}
      {...props}
    />,
  );
  return { onTripChange };
}

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.searchMustVisitPlaces.mockResolvedValue({
    items: [{ placeId: "c", name: "Trevi Fountain", location: { lat: 1, lng: 2 }, types: [], hint: "In Rome" }],
    outside: [],
  });
});

async function addTrevi() {
  await userEvent.type(screen.getByPlaceholderText(/Search a sight/), "trevi{Enter}");
}

describe("MustVisitSection", () => {
  it("lists each place with who added it, and offers Remove only on your own", () => {
    renderSection();
    expect(screen.getByText("Colosseum")).toBeInTheDocument();
    expect(screen.getByText("Added by me_user")).toBeInTheDocument();
    expect(screen.getByText("Added by dylan_w")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Colosseum" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove Pantheon" })).not.toBeInTheDocument();
  });

  it("offers Remove on a place the group voted for only to the owner, not even to the member whose vote decided it", () => {
    const voted = place({ placeId: "v", name: "Trevi Fountain", addedBy: "me", addedByVote: true });
    renderSection({ trip: tripWith([MINE, voted]) });
    expect(screen.getByRole("button", { name: "Remove Colosseum" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove Trevi Fountain" })).not.toBeInTheDocument();
    expect(screen.getByText("Picked by group vote (deciding vote: me_user)")).toBeInTheDocument();
  });

  it("explains that only the owner can remove a group pick when the server refuses", async () => {
    api.removeTripMustVisit.mockRejectedValue(new ApiError(403, "not_your_must_visit", "picked by group vote", null));
    const voted = place({ placeId: "v", name: "Trevi Fountain", addedBy: "other", addedByVote: true });
    renderSection({ trip: tripWith([voted]), currentUserId: "owner-uid", isOwner: true });
    await userEvent.click(screen.getByRole("button", { name: "Remove Trevi Fountain" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The group voted for Trevi Fountain, so only the trip's owner can remove it.",
    );
  });

  it("the trip's owner gets Remove on everyone's places", () => {
    renderSection({ currentUserId: "owner-uid", isOwner: true });
    expect(screen.getByRole("button", { name: "Remove Colosseum" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Pantheon" })).toBeInTheDocument();
    expect(screen.getByText(/the trip's owner can remove any/)).toBeInTheDocument();
  });

  it("shows a loading state until the trip has loaded", () => {
    renderSection({ trip: null });
    expect(screen.getByText(/Loading must-visit places/)).toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/Search a sight/)).not.toBeInTheDocument();
  });

  it("shows an empty state", () => {
    renderSection({ trip: tripWith([]) });
    expect(screen.getByText("No must-visit places yet. Search above to add one.")).toBeInTheDocument();
  });

  it("in a read-only view shows the list with no search, no Remove and no hint", () => {
    renderSection({ canEdit: false });
    expect(screen.getByText("Pantheon")).toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/Search a sight/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Remove/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/apply the next time/)).not.toBeInTheDocument();
  });

  it("says changes apply the next time the plan is generated, and points to the header's Regenerate", () => {
    renderSection();
    expect(
      screen.getByText(
        "Changes apply the next time the plan is generated. Use Regenerate at the top of the page, then Save & regenerate.",
      ),
    ).toBeInTheDocument();
  });

  it("adds a searched place through the add route and hands the new trip on", async () => {
    const updated = tripWith([MINE, THEIRS, place({ placeId: "c", name: "Trevi Fountain" })], 4);
    api.addTripMustVisit.mockResolvedValue(updated);
    const { onTripChange } = renderSection();
    await addTrevi();
    await waitFor(() => expect(onTripChange).toHaveBeenCalledWith(updated));
    expect(api.addTripMustVisit).toHaveBeenCalledWith("t1", { placeId: "c", name: "Trevi Fountain" });
  });

  it("shows who already added a place when the server says it exists", async () => {
    api.addTripMustVisit.mockRejectedValue(
      new ApiError(400, "must_visit_exists", "Already added by dylan_w.", "mustVisit"),
    );
    const { onTripChange } = renderSection();
    await addTrevi();
    expect(await screen.findByRole("alert")).toHaveTextContent("Already added by dylan_w.");
    expect(onTripChange).not.toHaveBeenCalled();
  });

  it("marks a place already on the list as added by whoever added it, in the search results", async () => {
    api.searchMustVisitPlaces.mockResolvedValue({
      items: [{ placeId: "b", name: "Pantheon", location: { lat: 1, lng: 2 }, types: [], hint: "In Rome" }],
      outside: [],
    });
    renderSection();
    await userEvent.type(screen.getByPlaceholderText(/Search a sight/), "pantheon");
    expect(await screen.findByText("Already added by dylan_w")).toBeInTheDocument();
    expect(api.addTripMustVisit).not.toHaveBeenCalled();
  });

  it("removes your own place by its entry id", async () => {
    const updated = tripWith([THEIRS], 5);
    api.removeTripMustVisit.mockResolvedValue(updated);
    const { onTripChange } = renderSection();
    await userEvent.click(screen.getByRole("button", { name: "Remove Colosseum" }));
    await waitFor(() => expect(onTripChange).toHaveBeenCalledWith(updated));
    expect(api.removeTripMustVisit).toHaveBeenCalledWith("t1", "id-a");
  });

  it("explains a refused removal (403 not_your_must_visit) by naming who can do it", async () => {
    api.removeTripMustVisit.mockRejectedValue(new ApiError(403, "not_your_must_visit", "Only the person who added...", null));
    // An older entry has no addedBy, so it looks removable; the server knows it is the owner's.
    renderSection({ trip: tripWith([place({ placeId: "z", name: "Old Bridge", addedBy: null, addedByUsername: "olive" })]) });
    await userEvent.click(screen.getByRole("button", { name: "Remove Old Bridge" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only olive or the trip's owner can remove Old Bridge. Ask one of them to remove it.");
  });

  it("shows no error for a 409: the page reports it and loads the latest trip", async () => {
    api.removeTripMustVisit.mockRejectedValue(new ApiError(409, "trip_conflict", "updated by someone else", null, 9));
    renderSection();
    await userEvent.click(screen.getByRole("button", { name: "Remove Colosseum" }));
    await waitFor(() => expect(api.removeTripMustVisit).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("lists what the plan couldn't fit, only for places still on the list", () => {
    const results: MustVisitResult[] = [
      { placeId: "a", name: "Colosseum", status: "scheduled", plannedPlaceId: "a" },
      { placeId: "b", name: "Pantheon", status: "unscheduled", reason: "closed_on_trip_dates", reasonText: "It's closed on every day of the trip." },
      { placeId: "gone", name: "Removed Place", status: "unscheduled", reason: "no_room", reasonText: "No day had room for it." },
    ];
    renderSection({ results });
    const unfit = within(screen.getByRole("region", { name: "Couldn't fit" }));
    expect(unfit.getByText("Pantheon")).toBeInTheDocument();
    expect(unfit.getByText("It's closed on every day of the trip.")).toBeInTheDocument();
    expect(unfit.queryByText("Removed Place")).not.toBeInTheDocument();
    expect(unfit.queryByText("Colosseum")).not.toBeInTheDocument();
  });

  it("has no Couldn't fit list when everything fit", () => {
    renderSection({ results: [{ placeId: "a", name: "Colosseum", status: "scheduled" }] });
    expect(screen.queryByRole("region", { name: "Couldn't fit" })).not.toBeInTheDocument();
  });
});

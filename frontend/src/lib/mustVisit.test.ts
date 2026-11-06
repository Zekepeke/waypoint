import { describe, expect, it } from "vitest";

import type { MustVisitPlace, MustVisitResult } from "@/lib/api";
import { couldntFit, mustVisitAdder, mustVisitBlockMessage, mustVisitStopGuard } from "@/lib/mustVisit";

const LIST: MustVisitPlace[] = [
  { placeId: "osm_1", name: "Sagrada Familia", addedBy: "me", addedByUsername: "me_user" },
  { placeId: "osm_2", name: "Park Guell", addedBy: "other", addedByUsername: "dylan_w" },
];
const RESULTS: MustVisitResult[] = [
  { placeId: "osm_2", name: "Park Guell", status: "scheduled", plannedPlaceId: "wd_Q9" },
];

describe("mustVisitAdder", () => {
  it("ties a stop to its entry by the id it was planned under, which can differ from the picked id", () => {
    expect(mustVisitAdder({ name: "Park Guell", placeId: "wd_Q9" }, LIST, RESULTS, "me")).toEqual({
      mine: false,
      username: "dylan_w",
    });
  });

  it("falls back to the entry's own id, then to its name", () => {
    expect(mustVisitAdder({ name: "x", placeId: "osm_2" }, LIST, [], "me").username).toBe("dylan_w");
    expect(mustVisitAdder({ name: "  park guell ", placeId: "nope" }, LIST, [], "me").username).toBe("dylan_w");
  });

  it("is the user's own for their entry and for an entry with no adder", () => {
    expect(mustVisitAdder({ name: "Sagrada Familia", placeId: "osm_1" }, LIST, [], "me")?.mine).toBe(true);
    expect(mustVisitAdder({ name: "Old" }, [{ placeId: "o", name: "Old" }], [], "me")?.mine).toBe(true);
  });

  // Removing an entry doesn't re-plan, so its stop can still be flagged must-visit with no entry behind it.
  it("is null for a stop whose entry was removed, so nobody is told to ask anyone or to remove a missing entry", () => {
    const afterRemoval = LIST.filter((place) => place.placeId !== "osm_2");
    expect(mustVisitAdder({ name: "Park Guell", placeId: "wd_Q9" }, afterRemoval, RESULTS, "me")).toBeNull();
    expect(mustVisitAdder({ name: "Park Guell", placeId: "wd_Q9" }, [], RESULTS, "me")).toBeNull();
  });

  it("is null in an older plan with no results when no entry matches by id or name", () => {
    expect(mustVisitAdder({ name: "Park Guell (Gaudi)", placeId: "wd_Q9" }, LIST, [], "me")).toBeNull();
  });

  it("does not match a stop to a different place's entry", () => {
    expect(mustVisitAdder({ name: "Somewhere Else", placeId: "osm_77" }, LIST, RESULTS, "me")).toBeNull();
  });

  it("uses the current username the backend sent", () => {
    const renamed = [{ ...LIST[1], addedByUsername: "dylan_new" }];
    expect(mustVisitAdder({ name: "Park Guell", placeId: "osm_2" }, renamed, [], "me").username).toBe("dylan_new");
  });
});

describe("mustVisitBlockMessage", () => {
  const stop = { name: "Park Guell" };
  it("keeps the existing wording on your own entry", () => {
    expect(mustVisitBlockMessage({ mine: true, username: "" }, stop, "own wording")).toBe("own wording");
  });
  it("tells you to ask the person who added another member's", () => {
    expect(mustVisitBlockMessage({ mine: false, username: "dylan_w" }, stop, "own wording")).toBe(
      "Park Guell is a must-visit place. Ask dylan_w to remove it.",
    );
  });
});

describe("couldntFit", () => {
  it("keeps unscheduled results whose place is still on the list", () => {
    const results: MustVisitResult[] = [
      { placeId: "osm_1", name: "a", status: "unscheduled", reason: "no_room" },
      { placeId: "osm_2", name: "b", status: "scheduled" },
      { placeId: "gone", name: "c", status: "unscheduled", reason: "no_room" },
    ];
    expect(couldntFit(results, LIST).map((r) => r.name)).toEqual(["a"]);
  });
});

describe("mustVisitStopGuard", () => {
  const OWN = "own wording";
  const stop = (over = {}) => ({ name: "Park Guell", placeId: "wd_Q9", mustVisit: true, ...over });

  it("guards a flagged stop with a current entry: the existing wording for yours, ask-them for another member's", () => {
    expect(mustVisitStopGuard(stop({ name: "Sagrada Familia", placeId: "osm_1" }), LIST, [], "me", OWN)).toBe(OWN);
    expect(mustVisitStopGuard(stop(), LIST, RESULTS, "me", OWN)).toBe(
      "Park Guell is a must-visit place. Ask dylan_w to remove it.",
    );
  });

  it("tells anyone but the owner that only the owner can remove a place the group voted for", () => {
    const voted = LIST.map((place) => (place.placeId === "osm_2" ? { ...place, addedBy: "me", addedByVote: true } : place));
    expect(mustVisitStopGuard(stop(), voted, RESULTS, "me", OWN)).toBe(
      "Park Guell is a must-visit the group voted for. Only the trip's owner can remove it.",
    );
    expect(mustVisitStopGuard(stop(), voted, RESULTS, "owner-uid", OWN, true)).toBe(OWN);
  });

  it("gives the trip's owner the own-entry wording for every member's must-visit", () => {
    expect(mustVisitStopGuard(stop(), LIST, RESULTS, "owner-uid", OWN, true)).toBe(OWN);
  });

  it("does not guard a flagged stop once its entry is removed, and never says to ask anyone", () => {
    const afterRemoval = LIST.filter((place) => place.placeId !== "osm_2");
    expect(mustVisitStopGuard(stop(), afterRemoval, RESULTS, "me", OWN)).toBeNull();
    expect(mustVisitStopGuard(stop(), [], [], "me", OWN)).toBeNull();
  });

  it("does not guard a stop that was never flagged, even if a same-named entry exists", () => {
    expect(mustVisitStopGuard(stop({ mustVisit: false }), LIST, RESULTS, "me", OWN)).toBeNull();
    expect(mustVisitStopGuard(stop({ mustVisit: undefined }), LIST, RESULTS, "me", OWN)).toBeNull();
  });

  it("does not guard in an older plan with no results when no entry matches", () => {
    expect(mustVisitStopGuard(stop({ name: "Park Guell (Gaudi)" }), LIST, [], "me", OWN)).toBeNull();
  });
});

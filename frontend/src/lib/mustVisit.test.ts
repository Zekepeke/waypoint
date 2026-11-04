import { describe, expect, it } from "vitest";

import type { MustVisitPlace, MustVisitResult } from "@/lib/api";
import { couldntFit, mustVisitAdder, mustVisitBlockMessage } from "@/lib/mustVisit";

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

  it("is the user's own for their entry, for an entry with no adder, and for a stop with no entry", () => {
    expect(mustVisitAdder({ name: "Sagrada Familia", placeId: "osm_1" }, LIST, [], "me").mine).toBe(true);
    expect(mustVisitAdder({ name: "Else", placeId: "x" }, LIST, [], "me").mine).toBe(true);
    expect(mustVisitAdder({ name: "Old" }, [{ placeId: "o", name: "Old" }], [], "me").mine).toBe(true);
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

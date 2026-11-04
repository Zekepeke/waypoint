import { describe, expect, it } from "vitest";

import { cycleState, stateOf, toggleState } from "@/lib/includeExclude";

describe("include / exclude choices", () => {
  const none = { included: [], excluded: [] };

  it("cycles include, exclude, off", () => {
    const once = cycleState("Hostel", none);
    expect(stateOf("Hostel", once)).toBe("include");
    const twice = cycleState("Hostel", once);
    expect(twice).toEqual({ included: [], excluded: ["Hostel"] });
    expect(stateOf("Hostel", cycleState("Hostel", twice))).toBe("off");
  });

  it("is never both: excluding an included kind takes it out of the included ones", () => {
    const lists = toggleState("Motel", "exclude", { included: ["Motel", "Hotel"], excluded: [] });
    expect(lists).toEqual({ included: ["Hotel"], excluded: ["Motel"] });
    expect(toggleState("Motel", "exclude", lists)).toEqual({ included: ["Hotel"], excluded: [] });
  });
});

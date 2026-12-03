import { describe, expect, it } from "vitest";

import type { PlanDayReason } from "@/lib/api";
import { clock12, reasonText, reasonTexts, shortDate } from "@/lib/dayReasons";

const moved: PlanDayReason = { code: "rain_moved", params: { from: "2026-12-05", to: "2026-12-06", chance: 90 } };

describe("dayReasons", () => {
  it("words each code in one short sentence", () => {
    expect(reasonText(moved, "2026-12-05")).toBe("Outdoor day moved to Sun, Dec 6, a drier date.");
    expect(reasonText(moved, "2026-12-06")).toBe("Outdoor day moved here from Sat, Dec 5, when rain is likely.");
    expect(reasonText({ code: "rain_indoor_hours", params: { from: "10:00", to: "17:00" } })).toBe(
      "Outdoor stops kept out of the rain from 10 AM to 5 PM."
    );
    expect(reasonText({ code: "must_visit_in_rain", params: { place: "Park Güell" } })).toBe(
      "Park Güell stays in the plan even though rain is likely."
    );
    expect(reasonText({ code: "sunset", params: { time: "16:31" } })).toBe("Outdoor stops end before sunset at 4:31 PM.");
    expect(reasonText({ code: "typical_weather" })).toBe("Planned with typical weather for this time of year.");
    expect(reasonText({ code: "regenerated", params: { pace: "relaxed", indoor_only: true } })).toBe(
      "Day rebuilt at a relaxed pace, indoors only."
    );
    expect(reasonText({ code: "regenerated", params: { pace: "default", indoor_only: false } })).toBe(
      "Day rebuilt around your settings."
    );
  });

  it("never uses an em dash", () => {
    const all: PlanDayReason[] = [
      moved,
      { code: "rain_indoor_hours", params: { from: "10:00", to: "17:00" } },
      { code: "must_visit_in_rain", params: { place: "X" } },
      { code: "sunset", params: { time: "16:31" } },
      { code: "typical_weather" },
      { code: "regenerated", params: { pace: "relaxed", indoor_only: false } },
    ];
    for (const day of ["2026-12-05", "2026-12-06"]) {
      for (const text of reasonTexts(all, day)) expect(text).not.toContain("—");
    }
  });

  it("skips what it can't word and says each thing once", () => {
    expect(reasonText({ code: "sunset", params: {} })).toBeNull();
    expect(reasonText({ code: "seasonal_lean" as PlanDayReason["code"] })).toBeNull();
    expect(reasonTexts([{ code: "typical_weather" }, { code: "typical_weather" }])).toHaveLength(1);
    expect(reasonTexts(undefined)).toEqual([]);
  });

  it("formats times and dates the same everywhere", () => {
    expect([clock12("00:05"), clock12("12:00"), clock12("09:30"), clock12("bad")]).toEqual(["12:05 AM", "12 PM", "9:30 AM", null]);
    expect([shortDate("2026-01-01"), shortDate("2026-1-1")]).toEqual(["Thu, Jan 1", null]);
  });
});

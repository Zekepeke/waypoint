import { describe, expect, it } from "vitest";

import { hiddenDayLabel, isHiddenDate } from "@/lib/hiddenDates";

describe("hiddenDayLabel", () => {
  it.each([
    ["2000-01-03", "Day 1"],
    ["2000-01-12", "Day 10"],
    ["2000-02-02T17:45:00", "Day 31"],
  ])("%s is %s", (iso, label) => {
    expect(hiddenDayLabel(iso)).toBe(label);
  });

  it("leaves real dates alone", () => {
    expect(hiddenDayLabel("2026-06-01")).toBeNull();
    expect(hiddenDayLabel("1999-12-31")).toBeNull();
    expect(hiddenDayLabel(null)).toBeNull();
    expect(isHiddenDate("not a date")).toBe(false);
  });
});

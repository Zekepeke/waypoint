import { describe, expect, it } from "vitest";

import { getRegionBucket } from "@/lib/regionBucket";

describe("getRegionBucket", () => {
  it.each([
    // Read as US states or Hawaii before: ", Sc" (Scotland), ", Wa" (Wales), ", Ca" (Catalonia), " Hi" (Hill).
    ["Glasgow, Scotland, United Kingdom", "eurasia"],
    ["Glasgow, SCT, United Kingdom", "eurasia"],
    ["London, England, United Kingdom", "eurasia"],
    ["Cardiff, Wales, United Kingdom", "eurasia"],
    ["Notting Hill, London", "eurasia"],
    ["Barcelona, Catalonia, Spain", "eurasia"],
    ["Washington, Tyne and Wear, United Kingdom", "eurasia"],
    ["Paris, TX", "north_america"],
    ["London, ON, Canada", "north_america"],
    ["Seattle, WA", "north_america"],
    ["Honolulu, HI", "hawaii"],
    ["Prague, Czechia", null],
  ])("%s is %s", (name, region) => {
    expect(getRegionBucket(name)).toBe(region);
  });
});

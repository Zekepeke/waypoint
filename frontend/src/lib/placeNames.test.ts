import { describe, expect, it } from "vitest";

import { shortPlaces } from "@/lib/placeNames";

describe("shortPlaces", () => {
  it.each([
    ["San Diego, CA, United States of America → Seattle, WA, United States of America", "San Diego → Seattle"],
    ["Palermo, SIC, Italy → Milan, LOM, Italy", "Palermo → Milan"],
    ["Florence → Naples", "Florence → Naples"],
    ["Glasgow, Scotland, United Kingdom", "Glasgow, UK"],
    ["Cancún, ROO, Mexico", "Cancún, Mexico"],
    ["New York, NY, United States of America", "New York, USA"],
    ["Chicago, Illinois", "Chicago, Illinois"],
    ["Kyoto", "Kyoto"],
  ])("%s -> %s", (summary, short) => {
    expect(shortPlaces(summary)).toBe(short);
  });
});

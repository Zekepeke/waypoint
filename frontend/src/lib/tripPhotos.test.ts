import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { premadeContent } from "@/lib/premadeTrips";
import { needsCredit, tripPhotos } from "@/lib/tripPhotos";

describe("premade trip photos", () => {
  it("has a photo on disk, with its license and source, for every premade trip", () => {
    for (const { slug } of premadeContent) {
      const photo = tripPhotos[slug];
      expect(photo, slug).toBeDefined();
      expect(fs.existsSync(path.join(process.cwd(), "public", photo.src)), photo.src).toBe(true);
      expect(photo.credit.length, slug).toBeGreaterThan(0);
      expect(photo.license, slug).toMatch(/^(CC0|CC BY|Public domain)/);
      expect(photo.source, slug).toMatch(/^https:\/\/commons\.wikimedia\.org\/wiki\/File:/);
    }
  });

  it("asks for a credit on the card only where the license requires one", () => {
    expect(needsCredit(tripPhotos.yosemite)).toBe(true);
    expect(needsCredit(tripPhotos["mexico-city"])).toBe(true);
    expect(needsCredit(tripPhotos.italy)).toBe(true); // CC BY: the photographer is named
    expect(needsCredit(tripPhotos.lisbon)).toBe(true);
    expect(needsCredit(tripPhotos.kyoto)).toBe(false); // CC0
    expect(needsCredit(tripPhotos.route66)).toBe(false);
  });
});

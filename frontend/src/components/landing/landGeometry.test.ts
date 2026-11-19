import { describe, expect, it } from "vitest";

import { FRAMES, HANDOFF, VIEW_H, geometry, ridgeRise, skyPath } from "@/components/landing/landGeometry";

/** The rendered scale of the ridges' viewBox: the land is as wide as the window, but never narrower than 1400 (700 on phones). */
const scale = (vw: number) => Math.max(vw, vw < 640 ? 700 : 1400) / 1400;

describe("ridgeRise", () => {
  it("is taller than the frame's average reveal, since the relief stands above the average", () => {
    for (const [vw, vh] of [[1440, 900], [1280, 720], [375, 812]]) {
      const rise = ridgeRise(FRAMES.trips, scale(vw), vh);
      expect(rise).toBeGreaterThan(FRAMES.trips.reveal! * vh);
      expect(rise).toBeLessThan(FRAMES.trips.reveal! * vh + 60 * scale(vw));
    }
  });

  it("matches the tallest crest the drawn geometry reaches", () => {
    const g = geometry(FRAMES.trips, FRAMES.trips, 0, 0, scale(1280), 720);
    expect((VIEW_H - g.farTop) * scale(1280)).toBeLessThanOrEqual(ridgeRise(FRAMES.trips, scale(1280), 720) + 0.001);
  });
});

describe("skyPath", () => {
  it("moves steadily along the line with no jumps, whatever is on the page", () => {
    let last = skyPath(0);
    for (let s = 0.01; s <= 1; s += 0.01) {
      const now = skyPath(s);
      expect(now.p).toBeGreaterThanOrEqual(last.p);
      expect(now.p - last.p).toBeLessThan(0.013); // the same step for the same scroll
      expect(Math.abs(now.fade - last.fade)).toBeLessThan(0.3);
      last = now;
    }
    expect(skyPath(HANDOFF).p).toBe(1);
  });
});

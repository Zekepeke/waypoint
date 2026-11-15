import { describe, expect, it } from "vitest";

import { FRAMES, HANDOFF, SET_DEPTH, VIEW_H, geometry, ridgeRise, skyArc } from "@/components/landing/landGeometry";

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

describe("skyArc", () => {
  it("rises from below the horizon, peaks mid-page and sets at the handoff point", () => {
    expect(skyArc(0)).toEqual({ p: 0, h: 0, below: SET_DEPTH });
    expect(skyArc(HANDOFF / 2).h).toBeCloseTo(1);
    expect(skyArc(HANDOFF / 2).below).toBe(0);
    expect(skyArc(HANDOFF).p).toBe(1);
    expect(skyArc(HANDOFF).below).toBeCloseTo(SET_DEPTH);
  });

  it("moves steadily left to right with no jumps, whatever is on the page", () => {
    let last = skyArc(0);
    for (let s = 0.01; s <= HANDOFF; s += 0.01) {
      const now = skyArc(s);
      expect(now.p).toBeGreaterThan(last.p);
      expect(Math.abs(now.h - last.h)).toBeLessThan(0.05);
      expect(Math.abs(now.below - last.below)).toBeLessThan(0.2);
      last = now;
    }
  });
});

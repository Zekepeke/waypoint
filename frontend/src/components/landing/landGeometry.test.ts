import { describe, expect, it } from "vitest";

import { FRAMES, VIEW_H, clearOf, geometry, ridgeRise } from "@/components/landing/landGeometry";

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

describe("clearOf", () => {
  const bounds = { l: 0, t: 80, r: 1280, b: 720 };
  const heading = { l: 64, t: 240, r: 620, b: 360 };

  it("leaves a disc that is already clear where it is", () => {
    expect(clearOf(900, 400, 24, [heading], 12, bounds)).toEqual([900, 400]);
  });

  it("slides a disc over the heading beside it, not down behind the cards", () => {
    const [x, y] = clearOf(300, 330, 24, [heading], 12, bounds);
    expect(x).toBeGreaterThanOrEqual(620 + 12 + 24); // past the heading's right edge, its padding and the disc's radius
    expect(y).toBe(330);
  });

  it("goes below when there is no room beside (a heading that spans the screen)", () => {
    const wide = { l: 0, t: 200, r: 375, b: 330 };
    const [x, y] = clearOf(100, 280, 24, [wide], 12, { l: 0, t: 60, r: 375, b: 812 });
    expect(x).toBe(100);
    expect(y).toBeGreaterThanOrEqual(330 + 12 + 24);
  });

  it("moves along both axes when the open sky is up and to the side (over the heading, behind the cards)", () => {
    const cards = { l: 64, t: 389, r: 1280, b: 700 };
    const [x, y] = clearOf(300, 450, 24, [heading, cards, { l: 730, t: 255, r: 1216, b: 360 }], 12, bounds);
    expect(x).toBeGreaterThanOrEqual(620 + 12 + 24); // beside the heading
    expect(y).toBeLessThanOrEqual(389 - 12 - 24); // above the cards
    expect(x + 24 + 12).toBeLessThanOrEqual(730); // short of the filters
  });

  it("stays put when nowhere is clear", () => {
    const everything = { l: 0, t: 0, r: 1280, b: 720 };
    expect(clearOf(300, 300, 24, [everything], 0, bounds)).toEqual([300, 300]);
  });
});

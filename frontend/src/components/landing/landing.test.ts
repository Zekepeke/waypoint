import { describe, expect, it } from "vitest";

import {
  FRAMES,
  STOP_X,
  VIEW_H,
  XS,
  HANDOFF,
  finaleRise,
  geometry,
  locate,
  parseColor,
  profile,
  sunAt,
  upsample,
  yAt,
  type Station,
} from "@/components/landing/landGeometry";
import {
  BEATS,
  BEAT_MS,
  PLACES,
  STEP_START,
  dayStops,
  fitView,
  project,
  stepBeats,
  tourState,
  walkMinutes,
  type LonLat,
} from "@/components/landing/plannerDemo";

describe("landscape geometry", () => {
  it("keeps the hero's ridges exactly as drawn", () => {
    const g = geometry(FRAMES.hero, FRAMES.hero, 0, 0, 1, 900);
    // The far ridge's original vertices survive upsampling, including the tallest peak.
    expect(g.far).toContain("L846 150");
    expect(g.far).toContain("L420 170");
    // Stops sit on the original route.
    expect(g.stops.map(([x, y]) => [x, Math.round(y)])).toEqual([[360, 318], [640, 340], [940, 300], [1260, 290]]);
  });

  it("samples every shape at the same x positions so they can morph", () => {
    for (const shape of ["peaks", "hills", "coast", "golden"] as const) {
      const p = profile(shape, 1.3);
      expect(p.far).toHaveLength(XS.far.length);
      expect(p.mid).toHaveLength(XS.mid.length);
      expect(p.near).toHaveLength(XS.near.length);
      expect(p.route).toHaveLength(XS.route.length);
    }
  });

  it("upsamples without moving the outline", () => {
    const pts = upsample([[0, 0], [10, 20]], 4);
    expect(pts).toEqual([[0, 0], [2.5, 5], [5, 10], [7.5, 15], [10, 20]]);
  });

  it("looks up y on a polyline", () => {
    expect(yAt([0, 10, 20], [0, 10, 30], 15)).toBe(20);
    expect(yAt([0, 10], [5, 7], -3)).toBe(5);
    expect(yAt([0, 10], [5, 7], 99)).toBe(7);
  });

  it("sinks the land so its crest meets the frame's reveal", () => {
    // 1 px per viewBox unit and a 1000 px viewport: a 0.13 reveal puts the far crest's mean at y = 270.
    const g = geometry(FRAMES.trips, FRAMES.trips, 0, 0, 1, 1000);
    const ys = [...g.far.matchAll(/L[\d.]+ ([\d.-]+)/g)].map((m) => Number(m[1])).slice(0, -1);
    const mean = ys.reduce((s, y) => s + y, 0) / ys.length;
    expect(Math.abs(mean - (VIEW_H - 130))).toBeLessThan(1);
  });

  it("keeps every ridge, the route and its stops on screen in the sunk scenes", () => {
    // A 1440 x 900 window: the 1400-wide viewBox renders at 1440 / 1400 px per unit.
    const px = 1440 / 1400;
    for (const name of ["trips", "planner", "crew"] as const) {
      const g = geometry(FRAMES[name], FRAMES[name], 0, 0.7, px, 900);
      for (const [, y] of g.stops) {
        // A pin is 2rem across, so its center needs 16px of room above the bottom edge.
        expect(VIEW_H - y).toBeGreaterThan(16 / px);
      }
    }
  });

  it("finds the frames around a scroll position, eased", () => {
    const stations: Station[] = [
      { y: 0, frame: "hero" },
      { y: 100, frame: "trips" },
      { y: 300, frame: "trips" },
      { y: 400, frame: "planner" },
    ];
    expect(locate(stations, -20)).toEqual({ a: "hero", b: "hero", t: 0 });
    expect(locate(stations, 50)).toEqual({ a: "hero", b: "trips", t: 0.5 });
    expect(locate(stations, 200)).toMatchObject({ a: "trips", b: "trips" });
    expect(locate(stations, 999)).toEqual({ a: "planner", b: "planner", t: 0 });
  });

  it("hands the sky over to the closing body as the travelling one sets", () => {
    expect(finaleRise(HANDOFF)).toBe(0);
    expect(finaleRise(HANDOFF + 0.001)).toBeGreaterThan(0);
    expect(finaleRise(1)).toBe(1);
  });

  it("rides the sun up above the trips heading, then arcs it down to where the closing body rests", () => {
    // A 900px-tall screen; the heading's top at y 1000 on the page; the moon's spot at x 1170.
    const path = { x0: 100, xApex: 640, riding: 1000 - 50, startY: 900, apexY: 180, lift: 70, endX: 1170, endY: 990, end: 3000 };
    // Riding: it keeps its place just above the heading as the page scrolls, drifting right as it climbs.
    expect(sunAt(50, path)).toEqual({ x: 100, y: 900 });
    expect(sunAt(400, path).y).toBe(550);
    expect(sunAt(400, path).x).toBeGreaterThan(100);
    expect(sunAt(770, path)).toEqual({ x: 640, y: 180 }); // the top of the climb, clear of the heading
    // Then over and down: higher than where it started its arc on the way, and set below the screen under the spot.
    expect(sunAt(1200, path).y).toBeLessThan(180);
    expect(sunAt(3000, path)).toEqual({ x: 1170, y: 990 });
    expect(sunAt(3500, path)).toEqual({ x: 1170, y: 990 });
    // No jumps anywhere along the way.
    let last = sunAt(0, path);
    for (let y = 10; y <= 3200; y += 10) {
      const now = sunAt(y, path);
      expect(Math.hypot(now.x - last.x, now.y - last.y)).toBeLessThan(20); // 10px of scroll: up 10, and right as it climbs
      last = now;
    }
  });

  it("parses token colors", () => {
    expect(parseColor(" #12291f")).toEqual([18, 41, 31]);
    expect(parseColor("rgb(238 235 221 / 94%)")).toEqual([238, 235, 221]);
  });

  it("puts a stop over each route x", () => {
    const g = geometry(FRAMES.crew, FRAMES.final, 0.5, 2, 1.03, 900);
    expect(g.stops.map(([x]) => x)).toEqual(STOP_X);
  });
});

describe("planner tour", () => {
  it("walks from one stop to the full day", () => {
    expect(tourState(0)).toMatchObject({ step: 0, shown: 1, selected: null, chat: 0, added: false });
    expect(tourState(3)).toMatchObject({ step: 0, shown: 4 });
    expect(tourState(4)).toMatchObject({ step: 1, selected: "jeronimos" });
    expect(tourState(5)).toMatchObject({ step: 2, swapOpen: true, swapped: false });
    expect(tourState(6)).toMatchObject({ step: 2, swapOpen: false, swapped: true });
    expect(tourState(7)).toMatchObject({ step: 3, chat: 1, added: false });
    expect(tourState(BEATS - 1)).toMatchObject({ step: 3, chat: 2, added: true });
    expect(tourState(BEATS + 5)).toEqual(tourState(BEATS - 1));
  });

  it("times every beat and starts each step where its state begins", () => {
    expect(BEAT_MS).toHaveLength(BEATS);
    STEP_START.forEach((first, step) => {
      expect(tourState(first).step).toBe(step);
      if (first > 0) expect(tourState(first - 1).step).toBe(step - 1);
      const [lo, hi] = stepBeats(step);
      expect(lo).toBe(first);
      expect(tourState(hi).step).toBe(step);
    });
  });

  it("swaps the tower for the Padrão and moves the afternoon up", () => {
    const before = dayStops(tourState(5));
    const after = dayStops(tourState(6));
    expect(before.map((s) => s.place.id)).toEqual(["jeronimos", "pasteis", "tower", "maat"]);
    expect(after.map((s) => s.place.id)).toEqual(["jeronimos", "pasteis", "padrao", "maat"]);
    expect(after[3].time < before[3].time).toBe(true);
    expect(dayStops(tourState(9)).at(-1)?.place.id).toBe("lxfactory");
  });

  it("works out walking time from the coordinates", () => {
    // Jerónimos to Pastéis de Belém is about 300 m apart.
    expect(walkMinutes(PLACES.jeronimos, PLACES.pasteis)).toBeGreaterThanOrEqual(3);
    expect(walkMinutes(PLACES.jeronimos, PLACES.pasteis)).toBeLessThanOrEqual(6);
  });

  it("fits every point inside the padded map", () => {
    const size = { w: 600, h: 500, pad: [60, 40, 220, 40] as [number, number, number, number] };
    const points: LonLat[] = Object.values(PLACES).map((p) => [p.lon, p.lat]);
    const view = fitView(points, size);
    for (const pt of points) {
      const [x, y] = project(pt, view, size);
      expect(x).toBeGreaterThanOrEqual(40 - 0.5);
      expect(x).toBeLessThanOrEqual(600 - 40 + 0.5);
      expect(y).toBeGreaterThanOrEqual(60 - 0.5);
      expect(y).toBeLessThanOrEqual(500 - 220 + 0.5);
    }
  });
});

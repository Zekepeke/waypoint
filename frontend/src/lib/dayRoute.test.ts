import { describe, expect, it } from "vitest";

import {
  buildDaySequence,
  coversEnds,
  haversineKm,
  pointAtKm,
  sliceRouteByKm,
  usesRouteAsDriven,
  type LatLng,
} from "@/lib/dayRoute";

// A round trip west then back: start (35,-100) -> far end (35,-90) -> back. ~910 km each way along latitude 35.
const at = (lng: number, lat = 35): LatLng => ({ lat, lng });
const out: LatLng[] = Array.from({ length: 101 }, (_, i) => at(-100 + i * 0.1));
const back: LatLng[] = Array.from({ length: 100 }, (_, i) => at(-90 - (i + 1) * 0.1, 35.3));
const route = [...out, ...back];
const total = 1820;
const near = (a: LatLng | undefined, b: LatLng, km = 25) => expect(a && haversineKm(a, b)).toBeLessThan(km);

describe("pointAtKm / sliceRouteByKm", () => {
  it("finds the start, the end, and a point in between by distance along the road", () => {
    near(pointAtKm(route, 0, total)!, route[0], 1);
    near(pointAtKm(route, total, total)!, route[route.length - 1], 1);
    near(pointAtKm(route, 455, total)!, at(-95), 30); // about a quarter of the way
    expect(pointAtKm([route[0]], 10, total)).toBeNull();
  });

  it("a stretch starting at 0 begins at the first point of the route", () => {
    const first = sliceRouteByKm(route, 0, 500, total);
    near(first[0], route[0], 1);
    expect(first.length).toBeGreaterThan(10);
  });
});

describe("a driving day's line", () => {
  it("the first day starts at the origin even when its first stop is hours down the road", () => {
    const seq = buildDaySequence({
      pins: [at(-97), at(-96)], span: { fromKm: 0, toKm: 500, totalKm: total }, route, isFirstDay: true,
      destinationTrip: false,
    });
    near(seq[0], route[0], 1); // the origin, not the first stop
    near(seq[seq.length - 1], at(-94.4), 30); // and it ends where the day's drive ends (500 km along)
  });

  it("a middle day starts at last night's hotel and ends at tonight's", () => {
    const hotelBefore = at(-95.02, 35.01);
    const hotelAfter = at(-91.5, 35.02);
    const seq = buildDaySequence({
      pins: [at(-94), at(-93)], hotelBefore, hotelAfter, span: { fromKm: 455, toKm: 800, totalKm: total }, route,
      isFirstDay: false, destinationTrip: false,
    });
    expect(seq[0]).toEqual(hotelBefore);
    expect(seq[seq.length - 1]).toEqual(hotelAfter);
  });

  it("with no hotel the day still starts where the road was left, not at its first stop", () => {
    const seq = buildDaySequence({
      pins: [at(-93), at(-92)], span: { fromKm: 455, toKm: 800, totalKm: total }, route, isFirstDay: false,
      destinationTrip: false,
    });
    near(seq[0], at(-95), 30); // the point 455 km along: last night's town
    expect(haversineKm(seq[0], at(-93))).toBeGreaterThan(100);
  });

  it("a hotel that is nowhere near the end of the day's stretch is a lookup gone wrong and is ignored", () => {
    const wrongHotel = at(-73.4, 41.9); // geocoded to the wrong state
    const seq = buildDaySequence({
      pins: [at(-93)], hotelBefore: wrongHotel, hotelAfter: wrongHotel, span: { fromKm: 455, toKm: 800, totalKm: total },
      route, isFirstDay: false, destinationTrip: false,
    });
    expect(seq).not.toContainEqual(wrongHotel);
    near(seq[0], at(-95), 30);
  });

  it("the last day of a round trip finishes where the route does: back at the start", () => {
    const seq = buildDaySequence({
      pins: [at(-96, 35.3)], hotelBefore: at(-93, 35.3), span: { fromKm: 1500, toKm: total, totalKm: total }, route,
      isFirstDay: false, destinationTrip: false,
    });
    near(seq[seq.length - 1], route[route.length - 1], 2);
    near(seq[seq.length - 1], at(-100, 35.3), 5);
  });

  it("an arrival day ends at the hotel it arrives at", () => {
    const stayHotel = at(-90.05, 35.0);
    const seq = buildDaySequence({
      pins: [at(-92)], span: { fromKm: 800, toKm: 910, totalKm: total }, route, hotelAfter: stayHotel, isFirstDay: false,
      destinationTrip: false,
    });
    expect(seq[seq.length - 1]).toEqual(stayHotel);
  });
});

describe("a day with no stretch of road", () => {
  it("goes from last night's hotel through the stops to tonight's", () => {
    const a = at(-90.03, 35.0);
    const b = at(-90.01, 35.01);
    expect(buildDaySequence({ pins: [at(-90.02, 35.005)], hotelBefore: a, hotelAfter: b, isFirstDay: false,
      destinationTrip: false })).toEqual([a, at(-90.02, 35.005), b]);
  });

  it("a destination trip's day starts and ends at its hotel when it has no earlier night", () => {
    const hotel = at(-90.03, 35.0);
    const seq = buildDaySequence({ pins: [at(-90.02), at(-90.01)], hotelAfter: hotel, isFirstDay: true,
      destinationTrip: true });
    expect(seq[0]).toEqual(hotel);
    expect(seq[seq.length - 1]).toEqual(hotel);
  });

  it("with no hotels it runs from its first stop to its last, or from the origin on a first road day", () => {
    const pins = [at(-90.02), at(-90.0)];
    expect(buildDaySequence({ pins, isFirstDay: false, destinationTrip: false })).toEqual(pins);
    expect(buildDaySequence({ pins, origin: route[0], isFirstDay: true, destinationTrip: false })[0]).toEqual(route[0]);
  });
});

describe("the request", () => {
  it("drops repeated points and keeps both ends when it has to thin a long day", () => {
    const pins = Array.from({ length: 60 }, (_, i) => at(-95 + i * 0.01));
    const seq = buildDaySequence({ pins: [pins[0], pins[0], ...pins], isFirstDay: false, destinationTrip: false });
    expect(seq.length).toBeLessThanOrEqual(20);
    expect(seq[0]).toEqual(pins[0]);
    expect(seq[seq.length - 1]).toEqual(pins[pins.length - 1]);
  });
});


describe("a driving day with no hotel is drawn as the route taken", () => {
  const span = { fromKm: 455, toKm: 800, totalKm: total };
  const base = { span, route, destinationTrip: false };

  it("uses the day's own stretch of the route when neither end has a hotel", () => {
    expect(usesRouteAsDriven({ ...base })).toBe(true);
  });

  it("is routed through the hotels instead when either end has one where the day starts or ends", () => {
    expect(usesRouteAsDriven({ ...base, hotelBefore: at(-95.02, 35.01) })).toBe(false);
    expect(usesRouteAsDriven({ ...base, hotelAfter: at(-91.5, 35.02) })).toBe(false);
  });

  it("a hotel that isn't where the stretch begins or ends doesn't count as a hotel", () => {
    const wrong = at(-73.4, 41.9);
    expect(usesRouteAsDriven({ ...base, hotelBefore: wrong, hotelAfter: wrong })).toBe(true);
  });

  it("is only for days on the road: not a day with no stretch, no route, or a destination trip", () => {
    expect(usesRouteAsDriven({ ...base, span: null })).toBe(false);
    expect(usesRouteAsDriven({ ...base, route: null })).toBe(false);
    expect(usesRouteAsDriven({ ...base, destinationTrip: true })).toBe(false);
  });

  it("the stretch it draws starts and ends where the day does, on the route itself", () => {
    const line = sliceRouteByKm(route, span.fromKm, span.toKm, total);
    near(line[0], pointAtKm(route, span.fromKm, total)!, 1);
    near(line[line.length - 1], pointAtKm(route, span.toKm, total)!, 1);
    const inside = line.slice(1, -1);
    expect(inside.length).toBeGreaterThan(10);
    expect(inside.every((p) => route.some((r) => r.lat === p.lat && r.lng === p.lng))).toBe(true); // the route's own points
  });
});


describe("a routed line has to cover the whole day", () => {
  const wanted = [at(-95), at(-93), at(-91)];

  it("accepts a line that starts and ends where the day does", () => {
    expect(coversEnds([at(-95.01), at(-92), at(-91.01)], wanted)).toBe(true);
  });

  it("rejects one that starts late or ends early: the day would not meet its neighbours", () => {
    expect(coversEnds([at(-93), at(-92), at(-91)], wanted)).toBe(false); // starts hundreds of miles in
    expect(coversEnds([at(-95), at(-94), at(-93)], wanted)).toBe(false); // ends before the day does
  });

  it("has nothing to accept without a real line or a day to cover", () => {
    expect(coversEnds([at(-95)], wanted)).toBe(false);
    expect(coversEnds([at(-95), at(-91)], [at(-95)])).toBe(false);
  });
});

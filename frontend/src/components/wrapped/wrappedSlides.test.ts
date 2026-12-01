import { describe, expect, it } from "vitest";

import type { AlbumPhoto, JournalEntry, PlanDay } from "@/lib/api";
import type { Checkoff, PlaceReview } from "@/lib/travel";

import { selectSlides } from "./selectSlides";
import {
  board,
  busiestCheckoffDay,
  drivenDistance,
  flownDistance,
  groupReviewExtremes,
  journalTotals,
  mostJournaledDay,
  personalReviewExtremes,
  photographedPlaces,
} from "./wrappedStats";

const slide = (id: string, score: number, ...topics: string[]) => ({ id, score, topics });
const ids = (list: { id: string }[]) => list.map((s) => s.id);

describe("selectSlides", () => {
  it("takes the 8 highest scoring, keeping the story's order", () => {
    const pool = Array.from({ length: 12 }, (_, i) => slide(`s${i}`, i, `topic${i}`));
    expect(ids(selectSlides(pool))).toEqual(["s4", "s5", "s6", "s7", "s8", "s9", "s10", "s11"]);
  });

  it("shows fewer than 8 when the trip has fewer", () => {
    expect(ids(selectSlides([slide("a", 50, "x"), slide("b", 60, "y")]))).toEqual(["a", "b"]);
  });

  it("keeps any one topic to 3 while other slides are left", () => {
    const pool = [
      ...[1, 2, 3, 4, 5].map((n) => slide(`photo${n}`, 100 - n, "photos")),
      ...[1, 2, 3, 4, 5].map((n) => slide(`other${n}`, 50 - n, `t${n}`)),
    ];
    const chosen = ids(selectSlides(pool));
    expect(chosen.filter((id) => id.startsWith("photo"))).toEqual(["photo1", "photo2", "photo3"]);
    expect(chosen).toHaveLength(8);
  });

  it("goes past 3 on a topic only when nothing else is left to show", () => {
    const pool = [
      ...[1, 2, 3, 4, 5].map((n) => slide(`photo${n}`, 100 - n, "photos")),
      slide("other", 10, "stats"),
    ];
    expect(ids(selectSlides(pool))).toEqual(["photo1", "photo2", "photo3", "photo4", "photo5", "other"]);
  });

  it("counts a slide against every topic it has", () => {
    const pool = [
      slide("g1", 99, "group", "photos"),
      slide("g2", 98, "group", "reviews"),
      slide("g3", 97, "group", "checkins"),
      slide("g4", 96, "group"),
      slide("s", 1, "stats"),
    ];
    // Room for all five, but the fourth group slide waits until every other slide is in: then it fills the room.
    expect(ids(selectSlides(pool))).toEqual(["g1", "g2", "g3", "g4", "s"]);
    expect(ids(selectSlides(pool, 4))).toEqual(["g1", "g2", "g3", "s"]);
  });
});

const review = (over: Partial<PlaceReview>): PlaceReview => ({
  activityKey: "k", placeName: "Place", day: 1, uid: "me", stars: 5, text: "", createdAt: "", updatedAt: "", ...over,
});

describe("reviews", () => {
  it("finds your best (4+) and worst (3 or less), never the same place", () => {
    const reviews = [
      review({ activityKey: "a", placeName: "Tower", stars: 5, text: "Wow" }),
      review({ activityKey: "b", placeName: "Cafe", stars: 2, text: "Cold coffee" }),
      review({ activityKey: "c", placeName: "Theirs", uid: "sam", stars: 1 }),
    ];
    const { best, worst } = personalReviewExtremes(reviews, "me", true);
    expect(best?.placeName).toBe("Tower");
    expect(worst?.placeName).toBe("Cafe"); // not Sam's 1-star: on a group trip, only yours
  });

  it("has no best or worst without a review that earns it", () => {
    const { best, worst } = personalReviewExtremes([review({ stars: 4 })], "me", false);
    expect(best?.stars).toBe(4);
    expect(worst).toBeNull(); // the only review is the best; a 4 isn't a letdown
    expect(personalReviewExtremes([review({ stars: 3 })], "me", false).best).toBeNull();
    expect(personalReviewExtremes([review({})], undefined, true)).toEqual({ best: null, worst: null });
  });

  it("finds the group's best and worst among places two or more members reviewed", () => {
    const reviews = [
      review({ activityKey: "a", placeName: "Tower", uid: "me", stars: 5 }),
      review({ activityKey: "a", placeName: "Tower", uid: "sam", stars: 4 }),
      review({ activityKey: "b", placeName: "Cafe", uid: "me", stars: 2 }),
      review({ activityKey: "b", placeName: "Cafe", uid: "sam", stars: 3 }),
      review({ activityKey: "c", placeName: "Solo pick", uid: "me", stars: 5 }),
    ];
    const { best, worst } = groupReviewExtremes(reviews);
    expect(best).toMatchObject({ name: "Tower", average: 4.5, reviewers: 2 });
    expect(worst).toMatchObject({ name: "Cafe", average: 2.5 });
    expect(groupReviewExtremes([reviews[4]])).toEqual({ best: null, worst: null }); // one person's take
  });
});

describe("the trip's record", () => {
  const entry = (day: number | null, text = "a few words here"): JournalEntry => ({
    id: Math.random().toString(), text, day, location: null, createdBy: "me", createdByUsername: null, createdAt: "",
  });

  it("finds the most journaled day (2 or more entries), and totals the journal", () => {
    expect(mostJournaledDay([entry(1), entry(2), entry(2), entry(3)])?.day).toBe(2);
    expect(mostJournaledDay([entry(1), entry(2)])).toBeNull();
    expect(journalTotals([entry(1, "one two three"), entry(2, "four"), entry(null, "  ")])).toEqual({
      entries: 2, words: 4, days: 2,
    });
  });

  it("lists the places photos were taken at, and the busiest check-off day", () => {
    const photo = (name: string | null) => ({ location: name ? { name } : null }) as AlbumPhoto;
    expect(photographedPlaces([photo("Alfama"), photo("Sintra"), photo("alfama"), photo(null)]).map((p) => [p.name, p.count]))
      .toEqual([["Alfama", 2], ["Sintra", 1]]);
    const check = (day: number, name: string) => ({ day, name }) as Checkoff;
    expect(busiestCheckoffDay([check(1, "a"), check(2, "b"), check(2, "c"), check(2, "d")])).toEqual({
      day: 2, names: ["b", "c", "d"],
    });
    expect(busiestCheckoffDay([check(1, "a"), check(1, "b")])).toBeNull();
  });

  const airport = (iata: string, latitude: number, longitude: number) => ({ iata, name: iata, latitude, longitude });
  const ORD = airport("ORD", 41.97, -87.9);
  const EWR = airport("EWR", 40.69, -74.17);
  const LHR = airport("LHR", 51.47, -0.45);
  const CDG = airport("CDG", 49.01, 2.55);
  const flight = (from: ReturnType<typeof airport>, to: ReturnType<typeof airport>, via?: ReturnType<typeof airport>) => ({
    originAirport: from, destinationAirport: to, airline: "United", flightNumber: "UA1", durationText: "",
    stops: via ? 1 : 0, waypoints: [], isLive: false,
    segments: via
      ? [
          { origin: from, destination: via, airline: "United", flightNumber: "UA1", departingAt: "", arrivingAt: "", duration: "" },
          { origin: via, destination: to, airline: "United", flightNumber: "UA2", departingAt: "", arrivingAt: "", duration: "" },
        ]
      : [],
  });

  it("measures every flight from its airports, the way home included, and has none without one", () => {
    const flown = flownDistance({
      tripType: "destination", isRoundTrip: false,
      flightRoute: { hasFlight: true, flight: flight(ORD, LHR, EWR) },
    });
    expect(flown?.legs.map((l) => `${l.from}-${l.to}:${l.part}`)).toEqual([
      "ORD-EWR:out", "EWR-LHR:out", "LHR-EWR:home", "EWR-ORD:home",
    ]);
    expect(flown!.roundTrip).toBe(true);
    expect(flown!.km).toBeGreaterThan(13_200); // both ways, the connection included
    expect(flown!.km).toBeLessThan(14_000);
    expect(flownDistance(null)).toBeNull();
    expect(flownDistance({ tripType: "destination", isRoundTrip: false, flightRoute: { hasFlight: false } })).toBeNull();
  });

  it("adds the flights between destinations, a single side trip both ways", () => {
    const main = { hasFlight: true, flight: flight(ORD, LHR) };
    const leg = (kind: string, from: ReturnType<typeof airport>, to: ReturnType<typeof airport>, index = 0) => ({
      index, kind, origin: from.iata, destination: to.iata, departDate: "", hasFlight: true, flight: flight(from, to),
    });
    const sideTrip = flownDistance({
      tripType: "destination", isRoundTrip: false, flightRoute: main,
      sideTripFlights: { mode: "flight", legs: [leg("round_trip", LHR, CDG)] },
    });
    expect(sideTrip?.legs.map((l) => `${l.from}-${l.to}`)).toEqual(["ORD-LHR", "LHR-CDG", "CDG-LHR", "LHR-ORD"]);
    const driven = flownDistance({
      tripType: "destination", isRoundTrip: false, flightRoute: main,
      sideTripFlights: { mode: "road", legs: [leg("round_trip", LHR, CDG)] },
    });
    expect(driven?.legs.map((l) => `${l.from}-${l.to}`)).toEqual(["ORD-LHR", "LHR-ORD"]); // driven, not flown
    const oneWay = flownDistance({ tripType: "road_trip", isRoundTrip: false, flightRoute: main });
    expect(oneWay?.legs).toHaveLength(1);
    expect(oneWay?.roundTrip).toBe(false);
  });

  it("measures the drive and each driving day, a round trip's way home included", () => {
    const day = (dayIndex: number, over: Partial<PlanDay>): PlanDay => ({
      date: "", dayIndex, kind: "stay", stopName: "", activities: [], ...over,
    });
    const roadTrip = drivenDistance(
      { tripType: "road_trip", isRoundTrip: true },
      {
        legs: [],
        days: [
          day(0, { kind: "transit", stopName: "A → B", routeFromKm: 0, routeToKm: 300.4, driveMinutes: 200 }),
          day(1, { stopName: "B" }),
          day(2, { kind: "transit", stopName: "B → A", routeFromKm: 300.4, routeToKm: 610, driveMinutes: 200 }),
        ],
      },
      { distanceMeters: 610_000 },
    );
    expect(roadTrip).toEqual({
      km: 610,
      roundTrip: true,
      days: [{ day: 1, label: "A → B", km: 300 }, { day: 3, label: "B → A", km: 310 }],
    });

    // A destination trip whose other destinations are driven to: its legs, each split over the days it takes.
    const hub = drivenDistance(
      { tripType: "destination", isRoundTrip: false, sideTripFlights: { mode: "road", legs: [] } },
      {
        legs: [{ originIndex: 0, destinationIndex: 1, distanceKm: 900, durationMin: 600 },
               { originIndex: 1, destinationIndex: 0, distanceKm: 900, durationMin: 600 }],
        days: [
          day(0, { stopName: "Hub", stopIndex: 0 }),
          day(1, { kind: "transit", stopName: "Hub → Far", stopIndex: 1, driveMinutes: 300 }),
          day(2, { kind: "transit", stopName: "Hub → Far", stopIndex: 1, driveMinutes: 300 }),
          day(3, { kind: "transit", stopName: "Far → Hub", stopIndex: 0, driveMinutes: 600 }),
        ],
      },
      null,
    );
    expect(hub?.km).toBe(1800);
    expect(hub?.days.map((d) => d.km)).toEqual([450, 450, 900]);
    expect(drivenDistance({ tripType: "destination", isRoundTrip: false }, { legs: [], days: [] }, null)).toBeNull();
  });

  it("builds a board only from who actually did something", () => {
    const entries = board(
      [{ uid: "me" }, { uid: "sam", username: "sam" }, { uid: "sam" }, { uid: null }],
      { me: { username: "dylan" } },
      "me",
    );
    expect(entries.map((e) => [e.name, e.count])).toEqual([["@sam", 2], ["You", 1]]);
  });
});

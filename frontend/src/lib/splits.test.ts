import { describe, expect, it } from "vitest";

import { formatCents, parseCents } from "@/lib/money";
import { allocate, equalSplit, itemSplit, percentSplit, percentTotal, sumCents } from "@/lib/splits";

// The same cases as the backend's split tests (backend/app/tests/test_splits.py): the form's preview has to match
// what the backend keeps.
const ORDER = ["ana", "ben", "cy", "dee"];

describe("splits", () => {
  it("hands an even split's odd cents out in member order", () => {
    expect(equalSplit(10_000, ["ana", "ben", "cy"])).toEqual({ ana: 3334, ben: 3333, cy: 3333 });
    expect(equalSplit(1, ["ana", "ben"])).toEqual({ ana: 1, ben: 0 });
  });

  it("rounds percentages to the total", () => {
    expect(percentSplit(10_000, { ana: 33.33, ben: 33.33, cy: 33.34 }, ORDER)).toEqual({ ana: 3333, ben: 3333, cy: 3334 });
    expect(sumCents(percentSplit(999, { ana: 33.33, ben: 33.33, cy: 33.33 }, ORDER))).toBe(999);
    expect(percentTotal({ ana: 50, ben: 40 })).toBe(9000);
  });

  it("charges each person their receipt items plus tax and tip in proportion", () => {
    const items = [
      { name: "Pasta", priceCents: 2000, memberIds: ["ana"] },
      { name: "Salad", priceCents: 1000, memberIds: ["ben"] },
      { name: "Bread", priceCents: 600, memberIds: ["ana", "ben"] },
    ];
    expect(itemSplit(items, 360, 720, ORDER)).toEqual({ ana: 2990, ben: 1690 });
  });

  it("takes a discount off whoever had it", () => {
    const items = [
      { name: "Pasta", priceCents: 2000, memberIds: ["ana"] },
      { name: "Happy hour", priceCents: -400, memberIds: ["ana"] },
      { name: "Salad", priceCents: 1000, memberIds: ["ben"] },
    ];
    expect(itemSplit(items, 0, 0, ORDER)).toEqual({ ana: 1600, ben: 1000 });
  });

  it("always adds up", () => {
    let seed = 7;
    const rand = (n: number) => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return seed % n;
    };
    for (let i = 0; i < 300; i++) {
      const total = rand(500_000) + 1;
      const weights = Object.fromEntries(ORDER.slice(0, rand(4) + 1).map((p) => [p, rand(50)]));
      expect(sumCents(allocate(total, weights, ORDER))).toBe(total);
    }
  });
});

describe("money", () => {
  it("reads amounts as typed, in cents", () => {
    expect(parseCents("$12.50")).toBe(1250);
    expect(parseCents("1,204")).toBe(120400);
    expect(parseCents(".5")).toBe(50);
    expect(parseCents("12.345")).toBeNull();
    expect(parseCents("-4")).toBeNull();
    expect(parseCents("-4", true)).toBe(-400);
    expect(parseCents("twelve")).toBeNull();
  });

  it("shows cents", () => {
    expect(formatCents(4210)).toBe("$42.10");
    expect(formatCents(-400)).toBe("-$4.00");
    expect(formatCents(123456)).toBe("$1,234.56");
  });
});

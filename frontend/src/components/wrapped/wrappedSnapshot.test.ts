import { describe, expect, it } from "vitest";

import type { GroupBudget } from "@/lib/budget";

import { wrappedSpending } from "./wrappedSnapshot";

const budget = (extra: Partial<GroupBudget>): GroupBudget =>
  ({ expenses: [], members: [], spentCents: 0, myShareCents: 0, ...extra }) as unknown as GroupBudget;

describe("what a Wrapped keeps of the trip's spending", () => {
  it("keeps the group's total, the traveler's share and how many it was split between", () => {
    const logged = budget({ expenses: [{}, {}] as GroupBudget["expenses"], members: [{}, {}, {}] as GroupBudget["members"],
      spentCents: 90_000, myShareCents: 30_000 });
    expect(wrappedSpending(logged)).toEqual({ groupCents: 90_000, myShareCents: 30_000, expenses: 2, travelers: 3 });
  });

  it("is nothing when no costs were logged, or the budget couldn't be read", () => {
    expect(wrappedSpending(budget({}))).toBeNull();
    expect(wrappedSpending(null)).toBeNull();
  });
});

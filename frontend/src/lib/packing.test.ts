import { describe, expect, it } from "vitest";

import {
  EVERYONE,
  byCategory,
  forMembers,
  groupByAssignee,
  isPacked,
  packedProgress,
  withPacked,
  type PackingItem,
} from "@/lib/packing";

const AT = "2026-07-01T12:00:00Z";

function item(id: string, fields: Partial<PackingItem> = {}): PackingItem {
  return { id, name: id, category: "Misc", quantity: 1, source: "custom", assignee: null, packedBy: {}, ...fields };
}

const members = [
  { uid: "ana", username: "ana" },
  { uid: "me", username: "me_username" },
  { uid: "bo", username: null },
];
const memberIds = members.map((m) => m.uid);

describe("isPacked and withPacked", () => {
  it("counts each member's own copy of an item for everyone", () => {
    const toothbrush = item("toothbrush", { assignee: EVERYONE, packedBy: { ana: AT } });
    expect(isPacked(toothbrush, "ana")).toBe(true);
    expect(isPacked(toothbrush, "me")).toBe(false);
    expect(isPacked(toothbrush, null)).toBe(false);
  });

  it("counts any other item as packed once anyone checked it", () => {
    const charger = item("charger", { assignee: "ana", packedBy: { bo: AT } });
    expect(isPacked(charger, "me")).toBe(true);
  });

  it("applies a check-off the way the backend does", () => {
    const shared = item("tent", { assignee: EVERYONE, packedBy: { ana: AT } });
    expect(withPacked(shared, "me", true, AT).packedBy).toEqual({ ana: AT, me: AT });
    expect(withPacked(shared, "ana", false, AT).packedBy).toEqual({});
    const single = item("stove", { assignee: "bo", packedBy: { ana: AT, bo: AT } });
    expect(withPacked(single, "me", false, AT).packedBy).toEqual({}); // unchecking clears it for everyone
    expect(withPacked(single, "ana", true, AT)).toBe(single);
  });
});

describe("packedProgress", () => {
  it("counts my items and the group's per-member slots", () => {
    const items = [
      item("toothbrush", { assignee: EVERYONE, packedBy: { me: AT, ana: AT } }),
      item("charger", { assignee: "me", packedBy: { me: AT } }),
      item("tent", { assignee: "ana" }),
      item("snacks"),
    ];
    const { mine, group } = packedProgress(items, memberIds, "me");
    expect(mine).toEqual({ packed: 2, total: 2 });
    // toothbrush: 3 members (2 packed); charger, tent, snacks: one each (1 packed)
    expect(group).toEqual({ packed: 3, total: 6 });
  });

  it("is empty for an empty list", () => {
    expect(packedProgress([], memberIds, "me")).toEqual({ mine: { packed: 0, total: 0 }, group: { packed: 0, total: 0 } });
  });
});

describe("forMembers", () => {
  it("drops assignees and check-offs of people who left the trip", () => {
    const items = [
      item("stove", { assignee: "gone", packedBy: { gone: AT } }),
      item("toothbrush", { assignee: EVERYONE, packedBy: { gone: AT, me: AT } }),
    ];
    const [stove, toothbrush] = forMembers(items, memberIds);
    expect(stove.assignee).toBeNull();
    expect(stove.packedBy).toEqual({});
    expect(toothbrush.assignee).toBe(EVERYONE);
    expect(toothbrush.packedBy).toEqual({ me: AT });
  });

  it("returns untouched items as they are", () => {
    const kept = item("hat", { assignee: "me", packedBy: { me: AT } });
    expect(forMembers([kept], memberIds)[0]).toBe(kept);
  });
});

describe("groupByAssignee", () => {
  it("divides the list by who's bringing what: everyone, me, the others, then nobody", () => {
    const items = [
      item("charger", { assignee: "ana", category: "Electronics" }),
      item("socks", { assignee: EVERYONE, category: "Clothing" }),
      item("snacks"),
      item("umbrella", { assignee: "me", category: "Gear" }),
    ];
    const sections = groupByAssignee(items, members, "me");
    expect(sections.map((s) => [s.key, s.label, s.count])).toEqual([
      [EVERYONE, "Everyone", 1],
      ["me", "You", 1],
      ["ana", "ana", 1],
      ["bo", "Trip member", 0], // shown with nothing yet, so the group sees who's free
      ["unassigned", "Not assigned yet", 1],
    ]);
    expect(sections[1].isMe).toBe(true);
  });

  it("leaves out Everyone and Unassigned when they're empty", () => {
    const sections = groupByAssignee([item("tent", { assignee: "bo" })], members, "me");
    expect(sections.map((s) => s.key)).toEqual(["me", "ana", "bo"]);
  });

  it("puts items for someone who left under Unassigned", () => {
    const sections = groupByAssignee([item("stove", { assignee: "gone" })], members, "me");
    expect(sections.at(-1)?.key).toBe("unassigned");
  });
  it("adds the group's own sections after the members, even empty, and lets every non-person section be deleted", () => {
    const camera = { id: "g_camera", name: "Camera gear" };
    const car = { id: "g_car", name: "Car stuff" };
    const items = [item("tripod", { assignee: "g_camera" }), item("socks", { assignee: EVERYONE }), item("snacks")];
    const sections = groupByAssignee(items, members, "me", [camera, car]);
    expect(sections.map((s) => [s.key, s.label, s.count, s.deletable])).toEqual([
      [EVERYONE, "Everyone", 1, true],
      ["me", "You", 0, false],
      ["ana", "ana", 0, false],
      ["bo", "Trip member", 0, false],
      ["g_camera", "Camera gear", 1, true],
      ["g_car", "Car stuff", 0, true],
      ["unassigned", "Not assigned yet", 1, true],
    ]);
    expect(sections[4].custom).toEqual(camera);
  });

  it("puts items in a deleted section under Unassigned", () => {
    const [kept, orphaned] = forMembers(
      [item("tripod", { assignee: "g_camera" }), item("cooler", { assignee: "g_gone" })],
      memberIds,
      ["g_camera"],
    );
    expect(kept.assignee).toBe("g_camera");
    expect(orphaned.assignee).toBeNull();
  });
});

describe("byCategory", () => {
  it("orders categories as the list does and keeps item order within each", () => {
    const groups = byCategory([
      item("b", { category: "Misc" }),
      item("a", { category: "Clothing" }),
      item("c", { category: "Misc" }),
    ]);
    expect(groups.map((g) => [g.category, g.items.map((i) => i.id)])).toEqual([
      ["Clothing", ["a"]],
      ["Misc", ["b", "c"]],
    ]);
  });
});

// The trip's group packing list (Sprint 3, Story 4): the API calls behind /packing, and the pure helpers the page
// uses to group items by who's bringing them and count what's packed. The backend suggests items from the trip
// (backend/app/services/packing_rules.py, no AI) and keeps the list in trips/{id}/live/packing.

import { apiRequest } from "@/lib/api";

export const PACKING_CATEGORIES = ["Clothing", "Toiletries", "Health", "Electronics", "Documents", "Gear", "Misc"] as const;
export type PackingCategory = (typeof PACKING_CATEGORIES)[number];

/** An item each member brings their own of (and checks off for themselves). */
export const EVERYONE = "everyone";

export interface PackingItem {
  id: string;
  name: string;
  category: PackingCategory;
  quantity: number;
  source: "suggested" | "custom";
  ruleKey?: string | null;
  /** Why it was suggested ("Rain likely on Day 2 (60% chance)"). */
  reason?: string | null;
  /** "everyone", a member's uid, or null (nobody yet). */
  assignee: string | null;
  /** Who checked it off, and when (ISO). On an "everyone" item each member checks their own copy. */
  packedBy: Record<string, string>;
  createdBy?: string | null;
  updatedAt?: string | null;
}

export interface PackingGeneration {
  added: number;
  updated: number;
  removed: number;
}

export interface PackingList {
  items: PackingItem[];
  generatedAt: string | null;
  generatedForVersion: number | null;
  tripVersion: number;
  /** The trip changed since the suggestions were made: generating again may add some. */
  stale: boolean;
  /** Only on the answer to a generate call. */
  generation?: PackingGeneration | null;
}

export interface PackingItemInput {
  name: string;
  category: PackingCategory;
  quantity: number;
  assignee: string | null;
}

const base = (tripId: string) => `/trips/${encodeURIComponent(tripId)}/packing`;
const itemPath = (tripId: string, itemId: string) => `${base(tripId)}/items/${encodeURIComponent(itemId)}`;

export function getPackingList(tripId: string): Promise<PackingList> {
  return apiRequest<PackingList>(base(tripId), { method: "GET" });
}

/** Suggest items from the itinerary (or, run again, merge new suggestions in). 409 NO_ITINERARY without a plan.
 * Can take a few seconds when the forecast has to be fetched. */
export function generatePackingList(tripId: string): Promise<PackingList> {
  return apiRequest<PackingList>(`${base(tripId)}/generate`, { method: "POST", timeoutMs: 30_000 });
}

export function addPackingItem(tripId: string, item: PackingItemInput): Promise<PackingList> {
  return apiRequest<PackingList>(`${base(tripId)}/items`, { method: "POST", body: JSON.stringify(item) });
}

/** Only the fields given change; `assignee: null` unassigns. */
export function updatePackingItem(tripId: string, itemId: string, changes: Partial<PackingItemInput>): Promise<PackingList> {
  return apiRequest<PackingList>(itemPath(tripId, itemId), { method: "PATCH", body: JSON.stringify(changes) });
}

export function removePackingItem(tripId: string, itemId: string): Promise<PackingList> {
  return apiRequest<PackingList>(itemPath(tripId, itemId), { method: "DELETE" });
}

export function setPackingItemPacked(tripId: string, itemId: string, packed: boolean): Promise<PackingList> {
  return apiRequest<PackingList>(`${itemPath(tripId, itemId)}/packed`, { method: "PUT", body: JSON.stringify({ packed }) });
}

// ---- pure helpers ------------------------------------------------------------------------------------------------

/** Items as current members see them: an assignee who left the trip reads as nobody, and their check-offs don't
 * count. (The API already does this; Firestore snapshots don't.) */
export function forMembers(items: readonly PackingItem[], memberIds: readonly string[]): PackingItem[] {
  const members = new Set(memberIds);
  return items.map((item) => {
    const assignee = item.assignee === EVERYONE || (item.assignee && members.has(item.assignee)) ? item.assignee : null;
    const packedBy = Object.fromEntries(Object.entries(item.packedBy).filter(([uid]) => members.has(uid)));
    return assignee === item.assignee && Object.keys(packedBy).length === Object.keys(item.packedBy).length
      ? item
      : { ...item, assignee, packedBy };
  });
}

/** Whether the item shows as packed for `uid`: their own copy of an "everyone" item, or the item itself. */
export function isPacked(item: PackingItem, uid: string | null): boolean {
  if (item.assignee === EVERYONE) return uid !== null && uid in item.packedBy;
  return Object.keys(item.packedBy).length > 0;
}

/** The item with `uid`'s check-off applied, the way the backend applies it. */
export function withPacked(item: PackingItem, uid: string, packed: boolean, at: string): PackingItem {
  if (packed) return uid in item.packedBy ? item : { ...item, packedBy: { ...item.packedBy, [uid]: at } };
  if (item.assignee !== EVERYONE) return { ...item, packedBy: {} };
  const rest = { ...item.packedBy };
  delete rest[uid];
  return { ...item, packedBy: rest };
}

export interface Progress {
  packed: number;
  total: number;
}

/** "X of Y packed": `mine` counts what `uid` brings (items for everyone, and items assigned to them); `group` counts
 * one per member for each item for everyone, and one for every other item. */
export function packedProgress(
  items: readonly PackingItem[],
  memberIds: readonly string[],
  uid: string | null,
): { mine: Progress; group: Progress } {
  const mine: Progress = { packed: 0, total: 0 };
  const group: Progress = { packed: 0, total: 0 };
  for (const item of items) {
    if (item.assignee === EVERYONE) {
      group.total += memberIds.length;
      group.packed += memberIds.filter((member) => member in item.packedBy).length;
    } else {
      group.total += 1;
      if (isPacked(item, uid)) group.packed += 1;
    }
    if (uid && (item.assignee === EVERYONE || item.assignee === uid)) {
      mine.total += 1;
      if (isPacked(item, uid)) mine.packed += 1;
    }
  }
  return { mine, group };
}

export interface PackingMember {
  uid: string;
  username: string | null;
}

export interface CategoryGroup {
  category: PackingCategory;
  items: PackingItem[];
}

export interface AssigneeSection {
  /** "everyone", a member's uid, or "unassigned". */
  key: string;
  label: string;
  /** The member it's for, when it's one member's section. */
  member: PackingMember | null;
  isMe: boolean;
  groups: CategoryGroup[];
  count: number;
}

/** Items by category, in PACKING_CATEGORIES order, keeping their order within each. */
export function byCategory(items: readonly PackingItem[]): CategoryGroup[] {
  return PACKING_CATEGORIES.map((category) => ({ category, items: items.filter((i) => i.category === category) }))
    .filter((group) => group.items.length > 0);
}

/** The list divided up by who's bringing what: Everyone, then you, then the other members (each shown even with
 * nothing yet, so the group can see who's free), then what nobody has taken. Everyone and Unassigned only when they
 * hold something. */
export function groupByAssignee(
  items: readonly PackingItem[],
  members: readonly PackingMember[],
  myUid: string | null,
): AssigneeSection[] {
  const section = (key: string, label: string, member: PackingMember | null, mine: PackingItem[]): AssigneeSection => ({
    key, label, member, isMe: member !== null && member.uid === myUid, groups: byCategory(mine), count: mine.length,
  });
  const memberIds = new Set(members.map((m) => m.uid));
  const ordered = [...members].sort((a, b) => Number(b.uid === myUid) - Number(a.uid === myUid));

  const sections: AssigneeSection[] = [];
  const everyone = items.filter((i) => i.assignee === EVERYONE);
  if (everyone.length > 0) sections.push(section(EVERYONE, "Everyone", null, everyone));
  for (const member of ordered) {
    const label = member.uid === myUid ? "You" : member.username ?? "Trip member";
    sections.push(section(member.uid, label, member, items.filter((i) => i.assignee === member.uid)));
  }
  const unassigned = items.filter((i) => i.assignee === null || (i.assignee !== EVERYONE && !memberIds.has(i.assignee)));
  if (unassigned.length > 0) sections.push(section("unassigned", "Not assigned yet", null, unassigned));
  return sections;
}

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
  /** "everyone", a member's uid, one of the list's own sections (its id, "g_..."), or null (nobody yet). */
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

/** A section the group made for things that go together ("Camera gear"), next to Everyone, each member and Not
 * assigned. Items are in it when their assignee is its id. */
export interface PackingSectionInfo {
  id: string;
  name: string;
  createdBy?: string | null;
}

/** The Not assigned section, as a section key (removing it removes what nobody has taken). */
export const UNASSIGNED_SECTION = "unassigned";

export interface PackingList {
  items: PackingItem[];
  /** The group's own sections, in the order they were made. */
  sections: PackingSectionInfo[];
  generatedAt: string | null;
  generatedForVersion: number | null;
  tripVersion: number;
  /** When the list last changed (ISO): a Firestore snapshot older than this is out of date. */
  updatedAt?: string | null;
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

/** Take several items off at once (a whole category of a section). Ids already gone are skipped. */
export function removePackingItems(tripId: string, itemIds: string[]): Promise<PackingList> {
  return apiRequest<PackingList>(`${base(tripId)}/items/remove`, { method: "POST", body: JSON.stringify({ itemIds }) });
}

/** A section of the group's own, empty to start. 409 PACKING_SECTION_EXISTS for a name already taken. */
export function addPackingSection(tripId: string, name: string): Promise<PackingList> {
  return apiRequest<PackingList>(`${base(tripId)}/sections`, { method: "POST", body: JSON.stringify({ name }) });
}

/** Delete a section and everything in it: "everyone", "unassigned", or one of the group's own sections (its id). */
export function removePackingSection(tripId: string, sectionKey: string): Promise<PackingList> {
  return apiRequest<PackingList>(`${base(tripId)}/sections/${encodeURIComponent(sectionKey)}`, { method: "DELETE" });
}

export function setPackingItemPacked(tripId: string, itemId: string, packed: boolean): Promise<PackingList> {
  return apiRequest<PackingList>(`${itemPath(tripId, itemId)}/packed`, { method: "PUT", body: JSON.stringify({ packed }) });
}

// ---- the live doc ------------------------------------------------------------------------------------------------

/** A Firestore Timestamp, or anything else with toDate(). */
interface TimestampLike {
  toDate: () => Date;
}

function isoOf(value: unknown): string | null {
  if (typeof value === "string") return value;
  if (value && typeof value === "object" && typeof (value as TimestampLike).toDate === "function") {
    return (value as TimestampLike).toDate().toISOString();
  }
  return null;
}

function millisOf(iso: string | null | undefined): number {
  const ms = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(ms) ? 0 : ms;
}

/** Whether `next` is at least as new as `current` (by when each list last changed). */
export function isNotOlder(next: PackingList, current: PackingList | null): boolean {
  return !current || millisOf(next.updatedAt) >= millisOf(current.updatedAt);
}

const CATEGORY_ORDER = new Map<string, number>(PACKING_CATEGORIES.map((c, i) => [c, i]));

/** trips/{id}/live/packing as the API would answer with it (backend/app/repositories/packing.py has the layout):
 * items sorted the same way, by category, then suggestion order, then when they were added. The trip's version
 * isn't in the doc: `tripVersion` is the last one the API sent. Anything malformed is skipped, never thrown. */
export function parsePackingSnapshot(data: Record<string, unknown> | undefined, tripVersion: number): PackingList {
  const rawItems = data?.items && typeof data.items === "object" ? (data.items as Record<string, unknown>) : {};
  const sortable: { item: PackingItem; sort: number; createdAt: number }[] = [];
  for (const [id, raw] of Object.entries(rawItems)) {
    if (!raw || typeof raw !== "object") continue;
    const r = raw as Record<string, unknown>;
    if (typeof r.name !== "string") continue;
    const category = (CATEGORY_ORDER.has(r.category as string) ? r.category : "Misc") as PackingCategory;
    const packedBy: Record<string, string> = {};
    if (r.packedBy && typeof r.packedBy === "object") {
      for (const [uid, at] of Object.entries(r.packedBy as Record<string, unknown>)) {
        const iso = isoOf(at);
        if (iso) packedBy[uid] = iso;
      }
    }
    sortable.push({
      item: {
        id,
        name: r.name,
        category,
        quantity: typeof r.quantity === "number" && r.quantity > 0 ? r.quantity : 1,
        source: r.source === "suggested" ? "suggested" : "custom",
        ruleKey: typeof r.ruleKey === "string" ? r.ruleKey : null,
        reason: typeof r.reason === "string" ? r.reason : null,
        assignee: typeof r.assignee === "string" ? r.assignee : null,
        packedBy,
        createdBy: typeof r.createdBy === "string" ? r.createdBy : null,
        updatedAt: isoOf(r.updatedAt),
      },
      sort: typeof r.sort === "number" ? r.sort : 0,
      createdAt: millisOf(isoOf(r.createdAt)),
    });
  }
  sortable.sort(
    (a, b) =>
      (CATEGORY_ORDER.get(a.item.category) ?? 99) - (CATEGORY_ORDER.get(b.item.category) ?? 99) ||
      a.sort - b.sort ||
      a.createdAt - b.createdAt ||
      (a.item.id < b.item.id ? -1 : a.item.id > b.item.id ? 1 : 0),
  );
  const rawSections = data?.sections && typeof data.sections === "object" ? (data.sections as Record<string, unknown>) : {};
  const sections: { section: PackingSectionInfo; sort: number; createdAt: number }[] = [];
  for (const [id, raw] of Object.entries(rawSections)) {
    if (!raw || typeof raw !== "object") continue;
    const r = raw as Record<string, unknown>;
    if (typeof r.name !== "string") continue;
    sections.push({
      section: { id, name: r.name, createdBy: typeof r.createdBy === "string" ? r.createdBy : null },
      sort: typeof r.sort === "number" ? r.sort : 0,
      createdAt: millisOf(isoOf(r.createdAt)),
    });
  }
  sections.sort((a, b) => a.sort - b.sort || a.createdAt - b.createdAt || (a.section.id < b.section.id ? -1 : 1));
  const generatedForVersion = typeof data?.generatedForVersion === "number" ? data.generatedForVersion : null;
  return {
    items: sortable.map((s) => s.item),
    sections: sections.map((s) => s.section),
    generatedAt: isoOf(data?.generatedAt),
    generatedForVersion,
    tripVersion,
    updatedAt: isoOf(data?.updatedAt),
    stale: generatedForVersion !== null && tripVersion > generatedForVersion,
  };
}

// ---- pure helpers ------------------------------------------------------------------------------------------------

/** Items as current members see them: an assignee who left the trip (or a section that was deleted) reads as
 * nobody, and check-offs of people who left don't count. (The API already does this; Firestore snapshots don't.) */
export function forMembers(
  items: readonly PackingItem[],
  memberIds: readonly string[],
  sectionIds: readonly string[] = [],
): PackingItem[] {
  const members = new Set(memberIds);
  const sections = new Set(sectionIds);
  return items.map((item) => {
    const assignee =
      item.assignee === EVERYONE || (item.assignee && (members.has(item.assignee) || sections.has(item.assignee)))
        ? item.assignee
        : null;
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
  /** "everyone", a member's uid, one of the group's own sections' ids, or "unassigned". */
  key: string;
  label: string;
  /** The member it's for, when it's one member's section. */
  member: PackingMember | null;
  /** The group's own section it is, when it's one. */
  custom: PackingSectionInfo | null;
  /** Whether it can be deleted with everything in it: all but members' sections (people aren't deleted). */
  deletable: boolean;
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
 * nothing yet, so the group can see who's free), then the group's own sections (shown empty too, since someone just
 * made them), then what nobody has taken. Everyone and Unassigned only when they hold something. */
export function groupByAssignee(
  items: readonly PackingItem[],
  members: readonly PackingMember[],
  myUid: string | null,
  customSections: readonly PackingSectionInfo[] = [],
): AssigneeSection[] {
  const section = (
    key: string,
    label: string,
    member: PackingMember | null,
    mine: PackingItem[],
    custom: PackingSectionInfo | null = null,
  ): AssigneeSection => ({
    key, label, member, custom, deletable: member === null, isMe: member !== null && member.uid === myUid,
    groups: byCategory(mine), count: mine.length,
  });
  const memberIds = new Set(members.map((m) => m.uid));
  const customIds = new Set(customSections.map((c) => c.id));
  const ordered = [...members].sort((a, b) => Number(b.uid === myUid) - Number(a.uid === myUid));

  const sections: AssigneeSection[] = [];
  const everyone = items.filter((i) => i.assignee === EVERYONE);
  if (everyone.length > 0) sections.push(section(EVERYONE, "Everyone", null, everyone));
  for (const member of ordered) {
    const label = member.uid === myUid ? "You" : member.username ?? "Trip member";
    sections.push(section(member.uid, label, member, items.filter((i) => i.assignee === member.uid)));
  }
  for (const custom of customSections) {
    sections.push(section(custom.id, custom.name, null, items.filter((i) => i.assignee === custom.id), custom));
  }
  const unassigned = items.filter(
    (i) => i.assignee === null || (i.assignee !== EVERYONE && !memberIds.has(i.assignee) && !customIds.has(i.assignee)),
  );
  if (unassigned.length > 0) sections.push(section(UNASSIGNED_SECTION, "Not assigned yet", null, unassigned));
  return sections;
}

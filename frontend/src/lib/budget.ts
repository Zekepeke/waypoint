/**
 * The group budget (Sprint 3, Story 6): what the trip costs the group and each member (hotels split by room), the
 * expenses its members split, balances, and paying each other back. Backend: app/routers/budget.py. Money on
 * expenses is in whole cents; the estimate is in dollars.
 */

import type { TripLocation } from "@/components/planning/types";
import { apiRequest, type PlanDay } from "@/lib/api";

export type CostKey = "flights" | "side_trips" | "lodging" | "food" | "activities" | "transit";

export interface CostLine {
  key: CostKey;
  label: string;
  perPersonUsd: number;
  groupUsd: number;
  estimated: boolean;
  note: string;
}

export interface RoomCost {
  id: string;
  name: string;
  memberIds: string[];
  stayUsd: number | null;
  perMemberUsd: number | null;
}

export interface MemberShare {
  userId: string;
  username: string | null;
  roomId: string | null;
  lodgingUsd: number;
  shareUsd: number;
}

export interface TripCostEstimate {
  travelers: number;
  budgetPerPersonUsd: number | null;
  groupBudgetUsd: number | null;
  status: "within" | "over" | "no_budget" | "no_plan";
  perPersonUsd: number;
  groupUsd: number;
  lines: CostLine[];
  rooms: RoomCost[];
  members: MemberShare[];
  lodgingIncluded: boolean;
  message: string;
  tripVersion?: number | null;
}

export type SplitMode = "equal" | "amounts" | "percent" | "items";
export type ExpenseCategory = "food" | "lodging" | "transport" | "activities" | "shopping" | "other";

export const CATEGORIES: { value: ExpenseCategory; label: string }[] = [
  { value: "food", label: "Food & drink" },
  { value: "lodging", label: "Lodging" },
  { value: "transport", label: "Getting around" },
  { value: "activities", label: "Tickets & activities" },
  { value: "shopping", label: "Shopping" },
  { value: "other", label: "Other" },
];

export interface ExpenseLocation {
  name: string;
  placeId?: string | null;
  lat?: number | null;
  lng?: number | null;
}

export interface ReceiptItem {
  name: string;
  priceCents: number;
  memberIds: string[];
}

export interface ExpenseInput {
  title: string;
  category: ExpenseCategory;
  amountCents: number;
  paidBy: string;
  splitMode: SplitMode;
  participants?: string[];
  amounts?: Record<string, number>;
  percents?: Record<string, number>;
  items?: ReceiptItem[];
  taxCents?: number;
  tipCents?: number;
  merchant?: string | null;
  day?: number | null;
  location?: ExpenseLocation | null;
}

export interface Expense extends Required<Omit<ExpenseInput, "merchant" | "day" | "location">> {
  id: string;
  shares: Record<string, number>;
  merchant: string | null;
  day: number | null;
  location: ExpenseLocation | null;
  usernames: Record<string, string>;
  createdBy: string;
  createdAt: string;
  updatedAt: string | null;
  canEdit: boolean;
}

export interface Settlement {
  id: string;
  fromUid: string;
  toUid: string;
  amountCents: number;
  method: "venmo" | "paypal" | "other";
  usernames: Record<string, string>;
  createdBy: string;
  createdAt: string;
  canUndo: boolean;
}

export interface PayLinks {
  venmo: string | null;
  paypal: string | null;
  note: string;
}

export interface Payment {
  fromUid: string;
  fromUsername: string | null;
  toUid: string;
  toUsername: string | null;
  amountCents: number;
  links: PayLinks;
}

export interface Balance {
  userId: string;
  username: string | null;
  netCents: number;
  paidCents: number;
  shareCents: number;
  formerMember: boolean;
}

export interface BudgetMember {
  userId: string;
  username: string | null;
  photoUrl: string | null;
  role: string;
  venmo: string | null;
  paypal: string | null;
}

export interface GroupBudget {
  tripId: string;
  tripName: string;
  estimate: TripCostEstimate;
  members: BudgetMember[];
  expenses: Expense[];
  settlements: Settlement[];
  balances: Balance[];
  payments: Payment[];
  spentCents: number;
  myShareCents: number;
  myPaidCents: number;
  myNetCents: number;
}

export type ReceiptFlag = "unreadable" | "items_dont_match_subtotal" | "total_mismatch" | "not_usd";

export interface ReceiptRead {
  merchant: string | null;
  date: string | null;
  currency: string | null;
  items: { name: string; quantity: number | null; priceCents: number | null }[];
  subtotalCents: number | null;
  taxCents: number;
  tipCents: number;
  totalCents: number | null;
  flags: ReceiptFlag[];
}

const base = (tripId: string) => `/trips/${encodeURIComponent(tripId)}`;

export function getGroupBudget(tripId: string): Promise<GroupBudget> {
  return apiRequest<GroupBudget>(`${base(tripId)}/budget`, { method: "GET" });
}

/** How long a prefetched budget is good for: long enough to cover opening the page, short enough not to be stale. */
const PREFETCH_TTL_MS = 20_000;
const prefetched = new Map<string, { at: number; promise: Promise<GroupBudget> }>();

/** Start loading a trip's budget before its page opens (the planner's Trip menu), so the page finds it on its way. */
export function prefetchGroupBudget(tripId: string): void {
  const held = prefetched.get(tripId);
  if (held && Date.now() - held.at < PREFETCH_TTL_MS) return;
  const promise = getGroupBudget(tripId);
  promise.catch(() => prefetched.delete(tripId)); // a failed prefetch is just loaded again by the page
  prefetched.set(tripId, { at: Date.now(), promise });
}

/** The budget prefetched for this trip, if it's recent (used once: later loads go to the API, for fresh numbers). */
export function takePrefetchedGroupBudget(tripId: string): Promise<GroupBudget> | null {
  const held = prefetched.get(tripId);
  prefetched.delete(tripId);
  return held && Date.now() - held.at < PREFETCH_TTL_MS ? held.promise : null;
}

export function addExpense(tripId: string, expense: ExpenseInput): Promise<Expense> {
  return apiRequest<Expense>(`${base(tripId)}/expenses`, { method: "POST", body: JSON.stringify(expense) });
}

export function updateExpense(tripId: string, expenseId: string, expense: ExpenseInput): Promise<Expense> {
  return apiRequest<Expense>(`${base(tripId)}/expenses/${encodeURIComponent(expenseId)}`, {
    method: "PUT",
    body: JSON.stringify(expense),
  });
}

export function deleteExpense(tripId: string, expenseId: string): Promise<void> {
  return apiRequest<void>(`${base(tripId)}/expenses/${encodeURIComponent(expenseId)}`, { method: "DELETE" });
}

export function markPaid(
  tripId: string,
  payment: { fromUid: string; toUid: string; amountCents: number; method: Settlement["method"] },
): Promise<Settlement> {
  return apiRequest<Settlement>(`${base(tripId)}/settlements`, { method: "POST", body: JSON.stringify(payment) });
}

export function undoPaid(tripId: string, settlementId: string): Promise<void> {
  return apiRequest<void>(`${base(tripId)}/settlements/${encodeURIComponent(settlementId)}`, { method: "DELETE" });
}

/** Arrange who shares a room (owners and editors); answers with the estimate as the rooms now split it. */
export function saveRooms(
  tripId: string,
  rooms: { id: string; name: string; memberIds: string[] }[],
  expectedVersion: number,
): Promise<TripCostEstimate> {
  return apiRequest<TripCostEstimate>(`${base(tripId)}/rooms?expectedVersion=${expectedVersion}`, {
    method: "PUT",
    body: JSON.stringify({ rooms }),
  });
}

/** A receipt photo or PDF read into items, tax, tip and total (nothing saved). Reading takes a few seconds. */
export function readReceipt(tripId: string, file: File): Promise<ReceiptRead> {
  const form = new FormData();
  form.append("file", file);
  return apiRequest<ReceiptRead>(`${base(tripId)}/receipts/read`, { method: "POST", body: form, timeoutMs: 60_000 });
}

/** Expenses logged at a place, by its place id (or name when it has none), for its card's "Spent here". */
export function expensesByPlace(expenses: Expense[]): Map<string, Expense[]> {
  const byPlace = new Map<string, Expense[]>();
  for (const expense of expenses) {
    const key = expense.location?.placeId || expense.location?.name;
    if (!key) continue;
    byPlace.set(key, [...(byPlace.get(key) ?? []), expense]);
  }
  return byPlace;
}

export function nameOf(uid: string, budget: GroupBudget | null, fallback?: Record<string, string>): string {
  const member = budget?.members.find((m) => m.userId === uid);
  return member?.username || fallback?.[uid] || budget?.balances.find((b) => b.userId === uid)?.username || "Someone";
}

/** A place an expense can be logged at: one of the plan's stops or meals, on its first day. */
export interface ExpensePlace {
  key: string;
  name: string;
  placeId: string | null;
  lat?: number | null;
  lng?: number | null;
  day: number;
  isMeal: boolean;
  /** The plan's estimate per traveler, as a hint for the amount. */
  estimatedCostUsd?: number | null;
}

/** The plan's places, restaurants included (that's where most of a trip's money goes), each once. */
export function expensePlaces(days: PlanDay[]): ExpensePlace[] {
  const seen = new Set<string>();
  const places: ExpensePlace[] = [];
  days.forEach((day, i) => {
    for (const a of day.activities) {
      if (!a.placeId) continue; // "Lunch on the road" isn't a place to log at
      const key = a.placeId;
      if (seen.has(key)) continue;
      seen.add(key);
      places.push({ key, name: a.name, placeId: a.placeId, lat: a.location?.lat, lng: a.location?.lng, day: i + 1,
        isMeal: Boolean(a.isMeal), estimatedCostUsd: a.estimatedCostUsd });
    }
  });
  return places;
}

/** The planner's places to log at (its itinerary as shown), each once, on its first day. */
export function expensePlacesFrom(locations: TripLocation[]): ExpensePlace[] {
  const seen = new Set<string>();
  const places: ExpensePlace[] = [];
  for (const loc of locations) {
    if (!loc.placeId || seen.has(loc.placeId)) continue;
    seen.add(loc.placeId);
    places.push({ key: loc.placeId, name: loc.name, placeId: loc.placeId, day: loc.dayNumber ?? 1,
      lat: loc.latitude ?? loc.geometry?.location?.lat ?? null, lng: loc.longitude ?? loc.geometry?.location?.lng ?? null,
      isMeal: Boolean(loc.isMeal), estimatedCostUsd: loc.estimatedCostUsd });
  }
  return places;
}

/** What a new expense starts with when it's logged from a place: its name, day, place and kind. */
export interface ExpensePreset {
  title: string;
  category: ExpenseCategory;
  day: number | null;
  location: ExpenseLocation | null;
  /** The plan's estimate per traveler, shown as a hint (never filled in). */
  estimatedCostUsd?: number | null;
}

export function presetFromPlace(place: TripLocation): ExpensePreset {
  const lat = place.latitude ?? place.geometry?.location?.lat ?? null;
  const lng = place.longitude ?? place.geometry?.location?.lng ?? null;
  return {
    title: place.name,
    category: place.isMeal || /restaurant|cafe|bar|bakery|food/.test(place.category ?? "") ? "food" : "activities",
    day: place.dayNumber ?? null,
    location: { name: place.name, placeId: place.placeId ?? null, lat, lng },
    estimatedCostUsd: place.estimatedCostUsd ?? null,
  };
}

/** The expenses logged at one of the trip's places (by its place id, else its name), newest first. */
export function expensesAt(expenses: Expense[] | null | undefined, place: { placeId?: string | null; name: string }): Expense[] {
  if (!expenses) return [];
  return expenses.filter((e) =>
    e.location && (place.placeId ? e.location.placeId === place.placeId : !e.location.placeId && e.location.name === place.name));
}

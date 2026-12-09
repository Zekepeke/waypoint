/**
 * How Browse Trips asks the server for each tab's trips, and the first pages kept for it (`@/lib/browseCache`): used by
 * the page, and by the site header to start the page's first load when the pointer rests on Browse Trips.
 */

import { browseCollections, browseSuggested, browseTripsPage, type BrowseTrip, type NoSuggestionsReason } from "@/lib/api";
import { loadBrowse, peekBrowse, warmBrowse } from "@/lib/browseCache";
import { MAX_TRIP_DAYS, NO_FILTERS, type BrowseFilters } from "@/lib/browseFilters";

/** Trips a section loads at a time: its first page, and each "View more". */
export const PAGE_SIZE = 12;

export type BrowseSectionTab = "suggested" | "curated" | "community";

export interface Loaded {
  items: { trip: BrowseTrip; reason?: string }[];
  next: string | number | null;
  why?: NoSuggestionsReason | null;
}

/** What a section asks the server for: its first page (`from` null), or the one after. */
type Load = (filters: BrowseFilters, query: string, from: string | number | null) => Promise<Loaded>;

// One list of up to 10, kept for the traveler on the server: nothing more to page through.
const loadSuggested: Load = async (_filters, query) => {
  const page = await browseSuggested({ q: query });
  return { items: page.items, next: null, why: page.why };
};

const loadSection = (section: "curated" | "community"): Load => async (filters, query, from) => {
  const page = await browseTripsPage({
    section,
    q: query,
    region: filters.region === "all" ? null : filters.region,
    styles: filters.styles,
    budget: filters.budget === "all" ? null : filters.budget,
    // The whole 1-30 range is every trip: no limit asked for.
    minDays: filters.minDays > 1 ? filters.minDays : null,
    maxDays: filters.maxDays < MAX_TRIP_DAYS ? filters.maxDays : null,
    sort: filters.sort,
    cursor: typeof from === "string" ? from : null,
    limit: PAGE_SIZE,
  });
  return { items: page.items.map((trip) => ({ trip })), next: page.nextCursor };
};

export const LOADERS: Record<BrowseSectionTab, Load> = {
  suggested: loadSuggested,
  curated: loadSection("curated"),
  community: loadSection("community"),
};

type Collections = Awaited<ReturnType<typeof browseCollections>>;

// Suggestions are the traveler's own, so who's looking is part of their key; the other lists are the same for anyone.
const sectionKey = (uid: string | null, tab: BrowseSectionTab, filters: BrowseFilters, query: string) =>
  `section|${tab === "suggested" ? (uid ?? "-") : "*"}|${tab}|${query}|${JSON.stringify(filters)}`;
const collectionsKey = (query: string) => `collections|${query}`;

/** A section's first page, kept for this tab (see `@/lib/browseCache`). */
export function loadFirstPage(uid: string | null, tab: BrowseSectionTab, filters: BrowseFilters, query: string): Promise<Loaded> {
  return loadBrowse(sectionKey(uid, tab, filters, query), () => LOADERS[tab](filters, query, null));
}

export function peekFirstPage(uid: string | null, tab: BrowseSectionTab, filters: BrowseFilters, query: string): Loaded | undefined {
  return peekBrowse<Loaded>(sectionKey(uid, tab, filters, query));
}

/** Every collection's row in one request, kept for this tab. */
export function loadCollections(query: string): Promise<Collections> {
  return loadBrowse(collectionsKey(query), () => browseCollections(query));
}

export function peekCollections(query: string): Collections | undefined {
  return peekBrowse<Collections>(collectionsKey(query));
}

/** Start loading a tab's first page with no search or filters (as it opens), ahead of it being shown. */
export function warmBrowseTab(uid: string | null, tab: BrowseSectionTab | "collections"): void {
  if (tab === "collections") warmBrowse(collectionsKey(""), () => browseCollections(""));
  else warmBrowse(sectionKey(uid, tab, NO_FILTERS, ""), () => LOADERS[tab](NO_FILTERS, "", null));
}

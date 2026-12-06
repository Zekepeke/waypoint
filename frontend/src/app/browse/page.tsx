"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { AVAILABLE_STYLES } from "@/app/trips/create/page";
import Dropdown from "@/components/Dropdown";
import Collections, { PlanItYourself } from "@/components/browse/Collections";
import LengthFilter from "@/components/browse/LengthFilter";
import SuggestedTripCard, { SuggestedTripCardSkeleton } from "@/components/browse/SuggestedTripCard";
import { Button, Input } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import {
  browseSuggested,
  browseTripsPage,
  type BrowseTrip,
  type BudgetBand,
  type NoSuggestionsReason,
} from "@/lib/api";
import { filtersFromParams, filtersToParams, planTripUrl } from "@/lib/browseCollections";
import { routes } from "@/lib/routes";
import { useSelectedTabInView } from "@/lib/useSelectedTabInView";
import {
  BROWSE_REGIONS,
  BUDGET_BANDS,
  MAX_TRIP_DAYS,
  NO_FILTERS,
  SORTS,
  type BrowseSort,
  hasFilters,
  styleLabel,
  stylesInUse,
  type BrowseFilters,
} from "@/lib/browseFilters";

/** Trips a section loads at a time: its first page, and each "View more". */
const PAGE_SIZE = 12;
/** How long the search waits after the last keystroke before asking for trips again. */
const SEARCH_PAUSE_MS = 300;

type Tab = "suggested" | "collections" | "curated" | "community";
const TABS: Tab[] = ["suggested", "collections", "curated", "community"];

/** The page's heading, for the tab being viewed: what the trips under it are. */
const HEADINGS: Record<Tab, { eyebrow: string; title: ReactNode }> = {
  suggested: { eyebrow: "Trips we think will match your tastes", title: <>Suggested for <span className="wp-emphasis">You</span></> },
  collections: { eyebrow: "Trips grouped by what they're best for", title: <>Trip <span className="wp-emphasis">Collections</span></> },
  curated: { eyebrow: "Premade trips expertly created from the Waypoint team", title: <>Curated by the <span className="wp-emphasis">Waypoint Team</span></> },
  community: { eyebrow: "Shared by fellow travelers in the Waypoint community", title: <>Community <span className="wp-emphasis">Trips</span></> },
};

const accentLink = { color: "var(--color-accent)" } as const;

/** Every trip style, as the trip form names them, then any other a listed trip uses ("landmarks"). */
function allStyles(trips: BrowseTrip[]): { value: string; label: string }[] {
  const known = AVAILABLE_STYLES.map((s) => ({ value: s.value, label: s.label }));
  const extra = stylesInUse(trips)
    .filter((style) => !known.some((k) => k.value === style))
    .map((style) => ({ value: style, label: styleLabel(style) }));
  return [...known, ...extra];
}

/** A section's own filters: region, budget and every trip style. */
function SectionFilters({ id, label, trips, filters, setFilters }: {
  id: string;
  label: string;
  trips: BrowseTrip[];
  filters: BrowseFilters;
  setFilters: (update: (f: BrowseFilters) => BrowseFilters) => void;
}) {
  const styleOptions = allStyles(trips);
  const setLength = useCallback(
    (minDays: number, maxDays: number) => setFilters((f) => ({ ...f, minDays, maxDays })),
    [setFilters],
  );
  const toggleStyle = (style: string) =>
    setFilters((f) => ({
      ...f,
      styles: f.styles.includes(style) ? f.styles.filter((s) => s !== style) : [...f.styles, style],
    }));
  return (
    <div className="space-y-3" role="group" aria-label={`Filter ${label}`} id={`browse-${id}-filters`}>
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-56">
          <Dropdown
            label="Region"
            options={BROWSE_REGIONS}
            value={filters.region}
            onChange={(region) => setFilters((f) => ({ ...f, region }))}
          />
        </div>
        <div className="w-56">
          <Dropdown
            label="Budget"
            options={BUDGET_BANDS}
            smallMeta
            value={filters.budget}
            onChange={(budget) => setFilters((f) => ({ ...f, budget: budget as BudgetBand | "all" }))}
          />
        </div>
        {/* The slider stretches over what the row has left once Sort by and Clear filters are placed. */}
        <LengthFilter min={filters.minDays} max={filters.maxDays} onChange={setLength} className="min-w-[17rem] flex-1" />
        {/* The order, then Clear filters, at the row's right end. Clear keeps its place when there's nothing to clear
            (there, but unseen), so nothing moves or wraps when it appears. */}
        <div className="ml-auto flex items-end gap-3">
          <div className="w-56">
            <Dropdown
              label="Sort by"
              options={SORTS}
              value={filters.sort}
              onChange={(sort) => setFilters((f) => ({ ...f, sort: sort as BrowseSort }))}
            />
          </div>
          <Button
            variant="secondary"
            size="sm"
            className={hasFilters(filters) ? "" : "invisible"}
            aria-hidden={!hasFilters(filters)}
            tabIndex={hasFilters(filters) ? undefined : -1}
            disabled={!hasFilters(filters)}
            onClick={() => setFilters((f) => ({ ...NO_FILTERS, sort: f.sort }))}
          >
            Clear filters
          </Button>
        </div>
      </div>
      {/* One line of styles, scrolled sideways when there are more than fit. */}
      <div className="wp-chip-scroller">
        <div className="flex flex-nowrap gap-2" role="group" aria-label="Trip styles">
          {styleOptions.map((style) => (
            <button
              key={style.value}
              type="button"
              className="wp-chip shrink-0 whitespace-nowrap"
              aria-pressed={filters.styles.includes(style.value)}
              onClick={() => toggleStyle(style.value)}
            >
              {style.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

/** One page of a section: its trips (with why, for suggestions), and where the next page starts. */
interface Loaded {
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

const LOADERS: Record<Exclude<Tab, "collections">, Load> = {
  suggested: loadSuggested,
  curated: loadSection("curated"),
  community: loadSection("community"),
};

/**
 * A titled group of trip cards, its heading styled like the home page's premade trips. It loads its own trips from
 * the server a page at a time (PAGE_SIZE): the first page the first time it's shown, the next on View more, and
 * the first again when the search or its filters change. Never every listed trip at once.
 */
function TripSection({
  tab, intro, empty, label, query, hidden, feature = false, explain, filtersSlot, initialFilters, onFiltersChange,
}: {
  tab: Exclude<Tab, "collections">;
  intro?: string;
  /** What the section says when nothing matches (the search and filters aside). */
  empty: ReactNode;
  /** The section's trips in words ("curated trips"). */
  label: string;
  /** The page's search, already paused on. */
  query: string;
  /** Not the tab being viewed: keeps what it loaded, and loads nothing until it's first shown. */
  hidden: boolean;
  /** Large cards with a map, and no filters (Suggested for You: already picked for the traveler). */
  feature?: boolean;
  /** Said above a page of curated stand-ins, by why there are no suggestions of the traveler's own. */
  explain?: (why: NoSuggestionsReason) => ReactNode;
  /** Where its filters go: the panel at the top of the page, with the heading, search and tabs. */
  filtersSlot?: HTMLElement | null;
  /** The filters it starts with: the page's URL's, when it was opened on this tab. */
  initialFilters?: BrowseFilters;
  /** Told each time its filters change, so the page can keep them in its URL. */
  onFiltersChange?: (tab: Tab, filters: BrowseFilters) => void;
}) {
  const [filters, setFilters] = useState<BrowseFilters>(initialFilters ?? NO_FILTERS);
  useEffect(() => {
    onFiltersChange?.(tab, filters);
  }, [tab, filters, onFiltersChange]);
  const [shown, setShown] = useState(!hidden);
  const [items, setItems] = useState<Loaded["items"] | null>(null);
  const [next, setNext] = useState<Loaded["next"]>(null);
  const [why, setWhy] = useState<NoSuggestionsReason | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const latest = useRef(0); // the newest request: an older one's answer is dropped

  if (!hidden && !shown) setShown(true); // first shown: from now on it loads

  useEffect(() => {
    if (!shown) return;
    const request = ++latest.current;
    LOADERS[tab](filters, query, null)
      .then((page) => {
        if (request !== latest.current) return;
        setItems(page.items);
        setNext(page.next);
        setWhy(page.why ?? null);
        setError(null);
      })
      .catch((err: unknown) => {
        if (request !== latest.current) return;
        console.error(`Failed to load ${label}:`, err);
        setError("We couldn't load these trips right now. Check your connection and try again.");
      });
  }, [shown, tab, filters, query, label, attempt]);

  const changeFilters = useCallback((update: (f: BrowseFilters) => BrowseFilters) => {
    setItems(null); // the first page again, for the new filters
    setFilters(update);
  }, []);

  async function viewMore() {
    if (next === null || loadingMore) return;
    setLoadingMore(true);
    const request = latest.current;
    try {
      const page = await LOADERS[tab](filters, query, next);
      if (request !== latest.current) return;
      setItems((current) => [...(current ?? []), ...page.items]);
      setNext(page.next);
    } catch (err) {
      console.error(`Failed to load more ${label}:`, err);
      setError("We couldn't load more trips right now. Try again.");
    } finally {
      setLoadingMore(false);
    }
  }

  const trips = items?.map((i) => i.trip) ?? [];
  return (
    // Named by its tab; the page's heading says what's under it (HEADINGS).
    <section aria-labelledby={`browse-tab-${tab}`} id={`browse-${tab}`} role="tabpanel" hidden={hidden}>
      <div className="mb-4 grid gap-2 empty:hidden">
        {intro && !why && <p className="wp-body-sm" style={{ color: "var(--color-text-secondary)" }}>{intro}</p>}
        {why && explain && items && items.length > 0 && (
          <div className="wp-body-sm space-y-1" style={{ color: "var(--color-text-secondary)" }}>
            {why === "no_match" ? (
              // Nothing matched: one line, straight on to the stand-ins.
              <p>No trips match your styles yet. In the meantime, check out a few trips from the Waypoint team and the community:</p>
            ) : (
              <>
                {explain(why)}
                <p>Meanwhile, a few trips from the Waypoint team and other travelers:</p>
              </>
            )}
          </div>
        )}
      </div>
      {/* In the top panel, while this is the tab being viewed (the section keeps its filters while hidden). */}
      {!feature && !hidden && filtersSlot && createPortal(
        <SectionFilters id={tab} label={label} trips={trips} filters={filters} setFilters={changeFilters} />,
        filtersSlot,
      )}
      {error && items === null ? (
        <div className="wp-state" role="alert">
          <p className="wp-body">{error}</p>
          <div className="mt-6">
            <Button variant="secondary" onClick={() => setAttempt((n) => n + 1)}>Retry</Button>
          </div>
        </div>
      ) : items === null ? (
        // Shaped like what's coming: Suggested for You's banner and cards, or the tabs' cards, three to a row.
        <div aria-busy="true" aria-label={`Loading ${label}`} className={feature ? "space-y-8" : undefined}>
          {feature && <SuggestedTripCardSkeleton top />}
          <div className="grid auto-rows-fr gap-6 sm:grid-cols-2 xl:grid-cols-3">
            {[1, 2, 3].map((n) => <SuggestedTripCardSkeleton key={n} reason={feature} />)}
          </div>
        </div>
      ) : items.length === 0 ? (
        !feature && (hasFilters(filters) || query) ? (
          // Nothing listed fits what was asked for: plan one like it, the trip form filled in from it.
          <PlanItYourself href={planTripUrl(filters, query)} />
        ) : (
          <div className="wp-body-sm" style={{ color: "var(--color-text-secondary)" }}>
            {why && explain ? explain(why) : empty}
          </div>
        )
      ) : (
        <>
          {feature ? (
            // A feed of picks: the top one as a wide banner, then the rest two (on wide screens three) to a row.
            <div className="space-y-8">
              <SuggestedTripCard trip={items[0].trip} reason={items[0].reason} top />
              {items.length > 1 && (
                <div className="grid auto-rows-fr gap-6 sm:grid-cols-2 xl:grid-cols-3">
                  {items.slice(1).map(({ trip, reason }) => (
                    <SuggestedTripCard key={trip.id} trip={trip} reason={reason} />
                  ))}
                </div>
              )}
            </div>
          ) : (
            // The same cards as Suggested for You's, three to a row, without the reason.
            // Every row the same height (auto-rows-fr), so View itinerary lines up down the page as well as across it.
            <div className="grid auto-rows-fr gap-6 sm:grid-cols-2 xl:grid-cols-3">
              {items.map(({ trip }) => <SuggestedTripCard key={trip.id} trip={trip} />)}
            </div>
          )}
          <div className="mt-8 flex flex-col items-center gap-3">
            <p className="wp-caption" style={{ color: "var(--color-text-secondary)" }}>
              Showing {items.length} {label}{next === null ? "" : " so far"}
            </p>
            {error && <p className="wp-caption" role="alert" style={{ color: "var(--color-error)" }}>{error}</p>}
            {next !== null && (
              <Button variant="secondary" onClick={viewMore} loading={loadingMore} disabled={loadingMore}>
                View more
              </Button>
            )}
          </div>
        </>
      )}
    </section>
  );
}

/**
 * Browse Trips: trips other travelers made public and chose to list. Open to everyone, signed in or not. What's
 * looked at is kept in the URL (?tab=, q=, the open tab's filters, collection=), so a filtered view can be shared
 * and Back from a trip comes back to it.
 */
function BrowseTripsContent() {
  const { firebaseUser, loading: authLoading } = useAuth();
  const signedIn = Boolean(firebaseUser);
  const router = useRouter();
  const params = useSearchParams();
  // What the URL asked for when the page opened: read once (later changes to the URL are the page's own).
  const [fromUrl] = useState(() => {
    const tab = params.get("tab");
    return {
      tab: TABS.includes(tab as Tab) ? (tab as Tab) : null,
      q: params.get("q") ?? "",
      filters: filtersFromParams(params),
      collection: params.get("collection"),
    };
  });
  const [typed, setTyped] = useState(fromUrl.q);
  const [query, setQuery] = useState(fromUrl.q.trim()); // the search, once typing pauses: what the sections ask for
  useEffect(() => {
    const timer = setTimeout(() => setQuery(typed.trim()), SEARCH_PAUSE_MS);
    return () => clearTimeout(timer);
  }, [typed]);

  // One section at a time. Until the traveler picks: their suggestions when signed in, else the curated trips.
  const [filtersSlot, setFiltersSlot] = useState<HTMLDivElement | null>(null);
  const [pickedTab, setPickedTab] = useState<Tab | null>(fromUrl.tab);
  const tab: Tab = pickedTab ?? (signedIn ? "suggested" : "curated");
  const tabStripRef = useSelectedTabInView<HTMLDivElement>(tab);
  const tabs: { id: Tab; label: string }[] = [
    { id: "suggested", label: "Suggested for You" },
    { id: "collections", label: "Collections" },
    { id: "curated", label: "Curated" },
    { id: "community", label: "Community" },
  ];
  const [collection, setCollection] = useState<string | null>(fromUrl.tab === "collections" ? fromUrl.collection : null);
  // Each tab's filters as it last reported them, for the URL.
  const [tabFilters, setTabFilters] = useState<Partial<Record<Tab, BrowseFilters>>>({});
  const reportFilters = useCallback((t: Tab, f: BrowseFilters) => setTabFilters((prev) => ({ ...prev, [t]: f })), []);
  const initialFor = (t: Tab) => (fromUrl.tab === t ? fromUrl.filters : undefined);

  // Keep what's looked at in the URL: the tab, the search, and the open tab's filters (or collection).
  useEffect(() => {
    const next = new URLSearchParams();
    if (pickedTab) next.set("tab", pickedTab);
    if (query) next.set("q", query);
    if (tab === "collections") {
      if (collection) next.set("collection", collection);
    } else if (tab !== "suggested" && tabFilters[tab]) {
      filtersToParams(tabFilters[tab] as BrowseFilters, next);
    }
    const url = next.toString() ? `/browse?${next}` : "/browse";
    if (url !== `/browse${window.location.search}`) router.replace(url, { scroll: false });
  }, [pickedTab, tab, query, collection, tabFilters, router]);

  // Why Suggested for You has no picks of the traveler's own (it shows a few curated trips instead).
  const explain = (why: NoSuggestionsReason): ReactNode =>
    why === "signed_out" ? (
      <p>
        <a className="font-semibold underline" style={accentLink} href={`${routes.login}?next=${encodeURIComponent("/browse")}`}>
          Sign in
        </a>{" "}
        to see trips picked for the styles you like and the trips you&apos;ve planned.
      </p>
    ) : why === "no_taste" ? (
      <p>
        Add the trip styles you like to your{" "}
        <a className="font-semibold underline" style={accentLink} href={routes.profile}>profile</a>, or plan a trip, and
        trips that match will show here.
      </p>
    ) : (
      <p>No listed trips match your styles yet, leaving out places and styles you&apos;ve excluded. Check back soon.</p>
    );

  return (
    <main className="wp-container wp-section">
      {/* The top of the page on a panel of its own: the heading, search, tabs, and the open tab's filters and styles. */}
      <div className="wp-browse-top mb-8">
      {/* The open tab's heading on the left, the search beside it (below it on a narrow screen). */}
      <div className="mb-6 flex flex-col gap-4 md:flex-row md:items-end md:justify-between md:gap-8">
        <div className="min-w-0 grid gap-2">
          <span className="wp-eyebrow">{HEADINGS[tab].eyebrow}</span>
          <h1 className="wp-h2" aria-live="polite">{HEADINGS[tab].title}</h1>
        </div>
        <div className="w-full md:max-w-md md:shrink-0">
          <Input
            type="search"
            aria-label="Search trips"
            placeholder="Search by destination, trip name, creator, or style"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            adornment={
              <svg className="wp-input-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <circle cx="11" cy="11" r="7" />
                <path d="m20 20-3.5-3.5" />
              </svg>
            }
          />
        </div>
      </div>

      {/* The same switch as My Trips had between its trips and the curated ones. */}
      <div ref={tabStripRef} className="wp-segmented wp-segmented--scroll" role="tablist" aria-label="Which trips to show">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            id={`browse-tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls={`browse-${t.id}`}
            className="wp-segment whitespace-nowrap"
            onClick={() => setPickedTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>
      {/* The open tab's filters (TripSection puts them here). */}
      <div ref={setFiltersSlot} className="mt-6 empty:hidden" />
      </div>

      {/* Suggestions depend on who's signed in: they wait for that, and start over when it changes. */}
      {!authLoading && (
        <TripSection
          key={firebaseUser?.uid ?? "signed-out"}
          tab="suggested"
          hidden={tab !== "suggested"}
          feature
          query={query}
          empty={query ? "No suggestions match your search." : "No listed trips to suggest yet."}
          explain={explain}
          label="suggested trips"
          filtersSlot={filtersSlot}
        />
      )}
      <section aria-labelledby="browse-tab-collections" id="browse-collections" role="tabpanel" hidden={tab !== "collections"}>
        {tab === "collections" && <Collections query={query} open={collection} onOpen={setCollection} />}
      </section>
      <TripSection
        tab="curated"
        hidden={tab !== "curated"}
        query={query}
        empty={query ? "No curated trips match your search." : "No curated trips are listed yet."}
        label="curated trips"
        filtersSlot={filtersSlot}
        initialFilters={initialFor("curated")}
        onFiltersChange={reportFilters}
      />
      <TripSection
        tab="community"
        hidden={tab !== "community"}
        query={query}
        empty={query ? "No community trips match your search." : (
          <div className="space-y-3">
            <p>No travelers have listed a trip yet. Make one of yours public from its Share menu to list it here.</p>
            <Button href={routes.createTrip} size="sm">Plan a trip →</Button>
          </div>
        )}
        label="community trips"
        filtersSlot={filtersSlot}
        initialFilters={initialFor("community")}
        onFiltersChange={reportFilters}
      />
    </main>
  );
}

export default function BrowseTripsPage() {
  return (
    <Suspense fallback={null}>
      <BrowseTripsContent />
    </Suspense>
  );
}

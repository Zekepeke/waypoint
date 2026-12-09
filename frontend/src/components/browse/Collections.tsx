"use client";

import { useEffect, useRef, useState } from "react";

import SuggestedTripCard, { SuggestedTripCardSkeleton } from "@/components/browse/SuggestedTripCard";
import { Button } from "@/components/ui";
import { browseTripsPage, type BrowseTrip } from "@/lib/api";
import { loadCollections, peekCollections } from "@/lib/browseLoaders";
import {
  COLLECTIONS,
  collectionById,
  collectionFilters,
  planTripUrl,
  type TripCollection,
} from "@/lib/browseCollections";
import { MAX_TRIP_DAYS, NO_FILTERS, type BrowseFilters } from "@/lib/browseFilters";

/** Trips a row shows (and a collection's page loads at a time). */
const ROW_SIZE = 12;

/** Rows shown while the tab loads, before it's known which collections have trips. */
const LOADING_ROWS = 4;

/** A collection's trips: Waypoint's curated ones and travelers' rated 4.6 or higher ("collection"), the highest rated
 * first. */
function load(collection: TripCollection, query: string, cursor: string | null) {
  const f: BrowseFilters = collectionFilters(collection);
  return browseTripsPage({
    section: "collection",
    q: query,
    region: f.region === "all" ? null : f.region,
    styles: f.styles,
    budget: f.budget === "all" ? null : f.budget,
    minDays: f.minDays > 1 ? f.minDays : null,
    maxDays: f.maxDays < MAX_TRIP_DAYS ? f.maxDays : null,
    tripType: collection.tripType ?? null,
    sort: "rating_desc",
    cursor,
    limit: ROW_SIZE,
  });
}

/** Nothing listed fits: say so, and offer to plan one like it, the trip form filled in from what was looked for. */
export function PlanItYourself({ href }: { href: string }) {
  return (
    <div className="wp-plan-yourself" role="status">
      <p className="wp-body">No plans matching your requirements. Try planning one yourself!</p>
      <Button href={href}>Plan this trip</Button>
    </div>
  );
}

/** One collection as a row: its name and line, its best rated trips side by side, and See all. */
function CollectionRow({ collection, trips, more, onOpen }: {
  collection: TripCollection;
  /** Its trips; null while the tab loads. */
  trips: BrowseTrip[] | null;
  more: boolean;
  onOpen: () => void;
}) {
  const titleId = `collection-${collection.id}`;
  return (
    <section className="wp-collection" aria-labelledby={titleId}>
      <div className="wp-collection-head">
        <div className="min-w-0">
          <h2 id={titleId} className="wp-collection-title">{collection.title}</h2>
          <p className="wp-body-sm" style={{ color: "var(--color-text-secondary)" }}>{collection.blurb}</p>
        </div>
        {trips && (trips.length > 3 || more) && (
          <Button variant="secondary" size="sm" onClick={onOpen} aria-label={`See all ${collection.title}`}>
            See all
          </Button>
        )}
      </div>
      <ul className="wp-collection-row" aria-busy={trips === null}>
        {(trips ?? [null, null, null]).map((trip, i) => (
          <li key={trip?.id ?? `skeleton-${i}`} className="wp-collection-item">
            {trip ? <SuggestedTripCard trip={trip} /> : <SuggestedTripCardSkeleton />}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** One collection, all of it: its trips three to a row, a page at a time. */
function CollectionPage({ collection, query, onBack }: { collection: TripCollection; query: string; onBack: () => void }) {
  const [trips, setTrips] = useState<BrowseTrip[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);

  useEffect(() => {
    const request = ++latest.current;
    load(collection, query, null)
      .then((page) => {
        if (request !== latest.current) return;
        setTrips(page.items);
        setNext(page.nextCursor);
        setError(null);
      })
      .catch(() => {
        if (request === latest.current) setError("We couldn't load these trips right now. Try again.");
      });
  }, [collection, query]);

  async function viewMore() {
    if (!next || loadingMore) return;
    setLoadingMore(true);
    try {
      const page = await load(collection, query, next);
      setTrips((current) => [...(current ?? []), ...page.items]);
      setNext(page.nextCursor);
    } catch {
      setError("We couldn't load more trips right now. Try again.");
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <section aria-labelledby="collection-page-title">
      <button type="button" className="wp-collection-back" onClick={onBack}>← All collections</button>
      <h2 id="collection-page-title" className="wp-collection-title mt-3">{collection.title}</h2>
      <p className="wp-body-sm mb-6" style={{ color: "var(--color-text-secondary)" }}>{collection.blurb}</p>
      {error && trips === null ? (
        <p className="wp-body-sm" role="alert">{error}</p>
      ) : trips === null ? (
        <div className="grid auto-rows-fr gap-6 sm:grid-cols-2 xl:grid-cols-3" aria-busy="true">
          {[1, 2, 3].map((n) => <SuggestedTripCardSkeleton key={n} />)}
        </div>
      ) : trips.length === 0 ? (
        <PlanItYourself href={planTripUrl(collectionFilters(collection), query, collection.tripType)} />
      ) : (
        <>
          <div className="grid auto-rows-fr gap-6 sm:grid-cols-2 xl:grid-cols-3">
            {trips.map((trip) => <SuggestedTripCard key={trip.id} trip={trip} />)}
          </div>
          {next && (
            <div className="mt-8 flex justify-center">
              <Button variant="secondary" onClick={viewMore} loading={loadingMore} disabled={loadingMore}>View more</Button>
            </div>
          )}
        </>
      )}
    </section>
  );
}

/**
 * Browse Trips' Collections tab: the listed trips grouped by theme, a row each (the empty ones left out), and one
 * collection whole when it's opened (`open`, kept in the page's URL). The search narrows every row.
 */
export default function Collections({ query, open, onOpen }: {
  query: string;
  /** The collection opened (its id), or null for every row. */
  open: string | null;
  onOpen: (id: string | null) => void;
}) {
  // Every row in one request (GET /trips/browse/collections), the empty ones already left out.
  // As last loaded in this tab (Back from a trip): drawn at once, then asked for again below.
  const [rows, setRows] = useState<Record<string, { items: BrowseTrip[]; more: boolean }> | null>(() => {
    const kept = peekCollections(query);
    return kept ? Object.fromEntries(kept.collections.map((c) => [c.id, { items: c.items, more: c.more }])) : null;
  });
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const latest = useRef(0);

  useEffect(() => {
    if (open) return; // a collection opened whole loads its own trips
    const request = ++latest.current;
    loadCollections(query)
      .then((res) => {
        if (request !== latest.current) return;
        setRows(Object.fromEntries(res.collections.map((c) => [c.id, { items: c.items, more: c.more }])));
        setFailed(false);
      })
      .catch(() => {
        if (request === latest.current) setFailed(true);
      });
  }, [query, open, attempt]);

  const opened = collectionById(open);
  if (opened) return <CollectionPage collection={opened} query={query} onBack={() => onOpen(null)} />;
  if (failed && rows === null) {
    return (
      <div className="wp-state" role="alert">
        <p className="wp-body">We couldn&apos;t load the collections right now.</p>
        <div className="mt-6">
          <Button variant="secondary" onClick={() => setAttempt((n) => n + 1)}>Retry</Button>
        </div>
      </div>
    );
  }
  const shown = rows === null
    ? COLLECTIONS.slice(0, LOADING_ROWS)
    : COLLECTIONS.filter((c) => (rows[c.id]?.items.length ?? 0) > 0); // one no trip fits yet waits until one does
  return (
    <div className="space-y-10">
      {shown.map((c) => (
        <CollectionRow key={c.id} collection={c} trips={rows ? rows[c.id].items : null} more={rows?.[c.id]?.more ?? false}
          onOpen={() => onOpen(c.id)} />
      ))}
      {rows !== null && shown.length === 0 && <PlanItYourself href={planTripUrl(NO_FILTERS, query)} />}
    </div>
  );
}

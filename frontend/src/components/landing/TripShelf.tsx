"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { STYLES, createTripUrl, type StyleFilter, type TripFilters } from "@/components/landing/filters";
import { useAuth } from "@/context/AuthContext";
import { browseSuggested, browseTripsPage, listBrowseTrips, type BrowseTrip } from "@/lib/api";
import { routes } from "@/lib/routes";
import { useTripPreviewPrefetch } from "@/lib/tripPreviewPrefetch";
import PlaceAndPrice from "@/components/browse/TripPrice";
import { isCurated, tripRegions } from "@/lib/browseFilters";
import { getDefaultTripPhoto } from "@/lib/defaultTripPhotos";
import { shortPlaces } from "@/lib/placeNames";
import { STYLE_LABELS, durationBucket, type TripStyle } from "@/lib/premadeTrips";

interface TripShelfProps {
  filters: TripFilters;
  setStyle: (v: StyleFilter) => void;
  clearFilters: () => void;
}

/** A card-shaped placeholder while the trips load, so the row doesn't jump when they arrive. */
function SkeletonPostcard({ index }: { index: number }) {
  return (
    <li className="lp-post lp-post--skeleton" data-post aria-hidden="true" style={{ "--lp-i": index } as React.CSSProperties}>
      <div className="lp-post-link">
        <div className="lp-post-photo">
          <div className="wp-skeleton lp-skel-fill" />
        </div>
        <div className="lp-post-body">
          <div className="wp-skeleton lp-skel-meta" />
          <div className="wp-skeleton lp-skel-line" />
          <div className="wp-skeleton lp-skel-line lp-skel-line--short" />
          <div className="wp-skeleton lp-skel-button" />
        </div>
      </div>
    </li>
  );
}

/** At most this many newest trips on the shelf, when neither suggestions nor ranked trips could be loaded. */
const COMMUNITY_LIMIT = 12;
/** At most this many trips in each of the shelf's groupings (All trips, City breaks, Road trips, ...). */
export const PER_GROUP = 8;
/** The listed trips are ranked by reading this many at a time (the most the browse listing gives at once)... */
const RANKED_PAGE = 48;
/** ...over at most this many pages. */
const RANKED_PAGES = 4;

/** No trips, the same array every time (a new [] each render would redraw the row each render). */
const NO_TRIPS: BrowseTrip[] = [];

/** Where the shelf's trips came from, for its heading. */
type ShelfSource = "suggested" | "rated" | "newest";

/** Every listed trip (curated and community alike), best rated first; unrated ones last. */
async function rankedTrips(): Promise<BrowseTrip[]> {
  const trips: BrowseTrip[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < RANKED_PAGES; page++) {
    const result = await browseTripsPage({ section: "all", sort: "rating_desc", limit: RANKED_PAGE, cursor });
    trips.push(...result.items);
    cursor = result.nextCursor;
    if (!cursor) break;
  }
  return trips;
}
const SKELETON_COUNT = 4;
const OUTDOOR_STYLES = ["nature", "beaches", "adventure"];
const CITY_STYLES = ["sightseeing", "museums", "art", "history", "nightlife", "shopping", "landmarks"];

/**
 * Every shelf grouping a trip belongs to (one trip can be in several): a road trip is a road trip, food is food,
 * nature, beaches and adventure are outdoors, and a destination trip of sights and culture (or of nothing else) is a
 * city break.
 */
export function shelfStyles(trip: BrowseTrip): Set<TripStyle> {
  const groups = new Set<TripStyle>();
  if (trip.tripType === "road_trip") groups.add("road");
  if (trip.styles.includes("food")) groups.add("food");
  if (trip.styles.some((s) => OUTDOOR_STYLES.includes(s))) groups.add("outdoors");
  if (trip.tripType !== "road_trip" && (trip.styles.some((s) => CITY_STYLES.includes(s)) || groups.size === 0)) {
    groups.add("city");
  }
  return groups;
}

/** The grouping a trip's card names: its first, in the order above. */
function communityStyle(trip: BrowseTrip): TripStyle {
  const groups = shelfStyles(trip);
  return (["road", "food", "outdoors", "city"] as const).find((g) => groups.has(g)) ?? "city";
}

/** Whole days from start to end, both included. */
function tripDays(trip: BrowseTrip): number {
  const ms = Date.parse(trip.endDate) - Date.parse(trip.startDate);
  return Number.isFinite(ms) ? Math.max(1, Math.round(ms / 86_400_000) + 1) : 1;
}

/**
 * A trip a traveler made public and listed in Browse Trips, as a postcard that opens it read-only: the photo fills the
 * card with the trip's name and place over it, then a line about the trip, its description and View itinerary.
 */
function CommunityPostcard({ trip, index }: { trip: BrowseTrip; index: number }) {
  const days = tripDays(trip);
  const curated = isCurated(trip);
  const { firebaseUser } = useAuth();
  const prefetch = useTripPreviewPrefetch(trip.id, Boolean(firebaseUser));
  return (
    <li className="lp-post" data-post style={{ "--lp-i": index } as React.CSSProperties}>
      <Link className="lp-post-link" href={routes.tripPreview(trip.id)} draggable={false} {...prefetch}>
        <div className="lp-post-photo">
          {/* A trip's own photo can come from any host, so a plain img rather than next/image. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={trip.imageUrl || getDefaultTripPhoto(trip.destinationSummary).url}
            alt=""
            loading="lazy"
            className="lp-post-img"
            draggable={false}
            style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}
          />
          <span className="lp-post-shade" aria-hidden="true" />
          <span className="wp-badge lp-post-tag">{curated ? "Curated by Waypoint" : "Shared by a traveler"}</span>
          <span className="wp-card-chip wp-card-chip--end lp-post-days">{days} {days === 1 ? "day" : "days"}</span>
          <div className="lp-post-caption">
            <h3 className="lp-post-title">{trip.name}</h3>
            <PlaceAndPrice className="lp-post-where" place={shortPlaces(trip.destinationSummary)}
              title={trip.destinationSummary} costUsd={trip.costUsd} />
          </div>
        </div>
        <div className="lp-post-body">
          <span className="wp-meta">{STYLE_LABELS[communityStyle(trip)]} · {curated ? "Curated trip" : "Community trip"}</span>
          <p className="wp-body-sm lp-muted lp-post-blurb">
            {trip.description ||
              `${trip.ownerUsername ? `Planned by @${trip.ownerUsername}` : "Planned on Waypoint"}, at a ${trip.pace} pace.`}
          </p>
          <span className="wp-button wp-button--secondary wp-button--sm lp-post-cta">View itinerary</span>
        </div>
      </Link>
    </li>
  );
}

const ARROW = (d: string) => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={d} />
  </svg>
);

const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** The progress route under the row: a dotted wave that ripples as the row scrolls. Sizes in px. */
const WAVE = { amp: 7, length: 150, step: 6, pin: 32 };
/** The shelf as this browser last showed it, to show at once on the next visit while it's asked for again. */
const SHELF_MEMORY_KEY = "wp:landing-shelf";
const SHELF_MEMORY_MAX_AGE_MS = 24 * 60 * 60 * 1000;

type RememberedShelf = { trips: BrowseTrip[]; source: ShelfSource };
let rememberedRead: { raw: string | null; value: RememberedShelf | null } | null = null;
const noSubscription = () => () => {};

/** The remembered shelf, parsed once for as long as what's stored is the same (a store's snapshot must be stable). */
function readRememberedShelf(): RememberedShelf | null {
  let raw: string | null = null;
  try {
    raw = window.localStorage.getItem(SHELF_MEMORY_KEY);
  } catch {
    raw = null;
  }
  if (rememberedRead && rememberedRead.raw === raw) return rememberedRead.value;
  let value: RememberedShelf | null = null;
  try {
    const saved = raw ? (JSON.parse(raw) as { at?: number; trips?: BrowseTrip[]; source?: ShelfSource }) : null;
    if (saved?.at && Date.now() - saved.at <= SHELF_MEMORY_MAX_AGE_MS && Array.isArray(saved.trips)
      && saved.trips.length > 0 && saved.source) {
      value = { trips: saved.trips, source: saved.source };
    }
  } catch {
    value = null;
  }
  rememberedRead = { raw, value };
  return value;
}

function rememberShelf(trips: BrowseTrip[], source: ShelfSource): void {
  try {
    window.localStorage.setItem(SHELF_MEMORY_KEY, JSON.stringify({ at: Date.now(), trips: trips.slice(0, 60), source }));
  } catch {
    // Storage full or blocked: the next visit loads it as this one did.
  }
}

/** Radians the wave travels per px the row scrolls. */
const WAVE_SPEED = 0.012;

/**
 * Travelers' listed trips as a row of postcards the reader moves through sideways: swipe, drag with a mouse,
 * or use the arrows. A dotted route under the row tracks how far along it they are.
 */
export default function TripShelf({ filters, setStyle, clearFilters }: TripShelfProps) {
  const sectionRef = useRef<HTMLElement>(null);
  const trackRef = useRef<HTMLUListElement>(null);
  const railRef = useRef<HTMLDivElement>(null);
  const filtersRef = useRef<HTMLDivElement>(null);
  const waveRef = useRef<SVGPathElement>(null);
  const pinRef = useRef<HTMLSpanElement>(null);
  const [edges, setEdges] = useState({ start: true, end: false, fits: false });
  const [entered, setEntered] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const { firebaseUser, loading: authLoading } = useAuth();
  const uid = firebaseUser?.uid ?? null;

  // The signed-in traveler's Suggested for You first (the same list as Browse Trips), when there's enough to suggest
  // from, then every other listed trip, best rated first. Each grouping then shows the first PER_GROUP of these that
  // belong to it. With neither list to go on, the newest trips listed in Browse Trips.
  //
  // Shown as soon as there's something to show: the shelf this browser showed last time at once, the best rated as
  // soon as they're in (without waiting for sign-in to settle), and the traveler's suggestions put in front when they
  // arrive (the one list that waits for sign-in, and is built on the spot the first time).
  const [rated, setRated] = useState<{ attempt: number; trips: BrowseTrip[] | null } | null>(null);
  const [suggested, setSuggested] = useState<{ key: string; trips: BrowseTrip[] } | null>(null);
  const [newest, setNewest] = useState<{ attempt: number; trips: BrowseTrip[] | null } | null>(null);
  // Read in the browser only: the server renders the shelf without it (and so does hydration).
  const remembered = useSyncExternalStore(noSubscription, readRememberedShelf, () => null);

  useEffect(() => {
    let cancelled = false;
    Promise.resolve()
      .then(rankedTrips)
      .catch((err: unknown) => {
        console.warn("Couldn't load the best rated trips for the shelf:", err);
        return null;
      })
      .then((trips) => {
        if (!cancelled) setRated({ attempt, trips });
      });
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  const suggestKey = `${attempt}:${uid ?? ""}`;
  useEffect(() => {
    if (authLoading || !uid) return;
    let cancelled = false;
    browseSuggested()
      .then((page) => (page.why === null ? page.items.map((i) => i.trip) : []))
      .catch((err: unknown) => {
        console.warn("Couldn't load suggestions for the shelf:", err);
        return [];
      })
      .then((trips) => {
        if (!cancelled) setSuggested({ key: `${attempt}:${uid}`, trips });
      });
    return () => {
      cancelled = true;
    };
  }, [attempt, authLoading, uid]);

  const ratedNow = rated?.attempt === attempt ? rated.trips : undefined;
  // Signed out, there's nothing to suggest; signed in, the suggestions for this traveler (none yet: still coming).
  const suggestedNow = !authLoading && !uid ? NO_TRIPS : suggested?.key === suggestKey ? suggested.trips : undefined;
  const nothingRanked = ratedNow !== undefined && (ratedNow ?? []).length === 0 && suggestedNow !== undefined
    && suggestedNow.length === 0;
  useEffect(() => {
    if (!nothingRanked) return;
    let cancelled = false;
    listBrowseTrips(COMMUNITY_LIMIT)
      .then((trips) => trips.slice(0, COMMUNITY_LIMIT))
      .catch((err: unknown) => {
        console.warn("Couldn't load travelers' trips for the shelf:", err);
        return null;
      })
      .then((trips) => {
        if (!cancelled) setNewest({ attempt, trips });
      });
    return () => {
      cancelled = true;
    };
  }, [nothingRanked, attempt]);

  // Memoized: the row redraws (sync, below) whenever this changes, and redrawing sets state.
  const latestNewest = newest?.attempt === attempt ? newest.trips : undefined;
  const community = useMemo((): { status: "loading" | "ready" | "failed"; trips: BrowseTrip[]; source?: ShelfSource } => {
    if (ratedNow !== undefined && !nothingRanked) {
      const seen = new Set<string>();
      const mine = suggestedNow ?? [];
      const trips = [...mine, ...(ratedNow ?? [])].filter((t) => !seen.has(t.id) && Boolean(seen.add(t.id)));
      if (trips.length > 0) return { status: "ready", trips, source: mine.length > 0 ? "suggested" : "rated" };
    }
    if (nothingRanked) {
      if (latestNewest) return { status: "ready", trips: latestNewest, source: "newest" };
      if (latestNewest === null) return { status: "failed", trips: [] };
    }
    if (suggestedNow && suggestedNow.length > 0) return { status: "ready", trips: suggestedNow, source: "suggested" };
    if (remembered && attempt === 0) return { status: "ready", ...remembered };
    return { status: "loading", trips: [] };
  }, [ratedNow, suggestedNow, nothingRanked, latestNewest, remembered, attempt]);

  // Remember the shelf once it's settled, for the next visit to show at once.
  // Saved only when which trips it shows changes: saving changes what's remembered, which builds the list again.
  const settled = community.status === "ready" && ratedNow !== undefined && suggestedNow !== undefined;
  const shownKey = settled ? `${community.source}:${community.trips.map((t) => t.id).join(",")}` : "";
  const shownRef = useRef({ trips: community.trips, source: community.source });
  useEffect(() => {
    shownRef.current = { trips: community.trips, source: community.source };
  });
  useEffect(() => {
    const { trips, source } = shownRef.current;
    if (shownKey && source) rememberShelf(trips, source);
  }, [shownKey]);

  const retryTrips = () => setAttempt((n) => n + 1);

  const { region, style, duration } = filters;
  // The grouping's first PER_GROUP, in the shelf's order (suggestions, then best rated).
  const shownCommunityTrips = community.trips
    .filter(
      (t) =>
        (region === "all" || tripRegions(t).has(region)) &&
        (style === "all" || shelfStyles(t).has(style)) &&
        (duration === "all" || durationBucket(tripDays(t)) === duration),
    )
    .slice(0, PER_GROUP);
  const shelfCount = shownCommunityTrips.length;
  const loading = community.status === "loading";

  // Cards slide in the first time the shelf comes into view.
  useEffect(() => {
    const section = sectionRef.current;
    if (!section) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setEntered(true);
        observer.disconnect();
      }
    }, { threshold: 0.2 });
    observer.observe(section);
    return () => observer.disconnect();
  }, []);

  // Progress along the row, the arrow states, and each photo's drift, kept in step with the scroll.
  const sync = useCallback(() => {
    const track = trackRef.current;
    const section = sectionRef.current;
    if (!track || !section) return;
    const max = track.scrollWidth - track.clientWidth;
    // Nothing to scroll: the whole row is showing, so the pin rests at the end of its route.
    const fits = max <= 1;
    const p = fits ? 1 : track.scrollLeft / max;
    section.style.setProperty("--lp-shelf-p", p.toFixed(4));

    // Redraw the wave with its phase tied to the scroll, and set the pin on it at the row's progress.
    const rail = railRef.current;
    if (rail && waveRef.current && pinRef.current) {
      const { width: w, height: h } = rail.getBoundingClientRect();
      const phase = reduceMotion() ? 0 : track.scrollLeft * WAVE_SPEED;
      const yAt = (x: number) => h / 2 + WAVE.amp * Math.sin((x / WAVE.length) * Math.PI * 2 - phase);
      let d = `M0 ${yAt(0).toFixed(1)}`;
      for (let x = WAVE.step; x < w + WAVE.step; x += WAVE.step) d += ` L${Math.min(x, w)} ${yAt(Math.min(x, w)).toFixed(1)}`;
      waveRef.current.setAttribute("d", d);
      const px = WAVE.pin / 2 + p * (w - WAVE.pin);
      pinRef.current.style.transform = `translate(${(px - WAVE.pin / 2).toFixed(1)}px, ${(yAt(px) - WAVE.pin / 2).toFixed(1)}px)`;
      pinRef.current.setAttribute("aria-valuenow", String(Math.round(p * 100)));
    }
    const next = { start: track.scrollLeft < 4, end: track.scrollLeft > max - 4, fits };
    setEdges((e) => (e.start === next.start && e.end === next.end && e.fits === next.fits ? e : next));
    const box = track.getBoundingClientRect();
    track.querySelectorAll<HTMLElement>("[data-post]").forEach((card) => {
      const r = card.getBoundingClientRect();
      const offset = (r.left + r.width / 2 - (box.left + box.width / 2)) / box.width;
      card.style.setProperty("--lp-drift", `${(offset * -8).toFixed(2)}%`);
    });
  }, []);

  useEffect(() => {
    const track = trackRef.current;
    if (!track) return;
    let frame = 0;
    const schedule = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        sync();
      });
    };
    sync();
    track.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule, { passive: true });
    return () => {
      track.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      cancelAnimationFrame(frame);
    };
  }, [sync]);

  // On a phone the chips scroll sideways: bring the chosen one into view (the hero's search can choose it from afar).
  useEffect(() => {
    const box = filtersRef.current;
    const chip = box?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (!box || !chip) return;
    const b = box.getBoundingClientRect();
    const c = chip.getBoundingClientRect();
    if (c.left < b.left) box.scrollLeft += c.left - b.left - 16;
    else if (c.right > b.right) box.scrollLeft += c.right - b.right + 16;
  }, [filters.style]);

  // A new filter starts the row from the beginning.
  useEffect(() => {
    trackRef.current?.scrollTo({ left: 0 });
    sync();
  }, [region, style, duration, sync]);

  // Trips arriving lengthen the row: redraw the progress and arrows for it.
  useEffect(() => {
    sync();
  }, [community, sync]);

  // Click and drag with a mouse; touch and trackpads scroll natively.
  useEffect(() => {
    const track = trackRef.current;
    if (!track) return;
    let startX = 0;
    let startLeft = 0;
    let moved = false;
    let pointer: number | null = null;
    const down = (e: PointerEvent) => {
      if (e.pointerType !== "mouse" || e.button !== 0) return;
      pointer = e.pointerId;
      startX = e.clientX;
      startLeft = track.scrollLeft;
      moved = false;
    };
    const move = (e: PointerEvent) => {
      if (pointer !== e.pointerId) return;
      const dx = e.clientX - startX;
      if (!moved && Math.abs(dx) < 6) return;
      if (!moved) {
        moved = true;
        track.setPointerCapture(e.pointerId);
        track.dataset.dragging = "";
      }
      track.scrollLeft = startLeft - dx;
    };
    const up = (e: PointerEvent) => {
      if (pointer !== e.pointerId) return;
      pointer = null;
      delete track.dataset.dragging;
    };
    // A drag ends on a card; swallow the click it would otherwise send.
    const click = (e: MouseEvent) => {
      if (!moved) return;
      e.preventDefault();
      e.stopPropagation();
      moved = false;
    };
    track.addEventListener("pointerdown", down);
    track.addEventListener("pointermove", move);
    track.addEventListener("pointerup", up);
    track.addEventListener("pointercancel", up);
    track.addEventListener("click", click, true);
    return () => {
      track.removeEventListener("pointerdown", down);
      track.removeEventListener("pointermove", move);
      track.removeEventListener("pointerup", up);
      track.removeEventListener("pointercancel", up);
      track.removeEventListener("click", click, true);
    };
  }, []);

  // The pin is a slider: drag it, or press anywhere on the wave, and the row follows.
  useEffect(() => {
    const rail = railRef.current;
    const track = trackRef.current;
    if (!rail || !track) return;
    let pointer: number | null = null;
    const seek = (clientX: number) => {
      const r = rail.getBoundingClientRect();
      const p = Math.max(0, Math.min(1, (clientX - r.left - WAVE.pin / 2) / (r.width - WAVE.pin)));
      track.scrollLeft = p * (track.scrollWidth - track.clientWidth);
    };
    const down = (e: PointerEvent) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      pointer = e.pointerId;
      rail.setPointerCapture(e.pointerId);
      rail.dataset.dragging = "";
      // Snapping would fight the pin while it is held.
      track.dataset.dragging = "";
      pinRef.current?.focus({ preventScroll: true });
      seek(e.clientX);
      e.preventDefault();
    };
    const move = (e: PointerEvent) => {
      if (pointer === e.pointerId) seek(e.clientX);
    };
    const up = (e: PointerEvent) => {
      if (pointer !== e.pointerId) return;
      pointer = null;
      delete rail.dataset.dragging;
      delete track.dataset.dragging;
    };
    rail.addEventListener("pointerdown", down);
    rail.addEventListener("pointermove", move);
    rail.addEventListener("pointerup", up);
    rail.addEventListener("pointercancel", up);
    return () => {
      rail.removeEventListener("pointerdown", down);
      rail.removeEventListener("pointermove", move);
      rail.removeEventListener("pointerup", up);
      rail.removeEventListener("pointercancel", up);
    };
  }, []);

  const onPinKey = (e: React.KeyboardEvent) => {
    const track = trackRef.current;
    if (!track) return;
    const behavior = reduceMotion() ? "auto" : "smooth";
    if (e.key === "ArrowRight" || e.key === "ArrowDown") step(1);
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") step(-1);
    else if (e.key === "Home") track.scrollTo({ left: 0, behavior });
    else if (e.key === "End") track.scrollTo({ left: track.scrollWidth, behavior });
    else return;
    e.preventDefault();
  };

  const step = (dir: 1 | -1) => {
    const track = trackRef.current;
    const card = track?.querySelector<HTMLElement>("[data-post]");
    if (!track || !card) return;
    const gap = parseFloat(getComputedStyle(track).columnGap || "0");
    const by = (card.getBoundingClientRect().width + gap) * Math.max(1, Math.floor(track.clientWidth / (card.offsetWidth + gap)) - 1);
    track.scrollBy({ left: dir * by, behavior: reduceMotion() ? "auto" : "smooth" });
  };

  return (
    <section className="lp-shelf" id="trips" ref={sectionRef} aria-labelledby="lp-trips-title" data-entered={entered || undefined} data-fits={edges.fits || undefined}>
      <div className="lp-shelf-head">
        <div className="lp-head-stack">
          <span className="wp-eyebrow">{community.source === "suggested"
            ? "Suggested for you"
            : community.source === "rated"
            ? "Top rated by travelers"
            : "Shared by travelers"}</span>
          <h2 className="lp-title" id="lp-trips-title">
            Start from someone else&apos;s <span className="wp-emphasis">good idea</span>
          </h2>
        </div>
        <div className="lp-shelf-side">
        {/* Every trip on the shelf, and more, with filters: Browse Trips. Above the shelf's own controls. */}
        <Link className="wp-button wp-button--secondary wp-button--sm lp-shelf-browse" href={routes.browseTrips} draggable={false}>
          Browse the full collection
          {ARROW("M5 12h14M13 6l6 6-6 6")}
        </Link>
        <div className="lp-shelf-controls">
          <div className="lp-filters" role="group" aria-label="Filter trips by style" ref={filtersRef}>
            {STYLES.map((s) => (
              <button
                key={s.value}
                type="button"
                className="wp-chip"
                aria-pressed={style === s.value}
                onClick={() => setStyle(s.value)}
              >
                {s.chip}
              </button>
            ))}
          </div>
          <div className="lp-shelf-arrows">
            {/* aria-disabled, not disabled: Firefox restores a button's disabled state from before a reload onto the
                server's HTML, which then doesn't match the page's first render (a hydration mismatch). */}
            <button type="button" className="lp-shelf-arrow" aria-label="Previous trips" aria-disabled={edges.start}
              onClick={() => !edges.start && step(-1)}>
              {ARROW("M19 12H5M11 6l-6 6 6 6")}
            </button>
            <button type="button" className="lp-shelf-arrow" aria-label="More trips" aria-disabled={edges.end}
              onClick={() => !edges.end && step(1)}>
              {ARROW("M5 12h14M13 6l6 6-6 6")}
            </button>
          </div>
        </div>
        </div>
      </div>

      <ul className="lp-shelf-track" ref={trackRef} aria-label="Travelers' trips" aria-busy={loading}>
        {loading ? (
          <>
            <li className="sr-only">Loading travelers&apos; trips</li>
            {Array.from({ length: SKELETON_COUNT }, (_, i) => (
              <SkeletonPostcard key={i} index={i} />
            ))}
          </>
        ) : (
          <>
            {shownCommunityTrips.map((t, i) => (
              <CommunityPostcard key={`community-${t.id}`} trip={t} index={i} />
            ))}
            {community.status === "failed" ? (
              <li className="lp-post lp-post--end" data-post style={{ "--lp-i": shelfCount } as React.CSSProperties}>
                <div className="lp-post-end" role="status">
                  <h3 className="lp-post-title">Trips aren&apos;t loading right now</h3>
                  <p className="wp-body-sm lp-muted">You can try again, or start a trip of your own.</p>
                  <div className="lp-post-actions">
                    <button type="button" className="wp-button wp-button--secondary" onClick={retryTrips}>
                      Try again
                    </button>
                    <Link className="wp-button wp-button--primary" href={createTripUrl(filters)} draggable={false}>
                      Plan your own
                    </Link>
                  </div>
                </div>
              </li>
            ) : shelfCount === 0 ? (
              <li className="lp-post lp-post--end" data-post style={{ "--lp-i": 0 } as React.CSSProperties}>
                <div className="lp-post-end">
                  {community.trips.length === 0 ? (
                    <>
                      <h3 className="lp-post-title">No shared trips yet</h3>
                      <p className="wp-body-sm lp-muted">Make a trip public and list it in Browse Trips to see it here.</p>
                      <Link className="wp-button wp-button--primary" href={createTripUrl(filters)} draggable={false}>
                        Plan your own
                      </Link>
                    </>
                  ) : (
                    <>
                      <h3 className="lp-post-title">No trips match those filters</h3>
                      <p className="wp-body-sm lp-muted">Try a different destination, style, or length.</p>
                      <button type="button" className="wp-button wp-button--secondary" onClick={clearFilters}>
                        Clear filters
                      </button>
                    </>
                  )}
                </div>
              </li>
            ) : (
              <li className="lp-post lp-post--end" data-post style={{ "--lp-i": shelfCount } as React.CSSProperties}>
                <div className="lp-post-end">
                  <h3 className="lp-post-title">Somewhere else in mind?</h3>
                  <p className="wp-body-sm lp-muted">Tell us where, for how long, and how you like to travel.</p>
                  <Link className="wp-button wp-button--primary" href={createTripUrl(filters)} draggable={false}>
                    Plan your own
                  </Link>
                </div>
              </li>
            )}
          </>
        )}
      </ul>

      <div className="lp-shelf-progress" ref={railRef}>
        <svg className="lp-shelf-wave" aria-hidden="true" focusable="false">
          <path ref={waveRef} />
        </svg>
        <span
          className="wp-marker lp-shelf-pin"
          ref={pinRef}
          role="slider"
          aria-hidden={edges.fits || undefined}
          tabIndex={edges.fits ? -1 : 0}
          aria-label="Scroll through the trips"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={0}
          onKeyDown={onPinKey}
        >
          {ARROW("M5 12h14M13 6l6 6-6 6")}
        </span>
      </div>
    </section>
  );
}

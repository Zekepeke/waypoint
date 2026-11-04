"use client";

import Image from "next/image";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { STYLES, createTripUrl, matchesFilters, type StyleFilter, type TripFilters } from "@/components/landing/filters";
import { listBrowseTrips, listFeaturedTrips, type BrowseTrip, type FeaturedTrip } from "@/lib/api";
import { getDefaultTripPhoto } from "@/lib/defaultTripPhotos";
import { STYLE_LABELS, durationBucket, routeMotif, shelfTrips, type ShelfTrip, type TripStyle } from "@/lib/premadeTrips";
import { routes } from "@/lib/routes";
import { needsCredit, tripPhotos } from "@/lib/tripPhotos";

interface TripShelfProps {
  filters: TripFilters;
  setStyle: (v: StyleFilter) => void;
  clearFilters: () => void;
}

/** The first and last points of a trip's route motif, for its start and end pins. */
function routeEnds(d: string): [[number, number], [number, number]] {
  const n = d.match(/-?[\d.]+/g)?.map(Number) ?? [0, 0, 0, 0];
  return [[n[0], n[1]], [n[n.length - 2], n[n.length - 1]]];
}

/** A premade trip: a real public trip, opened read-only. Its length, stop count and path come from the trip itself. */
function Postcard({ item, index }: { item: ShelfTrip; index: number }) {
  const { trip, content } = item;
  const photo = tripPhotos[content.slug];
  const route = routeMotif(trip.route);
  return (
    <li className="lp-post" data-post style={{ "--lp-i": index } as React.CSSProperties}>
      <Link className="lp-post-link" href={routes.tripPreview(trip.id)} draggable={false}>
        <div className="lp-post-photo">
          {photo ? (
            <Image src={photo.src} alt={photo.alt} fill sizes="(max-width: 1023px) 80vw, 26rem" className="lp-post-img" draggable={false} />
          ) : (
            <div className="wp-image-fallback" />
          )}
          <span className="wp-badge lp-post-place">{content.place}</span>
          {photo && needsCredit(photo) && (
            <span className="wp-card-chip wp-card-chip--start wp-card-credit">{photo.credit}, {photo.license}</span>
          )}
          <span className="wp-card-chip wp-card-chip--end">{trip.days} {trip.days === 1 ? "day" : "days"}</span>
        </div>
        <div className="lp-post-body">
          <div className="lp-post-text">
            <h3 className="lp-post-title">{content.title}</h3>
            <p className="wp-body-sm lp-muted">{content.blurb}</p>
          </div>
          <div className="lp-post-foot">
            <svg className="lp-post-route" viewBox="0 0 300 200" aria-hidden="true" focusable="false">
              <path d={route.d} />
              <circle cx={route.start[0]} cy={route.start[1]} r="14" />
              <circle cx={route.end[0]} cy={route.end[1]} r="14" />
            </svg>
            <span className="wp-meta">
              {STYLE_LABELS[content.style]} · {trip.stops} stops
            </span>
          </div>
        </div>
      </Link>
    </li>
  );
}

/** A card-shaped placeholder while the premade trips load, so the row doesn't jump when they arrive. */
function SkeletonPostcard({ index }: { index: number }) {
  return (
    <li className="lp-post lp-post--skeleton" data-post aria-hidden="true" style={{ "--lp-i": index } as React.CSSProperties}>
      <div className="lp-post-link">
        <div className="lp-post-photo">
          <div className="wp-skeleton lp-skel-fill" />
        </div>
        <div className="lp-post-body">
          <div className="lp-post-text">
            <div className="wp-skeleton lp-skel-title" />
            <div className="wp-skeleton lp-skel-line" />
            <div className="wp-skeleton lp-skel-line lp-skel-line--short" />
          </div>
          <div className="lp-post-foot">
            <div className="wp-skeleton lp-skel-route" />
            <div className="wp-skeleton lp-skel-meta" />
          </div>
        </div>
      </div>
    </li>
  );
}

/** At most this many travelers' trips join the curated ones, newest first. */
const COMMUNITY_LIMIT = 12;
const SKELETON_COUNT = 4;
/**
 * A route motif for a traveler's trip, which has no hand-drawn one: a curve shaped like the curated trips' (same
 * viewBox, same left-to-right sweep) with its bends picked from the trip's id, so each trip gets its own and keeps it.
 */
function communityRoute(tripId: string): string {
  // FNV-1a hash of the id seeds a small PRNG (mulberry32).
  let seed = 2166136261;
  for (let i = 0; i < tripId.length; i++) seed = Math.imul(seed ^ tripId.charCodeAt(i), 16777619);
  const rand = () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t ^= t + Math.imul(t ^ (t >>> 7), 61 | t);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const between = (lo: number, hi: number) => Math.round(lo + rand() * (hi - lo));
  // Alternate high and low control points so the line bends the way the curated ones do.
  const up = rand() < 0.5;
  const y = (high: boolean) => (high ? between(40, 90) : between(110, 170));
  return (
    `M${between(10, 20)} ${y(!up)} ` +
    `C ${between(70, 90)} ${y(up)}, ${between(110, 150)} ${y(!up)}, ${between(170, 210)} ${y(up)} ` +
    `S ${between(250, 270)} ${y(!up)}, ${between(285, 296)} ${y(rand() < 0.5)}`
  );
}

/** The shelf style a traveler's trip files under, from its type and trip styles. */
function communityStyle(trip: BrowseTrip): TripStyle {
  if (trip.tripType === "road_trip") return "road";
  if (trip.styles.includes("food")) return "food";
  if (trip.styles.some((s) => s === "nature" || s === "beaches" || s === "adventure")) return "outdoors";
  return "city";
}

/** Whole days from start to end, both included. */
function tripDays(trip: BrowseTrip): number {
  const ms = Date.parse(trip.endDate) - Date.parse(trip.startDate);
  return Number.isFinite(ms) ? Math.max(1, Math.round(ms / 86_400_000) + 1) : 1;
}

/** A trip a traveler made public and listed in Browse Trips, as a postcard that opens it read-only. */
function CommunityPostcard({ trip, index }: { trip: BrowseTrip; index: number }) {
  const days = tripDays(trip);
  const route = communityRoute(trip.id);
  const [start, end] = routeEnds(route);
  return (
    <li className="lp-post" data-post style={{ "--lp-i": index } as React.CSSProperties}>
      <Link className="lp-post-link" href={`/trip-planning?id=${encodeURIComponent(trip.id)}`} draggable={false}>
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
          <span className="wp-badge lp-post-place">{trip.destinationSummary}</span>
          <span className="wp-card-chip wp-card-chip--start">Shared by a traveler</span>
          <span className="wp-card-chip wp-card-chip--end">{days} {days === 1 ? "day" : "days"}</span>
        </div>
        <div className="lp-post-body">
          <div className="lp-post-text">
            <h3 className="lp-post-title">{trip.name}</h3>
            <p className="wp-body-sm lp-muted">
              {trip.ownerUsername ? `Planned by @${trip.ownerUsername}` : "Planned on Waypoint"}, at a {trip.pace} pace.
            </p>
          </div>
          <div className="lp-post-foot">
            <svg className="lp-post-route" viewBox="0 0 300 200" aria-hidden="true" focusable="false">
              <path d={route} />
              <circle cx={start[0]} cy={start[1]} r="14" />
              <circle cx={end[0]} cy={end[1]} r="14" />
            </svg>
            <span className="wp-meta">{STYLE_LABELS[communityStyle(trip)]} · Community trip</span>
          </div>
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
/** Radians the wave travels per px the row scrolls. */
const WAVE_SPEED = 0.012;

/**
 * The premade trips as a row of postcards the reader moves through sideways: swipe, drag with a mouse,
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
  const [communityTrips, setCommunityTrips] = useState<BrowseTrip[]>([]);
  const [featured, setFeatured] = useState<{ status: "loading" | "ready" | "failed"; trips: FeaturedTrip[] }>({
    status: "loading",
    trips: [],
  });
  const [attempt, setAttempt] = useState(0);

  // The premade trips are real public trips: their cards need the trips' own numbers, so there is no card until they
  // load, and no made-up one if they can't (a card for a trip that won't open would be a dead link).
  useEffect(() => {
    let cancelled = false;
    listFeaturedTrips()
      .then((trips) => {
        if (!cancelled) setFeatured({ status: trips.length > 0 ? "ready" : "failed", trips });
      })
      .catch((err: unknown) => {
        console.warn("Couldn't load the premade trips for the shelf:", err);
        if (!cancelled) setFeatured({ status: "failed", trips: [] });
      });
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  const retryFeatured = () => {
    setFeatured({ status: "loading", trips: [] });
    setAttempt((n) => n + 1);
  };

  // Travelers' listed trips join them once they load; if they can't, the shelf is just the premade set.
  useEffect(() => {
    let cancelled = false;
    listBrowseTrips(COMMUNITY_LIMIT)
      .then((result) => {
        if (!cancelled) setCommunityTrips(result.slice(0, COMMUNITY_LIMIT));
      })
      .catch((err: unknown) => console.warn("Couldn't load travelers' trips for the shelf:", err));
    return () => {
      cancelled = true;
    };
  }, []);

  const { region, style, duration } = filters;
  const trips = shelfTrips(featured.trips).filter((t) => matchesFilters(t, filters));
  // A traveler's trip has no region to filter by, so it only shows when every region is.
  const shownCommunityTrips = communityTrips.filter(
    (t) =>
      region === "all" &&
      (style === "all" || communityStyle(t) === style) &&
      (duration === "all" || durationBucket(tripDays(t)) === duration),
  );
  const shelfCount = trips.length + shownCommunityTrips.length;
  const loading = featured.status === "loading";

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
  }, [communityTrips, featured, sync]);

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
          <span className="wp-eyebrow">Premade trips</span>
          <h2 className="lp-title" id="lp-trips-title">
            Start from someone else&apos;s <span className="wp-emphasis">good idea</span>
          </h2>
        </div>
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
            <button type="button" className="lp-shelf-arrow" aria-label="Previous trips" disabled={edges.start} onClick={() => step(-1)}>
              {ARROW("M19 12H5M11 6l-6 6 6 6")}
            </button>
            <button type="button" className="lp-shelf-arrow" aria-label="More trips" disabled={edges.end} onClick={() => step(1)}>
              {ARROW("M5 12h14M13 6l6 6-6 6")}
            </button>
          </div>
        </div>
      </div>

      <ul className="lp-shelf-track" ref={trackRef} aria-label="Premade trips" aria-busy={loading}>
        {loading ? (
          <>
            <li className="sr-only">Loading premade trips</li>
            {Array.from({ length: SKELETON_COUNT }, (_, i) => (
              <SkeletonPostcard key={i} index={i} />
            ))}
          </>
        ) : (
          <>
            {trips.map((t, i) => (
              <Postcard key={t.trip.id} item={t} index={i} />
            ))}
            {shownCommunityTrips.map((t, i) => (
              <CommunityPostcard key={`community-${t.id}`} trip={t} index={trips.length + i} />
            ))}
            {featured.status === "failed" ? (
              <li className="lp-post lp-post--end" data-post style={{ "--lp-i": shelfCount } as React.CSSProperties}>
                <div className="lp-post-end" role="status">
                  <h3 className="lp-post-title">Premade trips aren&apos;t loading right now</h3>
                  <p className="wp-body-sm lp-muted">You can try again, or start a trip of your own.</p>
                  <div className="lp-post-actions">
                    <button type="button" className="wp-button wp-button--secondary" onClick={retryFeatured}>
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
                  <h3 className="lp-post-title">No trips match those filters</h3>
                  <p className="wp-body-sm lp-muted">Try a different destination, style, or length.</p>
                  <button type="button" className="wp-button wp-button--secondary" onClick={clearFilters}>
                    Clear filters
                  </button>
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

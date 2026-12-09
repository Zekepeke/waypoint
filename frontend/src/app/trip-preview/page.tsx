"use client";

import Icon from "@/components/Icon";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";

import { AVAILABLE_STYLES } from "@/app/trips/create/page";
import CopyTripDialog from "@/components/CopyTripDialog";
import PhotoCredit from "@/components/PhotoCredit";
import PlaceImage from "@/components/PlaceImage";
import TripUnavailable, { type TripUnavailableReason } from "@/components/TripUnavailable";
import FullTripMap from "@/components/preview/FullTripMap";
import { formatUsd } from "@/components/itinerary/BudgetTracker";
import { useAuth } from "@/context/AuthContext";
import {
  ApiError,
  getTripPreview,
  type BudgetSummary,
  type PlanActivity,
  type PlanDay,
  type TripPreview,
  type TripResponse,
} from "@/lib/api";
import { isCurated } from "@/lib/browseFilters";
import { getDefaultTripPhoto } from "@/lib/defaultTripPhotos";
import { shortPlaces } from "@/lib/placeNames";
import { routes } from "@/lib/routes";
import { takeTripPreview } from "@/lib/tripPreviewPrefetch";

/**
 * A trip as Browse Trips and the homepage show it: a showcase of what the trip is (its photo, where it goes, its days
 * and their places, what it costs) for deciding whether to make it yours, with Copy to My Trips as the one action.
 * Read-only for everyone; a trip's own people get a way into the planner. Shared links still open the planner's
 * read-only view (/trip-planning), which keeps every detail.
 */

const STYLE_LABEL = new Map(AVAILABLE_STYLES.map((s) => [s.value, s.label]));
const MAX_MAP_PINS = 40; // the static map's URL stays well under Mapbox's limit
const MAPBOX_TOKEN = process.env.NEXT_PUBLIC_MAPBOX_TOKEN || "";

function clock(time?: string | null): string {
  const [h, m] = (time ?? "").split(":").map(Number);
  if (!Number.isFinite(h)) return "";
  const suffix = h >= 12 ? "PM" : "AM";
  return `${((h + 11) % 12) + 1}:${String(m || 0).padStart(2, "0")} ${suffix}`;
}

function tripDays(trip: Pick<TripResponse, "startDate" | "endDate">): number {
  const ms = Date.parse(trip.endDate) - Date.parse(trip.startDate);
  return Number.isFinite(ms) ? Math.max(1, Math.round(ms / 86_400_000) + 1) : 1;
}

/** Places worth a visit (not meals), in plan order. */
function sights(days: PlanDay[]): PlanActivity[] {
  return days.flatMap((d) => d.activities.filter((a) => !a.isMeal && a.placeId));
}

/** The few places the trip is best known for: the best scored, those with a photo first. */
function highlights(days: PlanDay[], count = 4): PlanActivity[] {
  return [...sights(days)]
    .sort((a, b) => Number(Boolean(b.imageUrl)) - Number(Boolean(a.imageUrl)) || (b.score ?? 0) - (a.score ?? 0))
    .slice(0, count);
}

/** What one traveler spends on the whole trip, counting estimates for what it leaves out (the way there), and their
 * share of a room (the trip's hotel prices, else the estimate). */
function costLines(budget: BudgetSummary): { label: string; usd: number }[] {
  const travel = budget.transport.kind !== "none" ? budget.transport.usd : budget.transportEstimate?.usd ?? 0;
  const lodging = budget.lodgingUsd ?? budget.lodgingEstimateUsd ?? 0;
  return [
    { label: "Sights & activities", usd: budget.activitiesUsd },
    { label: "Food & drink", usd: budget.mealsUsd },
    { label: "Getting around", usd: budget.localTransitUsd },
    { label: budget.lodgingIncluded ? "Accommodations" : "Accommodations (est.)", usd: lodging },
    { label: "Travel (est.)", usd: travel },
  ].filter((line) => line.usd > 0);
}

/** A map of the whole trip: a pin per place, fitted to them (Mapbox Static Images). */
function routeMapUrl(days: PlanDay[]): string | null {
  if (!MAPBOX_TOKEN) return null;
  const points = sights(days)
    .map((a) => a.location)
    .filter((l): l is { lat: number; lng: number } => Boolean(l && Number.isFinite(l.lat) && Number.isFinite(l.lng)));
  if (points.length === 0) return null;
  const step = Math.max(1, Math.ceil(points.length / MAX_MAP_PINS));
  const pins = points
    .filter((_, i) => i % step === 0)
    .map((p) => `pin-s+c6923b(${p.lng.toFixed(4)},${p.lat.toFixed(4)})`)
    .join(",");
  const view = points.length === 1 ? `${points[0].lng.toFixed(4)},${points[0].lat.toFixed(4)},12,0` : "auto";
  return (
    `https://api.mapbox.com/styles/v1/mapbox/outdoors-v12/static/${pins}/${view}/640x420@2x` +
    `?padding=48&access_token=${encodeURIComponent(MAPBOX_TOKEN)}&attribution=false&logo=false`
  );
}

/** A closed day in a line: how many places, the first few by name, and what the day's visits and meals cost. */
function daySummary(day: PlanDay): string {
  const places = day.activities.filter((a) => !a.isMeal && a.placeId);
  const names = places.slice(0, 3).map((a) => a.name);
  const more = places.length - names.length;
  const cost = day.activities.reduce((sum, a) => sum + (a.estimatedCostUsd ?? 0), 0);
  const parts = [
    `${places.length} ${places.length === 1 ? "place" : "places"}`,
    names.join(", ") + (more > 0 ? ` and ${more} more` : ""),
    cost > 0 ? `about ${formatUsd(cost)}` : "",
  ];
  return parts.filter(Boolean).join(" · ");
}

const CAR = "M5 17h14M6 17v2M18 17v2M4 13l2-6h12l2 6v4H4v-4Zm3 1h.01M17 14h.01";
const PLANE = "M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5Z";
const PIN = "M12 21s-7-6.2-7-11a7 7 0 1 1 14 0c0 4.8-7 11-7 11Zm0-8.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z";

/**
 * A day's picture: its main place's photo (the best scored with one); else, on a day on the road a car and on the
 * day flying home a plane; else a picture of its best place (a photo found for it, or a map of the spot); else a pin.
 */
function DayPicture({ day }: { day: PlanDay }) {
  const places = day.activities.filter((a) => !a.isMeal && a.placeId);
  const best = [...places].sort((a, b) => (b.score ?? 0) - (a.score ?? 0));
  const main = best.find((a) => a.imageUrl);
  const icon = (path: string, label: string, filled = false) => (
    <span className="tp-day-thumb tp-day-thumb--icon" role="img" aria-label={label}>
      <svg className="tp-day-icon" viewBox="0 0 24 24" fill={filled ? "currentColor" : "none"} stroke={filled ? "none" : "currentColor"}
        strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d={path} />
      </svg>
    </span>
  );
  if (main) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src={main.imageUrl as string} alt="" className="tp-day-thumb" loading="lazy" />
    );
  }
  if (day.kind === "transit") return icon(CAR, "A day on the road");
  if (day.kind === "departure") return icon(PLANE, "A day flying", true);
  if (best[0]) {
    return (
      <PlaceImage
        name={best[0].name}
        lat={best[0].location?.lat}
        lng={best[0].location?.lng}
        stored={best[0]}
        showCredit={false}
        className="tp-day-thumb"
      />
    );
  }
  return icon(PIN, "A free day");
}

function dayHeading(day: PlanDay): string {
  if (day.kind === "departure") return "Heading home";
  if (day.kind === "transit") return day.overnight ? `On the road to ${day.overnight}` : "On the road";
  return day.stopName || "Exploring";
}

function ownerName(trip: TripResponse): string | null {
  const owner = Object.values(trip.tripMembers ?? {}).find((m) => m.role === "owner");
  return owner?.username ?? null;
}

function Stars({ value }: { value: number }) {
  return (
    <span aria-hidden="true" className="tracking-tight">
      {"★".repeat(Math.round(value))}
      <span className="opacity-40">{"★".repeat(5 - Math.round(value))}</span>
    </span>
  );
}

function PreviewSkeleton() {
  return (
    <main aria-busy="true" aria-label="Loading the trip">
      <div className="wp-container pt-6 pb-10 grid gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="wp-skeleton h-[48vh] min-h-[20rem] w-full lg:col-span-2" style={{ borderRadius: "var(--radius-md)" }} />
        <div className="space-y-4">
          <div className="wp-skeleton h-6 w-1/2" />
          <div className="wp-skeleton h-4 w-3/4" />
          <div className="wp-skeleton h-40 w-full" />
        </div>
        <div className="wp-skeleton h-72 w-full" />
      </div>
    </main>
  );
}

function StopRow({ activity, index }: { activity: PlanActivity; index: number }) {
  if (activity.isMeal) {
    return (
      <li className="tp-stop tp-stop--meal">
        <span className="tp-stop-time">{clock(activity.startTime)}</span>
        <p className="wp-body-sm">
          <Icon name="utensils" size={14} className="mr-1" />
          {activity.name}
          {activity.estimatedCostUsd ? <span className="tp-muted"> · about {formatUsd(activity.estimatedCostUsd)}</span> : null}
        </p>
      </li>
    );
  }
  return (
    <li className="tp-stop">
      <span className="tp-stop-time">{clock(activity.startTime)}</span>
      <article className="tp-stop-card">
        <PlaceImage
          name={activity.name}
          lat={activity.location?.lat}
          lng={activity.location?.lng}
          imageUrl={activity.imageUrl}
          stored={activity}
          priority={index < 4}
          showCredit={false}
          className="tp-stop-photo"
        />
        <div className="min-w-0 flex-1">
          <h4 className="tp-stop-name">{activity.name}</h4>
          <p className="tp-muted text-xs capitalize">
            {activity.category.replace(/_/g, " ")}
            {activity.estimatedCostUsd != null &&
              ` · ${activity.estimatedCostUsd > 0 ? formatUsd(activity.estimatedCostUsd) : "Free"}`}
          </p>
          {(activity.summary || activity.about) && (
            <p className="wp-body-sm tp-muted tp-clamp mt-1">{activity.summary || activity.about}</p>
          )}
        </div>
      </article>
    </li>
  );
}

function TripPreviewContent() {
  const params = useSearchParams();
  const router = useRouter();
  const tripId = params.get("id");
  const copyAfterSignIn = params.get("copy") === "1";
  const { firebaseUser, loading: authLoading } = useAuth();

  const [workspace, setWorkspace] = useState<TripPreview | null>(null);
  const [failure, setFailure] = useState<TripUnavailableReason | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [rating, setRating] = useState<{ average: number | null; count: number } | null>(null);
  const [copyOpen, setCopyOpen] = useState(false);
  const [linkCopied, setLinkCopied] = useState(false);
  const [mapOpen, setMapOpen] = useState(false);
  // Days open to their full list of places, by index: all closed at first, so the whole trip reads at a glance.
  const [openDays, setOpenDays] = useState<Set<number>>(() => new Set());

  useEffect(() => {
    if (authLoading || !tripId) return;
    let cancelled = false;
    // One request, one read on the server: the trip's stored preview, its ratings and whether it's ours included.
    // The first try takes what Browse Trips or the homepage started on hover, if anything; a retry always asks anew.
    const signedIn = Boolean(firebaseUser);
    (attempt === 0 ? takeTripPreview(tripId, signedIn) : getTripPreview(tripId, signedIn))
      .then((w) => {
        if (cancelled) return;
        setWorkspace(w);
        setRating(w.rating);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setFailure(err instanceof ApiError && err.status === 404 ? "missing"
          : err instanceof ApiError && err.status === 403 ? "private" : "load-failed");
      });
    return () => {
      cancelled = true;
    };
  }, [tripId, authLoading, attempt, firebaseUser?.uid]);

  const trip = workspace?.trip ?? null;
  const days = useMemo(() => workspace?.plan.days ?? [], [workspace]);
  const mine = Boolean(workspace?.mine);
  const mapUrl = useMemo(() => routeMapUrl(days), [days]);
  const featured = useMemo(() => highlights(days), [days]);

  if (!tripId) {
    return (
      <main className="wp-container wp-section">
        <p className="wp-body">No trip to show.</p>
      </main>
    );
  }
  if (failure) {
    return (
      <TripUnavailable
        reason={failure}
        signedIn={Boolean(firebaseUser)}
        loginHref={`${routes.login}?next=${encodeURIComponent(`/trip-preview?id=${tripId}`)}`}
        onRetry={() => {
          setFailure(null);
          setAttempt((n) => n + 1);
        }}
        onBack={() => router.push(routes.browseTrips)}
      />
    );
  }
  if (!trip) return <PreviewSkeleton />;

  const length = tripDays(trip);
  const owner = ownerName(trip);
  const curated = isCurated({ ownerUsername: owner });
  const styles = (trip.preferences.styles ?? trip.preferences.tripStyles ?? []).slice(0, 4);
  const stopCount = sights(days).length;
  const budget = workspace?.plan.budget ?? null;
  const lines = budget ? costLines(budget) : [];
  const total = lines.reduce((sum, l) => sum + l.usd, 0);
  const cover = trip.imageUrl || getDefaultTripPhoto(trip.destinationSummary).url;
  const kind = trip.tripType === "road_trip" ? "Road trip" : "Destination trip";

  const copy = () => {
    if (!firebaseUser) {
      const back = `/trip-preview?id=${encodeURIComponent(tripId)}&copy=1`;
      router.push(`${routes.login}?next=${encodeURIComponent(back)}`);
      return;
    }
    setCopyOpen(true);
  };
  const share = async () => {
    try {
      await navigator.clipboard.writeText(window.location.origin + `/trip-preview?id=${encodeURIComponent(tripId)}`);
      setLinkCopied(true);
      window.setTimeout(() => setLinkCopied(false), 2000);
    } catch {
      // No clipboard (an insecure page, a denied permission): nothing to undo.
    }
  };
  const showCopy = !mine && (copyOpen || (copyAfterSignIn && Boolean(firebaseUser)));
  const primaryAction = mine ? (
    <Link className="wp-button wp-button--primary" href={`/trip-planning?id=${encodeURIComponent(trip.id)}`}>
      Open in the planner
    </Link>
  ) : (
    <button type="button" className="wp-button wp-button--primary" onClick={copy}>
      Copy to My Trips
    </button>
  );

  return (
    <main className="tp-page">
      <div className="wp-container tp-body">
        {/* The hero: the trip's photo, framed like the panels below, across the same width as both columns (a row of
            this grid), with what it is over it */}
      <section className="tp-hero tp-hero--row" aria-labelledby="tp-title">
        {/* A trip's own photo can come from any host, so a plain img rather than next/image. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={cover} alt="" className="tp-hero-img" />
        <span className="tp-hero-shade" aria-hidden="true" />
        <div className="tp-hero-inner">
          <Link href={routes.browseTrips} className="tp-back">← Browse trips</Link>
          <div className="tp-hero-text">
            <div className="flex flex-wrap gap-2">
              <span className="tp-pill">{kind}</span>
              <span className="tp-pill">{curated ? "Curated by Waypoint" : owner ? `Shared by @${owner}` : "Shared by a traveler"}</span>
            </div>
            <h1 id="tp-title" className="tp-title">{trip.name}</h1>
            <p className="tp-where" title={trip.destinationSummary}>{shortPlaces(trip.destinationSummary)}</p>
            <p className="tp-facts">
              <span>{length} {length === 1 ? "day" : "days"}</span>
              <span aria-hidden="true">·</span>
              <span>{stopCount} {stopCount === 1 ? "place" : "places"}</span>
              <span aria-hidden="true">·</span>
              <span className="capitalize">{trip.preferences.pace ?? "moderate"} pace</span>
              {rating?.average != null && (
                <>
                  <span aria-hidden="true">·</span>
                  <span aria-label={`Rated ${rating.average.toFixed(1)} out of 5 by ${rating.count} travelers`}>
                    <Stars value={rating.average} /> {rating.average.toFixed(1)} ({rating.count})
                  </span>
                </>
              )}
            </p>
            <div className="tp-actions">
              {primaryAction}
              <button type="button" className="wp-button wp-button--secondary tp-share" onClick={() => void share()}>
                {linkCopied ? "Link copied" : "Share"}
              </button>
            </div>
          </div>
        </div>
        {trip.imageCredit && (
          <PhotoCredit credit={trip.imageCredit} url={trip.imageCreditUrl ?? undefined} />
        )}
      </section>
        <div className="tp-main">
          {(trip.description || styles.length > 0) && (
            <section className="tp-intro" aria-label="About this trip">
              {trip.description && <p className="tp-description">“{trip.description}”</p>}
              {styles.length > 0 && (
                <ul className="flex flex-wrap gap-2" aria-label="Trip styles">
                  {styles.map((s) => (
                    <li key={s} className="wp-chip tp-chip">{STYLE_LABEL.get(s) ?? s}</li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {featured.length > 0 && (
            <section aria-labelledby="tp-highlights">
              <h2 id="tp-highlights" className="tp-section-title">Highlights</h2>
              <ul className="tp-highlights">
                {featured.map((a, i) => (
                  <li key={`${a.placeId}-${i}`} className="tp-highlight">
                    <PlaceImage
                      name={a.name}
                      lat={a.location?.lat}
                      lng={a.location?.lng}
                      imageUrl={a.imageUrl}
                      stored={a}
                      priority
                      className="tp-highlight-photo"
                      creditPosition="top-left"
                    />
                    <span className="tp-highlight-name">{a.name}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section aria-labelledby="tp-days">
            <div className="tp-days-top">
              <h2 id="tp-days" className="tp-section-title">Day by day</h2>
              {days.some((d) => d.activities.length > 0) && (
                <button
                  type="button"
                  className="tp-days-toggle"
                  onClick={() =>
                    setOpenDays(openDays.size > 0 ? new Set() : new Set(days.map((_, i) => i)))
                  }
                >
                  {openDays.size > 0 ? "Collapse all" : "Expand all"}
                </button>
              )}
            </div>
            {days.length === 0 ? (
              <p className="wp-body-sm tp-muted">This trip&apos;s plan isn&apos;t ready yet.</p>
            ) : (
              <ol className="tp-days">
                {days.map((day, i) => {
                  const open = openDays.has(i);
                  const toggle = () =>
                    setOpenDays((prev) => {
                      const next = new Set(prev);
                      if (next.has(i)) next.delete(i);
                      else next.add(i);
                      return next;
                    });
                  const drive = day.kind === "transit" && day.driveMinutes
                    ? `About ${Math.round(day.driveMinutes / 60)} h of driving` : null;
                  if (day.activities.length === 0) {
                    // Nothing to open: the day says what it is.
                    return (
                      <li key={day.date} className="tp-day">
                        <div className="tp-day-head tp-day-head--static">
                          <DayPicture day={day} />
                          <span className="tp-day-text">
                            <span className="tp-day-number">Day {i + 1}</span>
                            <h3 className="tp-day-title">{dayHeading(day)}</h3>
                            <span className="tp-day-summary">
                              {day.kind === "departure" ? "The trip ends with the way home." : drive ?? "A day to take it easy."}
                            </span>
                          </span>
                        </div>
                      </li>
                    );
                  }
                  return (
                    <li key={day.date} className="tp-day" data-open={open || undefined}>
                      <h3 className="tp-day-heading">
                        <button
                          type="button"
                          className="tp-day-head"
                          aria-expanded={open}
                          aria-controls={`tp-day-${i}`}
                          onClick={toggle}
                        >
                          <DayPicture day={day} />
                          <span className="tp-day-text">
                            <span className="tp-day-number">Day {i + 1}</span>
                            <span className="tp-day-title">{dayHeading(day)}</span>
                            <span className="tp-day-summary">{[drive, daySummary(day)].filter(Boolean).join(" · ")}</span>
                          </span>
                          <svg className="tp-day-chevron" width="18" height="18" viewBox="0 0 24 24" fill="none"
                            stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <path d="M6 9l6 6 6-6" />
                          </svg>
                        </button>
                      </h3>
                      {open && (
                        <ol className="tp-stops" id={`tp-day-${i}`}>
                          {day.activities.map((a, j) => (
                            <StopRow key={`${a.placeId ?? a.name}-${j}`} activity={a} index={j} />
                          ))}
                        </ol>
                      )}
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
        </div>

        {/* At a glance: the route, what it costs, and making it yours */}
        <aside className="tp-side" aria-label="At a glance">
          <div className="tp-panel">
            {mapUrl && (
              // The still map opens the full one: every place, to pan and zoom, a day at a time.
              <button type="button" className="tp-map-open" onClick={() => setMapOpen(true)} aria-label="View the full map">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={mapUrl} alt={`Map of the places on ${trip.name}`} className="tp-map" loading="lazy" />
                <span className="tp-map-hint" aria-hidden="true">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
                  </svg>
                  View full map
                </span>
              </button>
            )}
            <div className="tp-panel-body">
              <h2 className="tp-panel-title">At a glance</h2>
              <dl className="tp-glance">
                <div><dt>Length</dt><dd>{length} {length === 1 ? "day" : "days"}</dd></div>
                <div><dt>Places</dt><dd>{stopCount}</dd></div>
                <div><dt>Pace</dt><dd className="capitalize">{trip.preferences.pace ?? "moderate"}</dd></div>
                <div><dt>Type</dt><dd>{kind}</dd></div>
              </dl>
              {total > 0 && (
                <div className="tp-cost">
                  <p className="tp-cost-total">
                    About <strong>{formatUsd(total)}</strong> per traveler
                  </p>
                  <ul className="tp-cost-lines">
                    {lines.map((l) => (
                      <li key={l.label}><span>{l.label}</span><span>{formatUsd(l.usd)}</span></li>
                    ))}
                  </ul>
                  <p className="tp-muted text-[11px]">Estimates from typical local prices.</p>
                </div>
              )}
              {primaryAction}
            </div>
          </div>
        </aside>
      </div>

      {mapOpen && workspace && (
        <FullTripMap trip={trip} plan={workspace.plan} route={workspace.route} onClose={() => setMapOpen(false)} />
      )}

      {showCopy && (
        <CopyTripDialog
          open
          trip={trip}
          onClose={() => {
            setCopyOpen(false);
            if (copyAfterSignIn) router.replace(`/trip-preview?id=${encodeURIComponent(tripId)}`);
          }}
        />
      )}
    </main>
  );
}

export default function TripPreviewPage() {
  return (
    <Suspense fallback={<PreviewSkeleton />}>
      <TripPreviewContent />
    </Suspense>
  );
}

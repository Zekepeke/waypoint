"use client";

import { useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";

import PhotoCredit from "@/components/PhotoCredit";
import RatingPopover from "@/components/browse/RatingPopover";
import PlaceAndPrice, { tripPriceLabel } from "@/components/browse/TripPrice";
import { Card } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { getTripRating, rateTrip, type BrowseTrip } from "@/lib/api";
import { BUDGET_BANDS, isCurated } from "@/lib/browseFilters";
import { getDefaultTripPhoto } from "@/lib/defaultTripPhotos";
import { shortPlaces } from "@/lib/placeNames";
import { routes } from "@/lib/routes";
import { useTripPreviewPrefetch } from "@/lib/tripPreviewPrefetch";

function tripDays(trip: BrowseTrip): number {
  const ms = Date.parse(trip.endDate) - Date.parse(trip.startDate);
  return Number.isFinite(ms) ? Math.max(1, Math.round(ms / 86_400_000) + 1) : 1;
}

const sparkle = (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" className="shrink-0">
    <path d="M12 2l1.9 5.6L19.5 9.5l-5.6 1.9L12 17l-1.9-5.6L4.5 9.5l5.6-1.9L12 2zm7 12l.9 2.6 2.6.9-2.6.9L19 21l-.9-2.6-2.6-.9 2.6-.9L19 14z" />
  </svg>
);

/** Text laid over the photo stays readable on any picture: it sits on a dark fade up from the bottom. */
const SHADE = {
  background: "linear-gradient(to top, rgba(12, 18, 24, 0.88) 0%, rgba(12, 18, 24, 0.45) 45%, rgba(12, 18, 24, 0) 75%)",
};

/**
 * Why the trip is suggested: a pill on the banner; on the smaller cards a tinted callout just above View itinerary,
 * set apart from the trip's own details by its tint and sparkle. Always two lines' room, so it never moves the button.
 */
function Reason({ children, inline = false }: { children: ReactNode; inline?: boolean }) {
  if (inline) {
    return (
      <p
        className="flex items-start gap-2 rounded-md px-3 py-2 text-sm font-medium"
        style={{
          background: "color-mix(in srgb, var(--color-accent) 10%, var(--color-surface))",
          color: "var(--color-accent)",
        }}
      >
        <span className="mt-0.5">{sparkle}</span>
        <span className="line-clamp-2 min-h-[2lh]">{children}</span>
      </p>
    );
  }
  return (
    <span
      className="inline-flex max-w-full items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold shadow-sm"
      style={{ background: "var(--color-surface)", color: "var(--color-accent)" }}
    >
      {sparkle}
      <span className="truncate">{children}</span>
    </span>
  );
}

/**
 * The trip's rating on its photo's top-right corner: the average and how many ("★ 4.5 (12)"), or "Rate" with none
 * yet. The card is a link, and a button can't sit inside one, so this is a role="button" that opens the rating
 * pop-up without following the link. `failed`: the traveler's last rating didn't save (shown on the tag).
 */
function RatingTag({ average, count, failed, onOpen }: {
  average: number | null;
  count: number;
  failed: boolean;
  onOpen: () => void;
}) {
  const open = (e: MouseEvent | KeyboardEvent) => {
    e.preventDefault(); // not the card's link
    e.stopPropagation();
    onOpen();
  };
  const label = failed
    ? "Your rating couldn't be saved. Rate this trip"
    : average != null
      ? `Rated ${average.toFixed(1)} out of 5 by ${count} ${count === 1 ? "traveler" : "travelers"}. Rate this trip`
      : "Rate this trip";
  return (
    <span
      role="button"
      tabIndex={0}
      aria-label={label}
      title={label}
      onClick={open}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && open(e)}
      className="absolute right-3 top-3 z-[1] inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold shadow-sm hover:brightness-95"
      style={{
        background: "var(--color-surface)",
        color: "var(--color-text-primary)",
        boxShadow: failed ? "0 0 0 2px var(--color-error, #dc2626)" : undefined,
      }}
    >
      <span aria-hidden="true" style={{ color: "var(--color-sun, #f5b301)" }}>★</span>
      {average != null ? (
        <>
          <span className="tabular-nums">{average.toFixed(1)}</span>
          <span className="font-normal" style={{ color: "var(--color-text-secondary)" }}>({count})</span>
        </>
      ) : (
        <span>Rate</span>
      )}
    </span>
  );
}

/**
 * A trip suggested for the traveler, as a recommendation rather than a listing: a big photo carrying the trip's name
 * and why it's suggested. The first is the top pick, a wide banner; the rest are tall photo cards, two to a row, with
 * a few facts under the picture. Text takes the same room on every card, so View itinerary lines up across a row.
 */
export default function SuggestedTripCard({ trip, reason, top = false }: {
  trip: BrowseTrip;
  /** Why it's suggested ("Because you like food"). Left out on Browse Trips' Curated and Community tabs. */
  reason?: string;
  /** The first suggestion: a wide banner. */
  top?: boolean;
}) {
  const days = tripDays(trip);
  const budget = BUDGET_BANDS.find((b) => b.value === trip.budgetBand);
  const curated = isCurated(trip);
  const place = shortPlaces(trip.destinationSummary);
  // On the photo's corner (the facts line below no longer repeats it).
  const kind = trip.tripType === "road_trip" ? "ROAD TRIP" : "DESTINATION TRIP";
  // The top pick shows its price large in the photo's corner; the other cards at the end of the place's line.
  const topPrice = top ? tripPriceLabel(trip.costUsd) : null;
  const facts = [
    `${days} ${days === 1 ? "day" : "days"}`,
    ...(budget && budget.value !== "all" ? [budget.label] : []),
    ...(curated ? ["Waypoint team"] : trip.ownerUsername ? [`by @${trip.ownerUsername}`] : []),
  ];
  const photo = (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={trip.imageUrl || getDefaultTripPhoto(trip.destinationSummary).url}
      alt=""
      loading={top ? "eager" : "lazy"}
      className="absolute inset-0 h-full w-full object-cover transition-transform duration-500 group-hover:scale-[1.03]"
    />
  );
  // In the caption: above the name on the cards (a line kept for it either way, so the name sits at the same height
  // whether the photo has a credit or not), above the price on the top pick.
  const credit = trip.imageCredit && (
    <PhotoCredit credit={trip.imageCredit} url={trip.imageCreditUrl} insideLink inline />
  );
  const { firebaseUser } = useAuth();
  const prefetch = useTripPreviewPrefetch(trip.id, Boolean(firebaseUser));
  const [rating, setRating] = useState({ average: trip.ratingAverage ?? null, count: trip.ratingCount ?? 0 });
  const [mine, setMine] = useState<number | null>(null); // the traveler's own rating, once known
  const [ratingOpen, setRatingOpen] = useState(false);
  const [failed, setFailed] = useState(false);

  function openRating() {
    setRatingOpen(true);
    // Their rating so far, looked up alongside (the stars don't wait for it).
    if (firebaseUser && mine == null) {
      getTripRating(trip.id).then((r) => setMine((m) => m ?? r.myRating)).catch(() => {});
    }
  }

  // Picking is the decision: the pop-up closes and the card shows the new rating at once, saved in the background.
  // The server's answer settles the totals; if it fails, the card goes back to what it showed and its tag says so.
  function pick(stars: number) {
    setRatingOpen(false);
    setFailed(false);
    const before = rating;
    const previous = mine;
    const sum = (before.average ?? 0) * before.count;
    const count = previous == null ? before.count + 1 : before.count;
    const average = count ? Math.round(((sum - (previous ?? 0) + stars) / count) * 10) / 10 : null;
    setRating({ average, count });
    setMine(stars);
    rateTrip(trip.id, stars)
      .then((saved) => setRating({ average: saved.average, count: saved.count }))
      .catch((err: unknown) => {
        console.warn("Couldn't save the rating:", err);
        setRating(before);
        setMine(previous);
        setFailed(true);
      });
  }

  const ratingTag = (
    <RatingTag average={rating.average} count={rating.count} failed={failed} onOpen={openRating} />
  );
  // Beside the card's link, not in it (a click in the pop-up must not open the trip), over its photo's top right.
  const ratingPopover = ratingOpen && (
    <RatingPopover current={mine} onPick={pick} onClose={() => setRatingOpen(false)} />
  );

  if (top) {
    return (
      <div className="relative">
      <Card
        href={routes.tripPreview(trip.id)}
        {...prefetch}
        aria-label={`Open ${trip.name}`}
        className="group relative block overflow-hidden"
      >
        <div className="relative aspect-[4/5] overflow-hidden sm:aspect-[16/9] lg:aspect-[21/9]">
          {photo}
          <div className="absolute inset-0" style={SHADE} />
          {/* In the card's badge row: a .wp-badge alone in a card is pinned to its corner, so two would overlap. */}
          <div className="wp-card-badges">
            <span className="wp-badge">TOP PICK FOR YOU</span>
            <span className="wp-badge">{kind}</span>
          </div>
          {ratingTag}
          {/* The photo's bottom right corner: its credit, right above the price, large and bold. */}
          {(topPrice || credit) && (
            <div className="absolute bottom-5 right-5 z-[1] flex max-w-[45%] flex-col items-end gap-2 sm:bottom-8 sm:right-8"
              style={{ color: "#fff" }}>
              {credit}
              {topPrice && (
                <p className="text-right leading-none" aria-label={`About ${topPrice} per traveler`}>
                  <span className="block font-display text-4xl font-bold sm:text-5xl">{topPrice}</span>
                  <span className="mt-1 block text-xs font-semibold opacity-90">per traveler</span>
                </p>
              )}
            </div>
          )}
          <div className={`absolute inset-x-0 bottom-0 space-y-3 p-5 sm:p-8 ${topPrice || credit ? "pr-36 sm:pr-56" : ""}`} style={{ color: "#fff" }}>
            {reason && <Reason>{reason}</Reason>}
            <h3 className="font-display text-3xl font-semibold leading-tight line-clamp-2 sm:text-4xl" title={trip.name}>
              {trip.name}
            </h3>
            <p className="truncate text-sm opacity-90" title={trip.destinationSummary}>{[place, ...facts].join(" · ")}</p>
            {trip.description && (
              <p className="hidden max-w-2xl text-sm opacity-90 line-clamp-2 sm:block">{trip.description}</p>
            )}
            <span className="wp-button wp-button--primary wp-button--sm">View itinerary →</span>
          </div>
        </div>
      </Card>
      {ratingPopover}
      </div>
    );
  }

  return (
    <div className="relative h-full">
    <Card
      href={routes.tripPreview(trip.id)}
      {...prefetch}
      aria-label={`Open ${trip.name}`}
      className="group flex h-full flex-col overflow-hidden"
    >
      {/* overflow-hidden: the photo zooms a little on hover, inside its own frame (not spilling over the text). */}
      <div className="relative aspect-[4/3] overflow-hidden">
        {photo}
        <div className="absolute inset-0" style={SHADE} />
        <div className="wp-card-badges">
          <span className="wp-badge">{kind}</span>
        </div>
        {ratingTag}
        <div className="absolute inset-x-0 bottom-0 p-4" style={{ color: "#fff" }}>
          {/* The photo's credit's line, kept whether there's a credit or not: the name never moves. */}
          <div className="wp-card-credit-line mb-1">{credit}</div>
          {/* The name sits right on top of the place: both read as one caption on the photo. */}
          <h3 className="font-display text-2xl font-semibold leading-tight line-clamp-2" title={trip.name}>
            {trip.name}
          </h3>
          <PlaceAndPrice className="mt-0.5 text-sm opacity-90" place={place} title={trip.destinationSummary}
            costUsd={trip.costUsd} />
        </div>
      </div>
      {/* The trip's details right under its name, then its description; why it's suggested (when it is) sits at the
          bottom, set apart, just above View itinerary. */}
      <div className="flex flex-1 flex-col gap-3 p-4">
        <p className="wp-meta truncate">{facts.join(" · ")}</p>
        <p className="wp-body-sm line-clamp-2 min-h-[2lh]" style={{ color: "var(--color-text-secondary)" }}>
          {trip.description ?? ""}
        </p>
        {reason && <Reason inline>{reason}</Reason>}
        {/* Always the card's last thing, pinned to its bottom: the same place on every card, whatever's above. */}
        <span className="wp-button wp-button--secondary wp-button--sm mt-auto w-full">View itinerary</span>
      </div>
    </Card>
    {ratingPopover}
    </div>
  );
}

/**
 * What a card looks like while its trip loads, shaped like the real one (a 4:3 photo with the name's place at its
 * foot, the details line, two lines of description, the button), so nothing jumps when trips arrive. `top`: the
 * banner's shape; `reason`: room for why it's suggested.
 */
export function SuggestedTripCardSkeleton({ top = false, reason = false }: { top?: boolean; reason?: boolean }) {
  if (top) {
    return (
      <div className="wp-card relative overflow-hidden" aria-hidden="true">
        <div className="wp-skeleton relative aspect-[4/5] sm:aspect-[16/9] lg:aspect-[21/9]" style={{ borderRadius: 0 }}>
          <div className="absolute inset-x-0 bottom-0 space-y-3 p-5 sm:p-8">
            <div className="h-6 w-56 rounded-full" style={{ background: "var(--color-surface)", opacity: 0.6 }} />
            <div className="h-9 w-2/3 rounded" style={{ background: "var(--color-surface)", opacity: 0.6 }} />
            <div className="h-4 w-1/2 rounded" style={{ background: "var(--color-surface)", opacity: 0.5 }} />
            <div className="h-8 w-36 rounded-full" style={{ background: "var(--color-surface)", opacity: 0.6 }} />
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className="wp-card flex h-full flex-col overflow-hidden" aria-hidden="true">
      <div className="wp-skeleton relative aspect-[4/3]" style={{ borderRadius: 0 }}>
        <div className="absolute inset-x-0 bottom-0 space-y-2 p-4">
          <div className="h-6 w-3/4 rounded" style={{ background: "var(--color-surface)", opacity: 0.6 }} />
          <div className="h-3.5 w-1/3 rounded" style={{ background: "var(--color-surface)", opacity: 0.5 }} />
        </div>
      </div>
      <div className="flex flex-1 flex-col gap-3 p-4">
        <div className="wp-skeleton h-3.5 w-2/3" />
        <div className="space-y-1.5">
          <div className="wp-skeleton h-3.5 w-full" />
          <div className="wp-skeleton h-3.5 w-4/5" />
        </div>
        {reason && <div className="wp-skeleton h-14 w-full" />}
        <div className="wp-skeleton mt-auto h-8 w-full rounded-full" />
      </div>
    </div>
  );
}

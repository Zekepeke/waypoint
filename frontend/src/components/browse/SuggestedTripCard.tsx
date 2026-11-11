"use client";

import type { ReactNode } from "react";

import PhotoCredit from "@/components/PhotoCredit";
import { Card } from "@/components/ui";
import type { BrowseTrip } from "@/lib/api";
import { BUDGET_BANDS, isCurated } from "@/lib/browseFilters";
import { getDefaultTripPhoto } from "@/lib/defaultTripPhotos";
import { shortPlaces } from "@/lib/placeNames";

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
  const facts = [
    `${days} ${days === 1 ? "day" : "days"}`,
    trip.tripType === "road_trip" ? "Road trip" : "Destination",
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
  // At the top of the photo: the bottom carries the trip's name. Across from the badges.
  const credit = (side: "start" | "end") => trip.imageCredit && (
    <PhotoCredit credit={trip.imageCredit} url={trip.imageCreditUrl} insideLink side={side} top />
  );

  if (top) {
    return (
      <Card
        href={`/trip-planning?id=${encodeURIComponent(trip.id)}`}
        aria-label={`Open ${trip.name}`}
        className="group relative block overflow-hidden"
      >
        <div className="relative aspect-[4/5] overflow-hidden sm:aspect-[16/9] lg:aspect-[21/9]">
          {photo}
          <div className="absolute inset-0" style={SHADE} />
          {/* In the card's badge row: a .wp-badge alone in a card is pinned to its corner, so two would overlap. */}
          <div className="wp-card-badges">
            <span className="wp-badge">TOP PICK FOR YOU</span>
            {curated && <span className="wp-badge">CURATED</span>}
          </div>
          <div className="absolute inset-x-0 bottom-0 space-y-3 p-5 sm:p-8" style={{ color: "#fff" }}>
            {reason && <Reason>{reason}</Reason>}
            <h3 className="font-display text-3xl font-semibold leading-tight line-clamp-2 sm:text-4xl" title={trip.name}>
              {trip.name}
            </h3>
            <p className="text-sm opacity-90" title={trip.destinationSummary}>{[place, ...facts].join(" · ")}</p>
            {trip.description && (
              <p className="hidden max-w-2xl text-sm opacity-90 line-clamp-2 sm:block">{trip.description}</p>
            )}
            <span className="wp-button wp-button--primary wp-button--sm">View itinerary →</span>
          </div>
          {credit("end")}
        </div>
      </Card>
    );
  }

  return (
    <Card
      href={`/trip-planning?id=${encodeURIComponent(trip.id)}`}
      aria-label={`Open ${trip.name}`}
      className="group flex h-full flex-col overflow-hidden"
    >
      {/* overflow-hidden: the photo zooms a little on hover, inside its own frame (not spilling over the text). */}
      <div className="relative aspect-[4/3] overflow-hidden">
        {photo}
        <div className="absolute inset-0" style={SHADE} />
        {curated && (
          <div className="wp-card-badges">
            <span className="wp-badge">CURATED</span>
          </div>
        )}
        <div className="absolute inset-x-0 bottom-0 p-4" style={{ color: "#fff" }}>
          {/* The name sits right on top of the place: both read as one caption on the photo. */}
          <h3 className="font-display text-2xl font-semibold leading-tight line-clamp-2" title={trip.name}>
            {trip.name}
          </h3>
          <p className="mt-0.5 truncate text-sm opacity-90" title={trip.destinationSummary}>{place}</p>
        </div>
        {credit("end")}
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

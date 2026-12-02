"use client";

import { useMemo } from "react";

import { Button } from "@/components/ui";
import { Stars } from "@/components/trip/PlaceReview";
import { groupReviewExtremes, reviewedPlaces } from "@/components/wrapped/wrappedStats";
import { mostFavorited, type PlaceReviews, type TripReviews } from "@/lib/travel";

/**
 * A trip's Reviews tab (Story 5): how the group rated the trip, the group's favorite place (the one at least two of
 * them rated highest, as Trip Wrapped picks it), each member's favorite activity, every place's group score, and the
 * reviews written about them.
 */
export default function TripReviewsPanel({ reviews, tripReviews, myUid, onRate }: {
  reviews: PlaceReviews | null;
  tripReviews: TripReviews | null;
  myUid: string | null;
  /** Opens the wrap-up: rating the trip and its places (absent when the member can't rate). */
  onRate?: () => void;
}) {
  const list = useMemo(() => reviews?.reviews ?? [], [reviews]);
  const scored = useMemo(
    () => reviewedPlaces(list).sort((a, b) => b.average - a.average || b.count - a.count || a.name.localeCompare(b.name)),
    [list],
  );
  const favorite = useMemo(() => groupReviewExtremes(list).best, [list]);
  const written = list.filter((r) => r.text.trim());
  const mine = tripReviews?.mine ?? null;
  const topPick = mostFavorited(tripReviews);
  const who = (uid: string) => (uid === myUid ? "You" : `@${tripReviews?.reviews.find((r) => r.uid === uid)?.username || "traveler"}`);

  return (
    <section aria-label="Reviews" className="mb-10">
      <div className="wp-review-summary">
        <div className="wp-trip-card">
          <p className="wp-label">The trip</p>
          {tripReviews && tripReviews.count > 0 && tripReviews.average != null ? (
            <>
              <p className="mt-1 flex items-center gap-2">
                <span className="wp-stat-value">{tripReviews.average.toFixed(1)}</span>
                <Stars value={tripReviews.average} />
                <span className="wp-caption text-muted">from {tripReviews.count} {tripReviews.count === 1 ? "member" : "members"}</span>
              </p>
              <ul className="mt-3 grid gap-2">
                {tripReviews.reviews.map((r) => (
                  <li key={r.uid} className="wp-place-review">
                    <p className="wp-place-review-head">
                      <Stars value={r.stars} label={`${r.stars} out of 5 stars`} />
                      <span className="wp-place-review-who">{r.uid === myUid ? "You" : `@${r.username || "traveler"}`}</span>
                      {r.favoriteName && <span className="wp-companion-muted">♥ {r.favoriteName}</span>}
                    </p>
                    {r.text.trim() && <p className="wp-place-review-text">{r.text}</p>}
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="wp-body-sm mt-1 text-muted">No one has rated the trip yet.</p>
          )}
          {onRate && (
            <div className="mt-4">
              <Button size="sm" variant={mine ? "secondary" : "primary"} onClick={onRate}>
                {mine ? "Change your ratings" : "Rate the trip and its places"}
              </Button>
            </div>
          )}
        </div>

        <div className="wp-trip-card">
          <p className="wp-label">The group&apos;s favorite</p>
          {favorite ? (
            <>
              <h3 className="mt-1 font-display text-lg font-semibold text-ink">🏆 {favorite.name}</h3>
              <p className="mt-1 flex items-center gap-2 wp-caption">
                <Stars value={favorite.average} /> {favorite.average.toFixed(1)} from {favorite.reviewers} of you
              </p>
            </>
          ) : (
            <p className="wp-body-sm mt-1 text-muted">
              Picked once at least two of you give a place 4 stars or more on average.
            </p>
          )}
          {topPick && (
            <p className="wp-caption mt-3">
              <span style={{ color: "var(--color-error, #e0245e)" }}>♥</span> Most favorited: <strong>{topPick.name}</strong>
              {" "}({topPick.uids.map(who).join(", ")})
            </p>
          )}
          {scored.length > 0 && (
            <>
              <p className="wp-label mt-4">Group scores</p>
              <ul className="wp-review-scoreboard mt-1" aria-label="Each place's group score">
                {scored.map((p) => (
                  <li key={p.key}>
                    <span>{p.name}</span>
                    <span className="whitespace-nowrap">
                      {p.average.toFixed(1)}<span className="wp-stars"> ★</span>
                      <span className="wp-caption text-muted"> · {p.count}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </div>

      {written.length === 0 ? (
        <div className="wp-state">
          <p className="wp-body">{list.length === 0 ? "No places have been rated yet." : "No written reviews yet, only stars."}</p>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {written.map((rev) => (
            <div key={`${rev.activityKey}-${rev.uid}`} className="wp-trip-card flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <Stars value={rev.stars} label={`${rev.stars} out of 5 stars`} />
                  {rev.day && <span className="text-xs text-[var(--color-text-secondary)]">Day {rev.day}</span>}
                </div>
                <h3 className="mt-2 font-display text-base font-semibold text-ink">{rev.placeName}</h3>
                <blockquote className="mt-2 text-sm text-[var(--color-text)] italic leading-relaxed">
                  &ldquo;{rev.text}&rdquo;
                </blockquote>
              </div>
              <div className="mt-4 pt-3 border-t border-[var(--color-border)] text-xs text-[var(--color-text-secondary)] flex items-center justify-between">
                <span>{rev.uid === myUid ? "You" : rev.username ? `@${rev.username}` : "Explorer"}</span>
                <span>{rev.createdAt ? new Date(rev.createdAt).toLocaleDateString() : ""}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

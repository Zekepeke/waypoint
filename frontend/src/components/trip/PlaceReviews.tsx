"use client";

import { useState } from "react";

import PlaceReview, { Stars } from "@/components/trip/PlaceReview";
import type { PlaceReview as Review, PlaceReviews as Reviews } from "@/lib/travel";

/**
 * A place's reviews on this trip: its average and how many ("★ 4.5 · 3 reviews"), opening to each member's stars and
 * words with their username. The member's own can be edited or deleted; nobody else's can.
 */
export default function PlaceReviews({ placeKey, placeName, reviews, myUid, onSave, onDelete, canReview = false }: {
  placeKey: string;
  placeName: string;
  reviews: Reviews | null;
  myUid: string | null;
  onSave?: (key: string, stars: number, text: string) => Promise<void>;
  onDelete?: (key: string) => Promise<void>;
  /** The member may write one (the place is checked off) and hasn't yet: a "Review it" button. */
  canReview?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<"new" | "mine" | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const summary = reviews?.places[placeKey];
  const list = (reviews?.reviews ?? []).filter((r) => r.activityKey === placeKey);
  const mine = list.find((r) => r.uid === myUid) ?? null;

  if (editing && onSave) {
    return (
      <PlaceReview placeName={placeName} prompt={editing === "new"}
        initialStars={editing === "mine" ? mine?.stars : 0} initialText={editing === "mine" ? mine?.text : ""}
        onSave={async (stars, text) => { await onSave(placeKey, stars, text); setEditing(null); setOpen(true); }}
        onCancel={() => setEditing(null)} />
    );
  }
  if (!summary && !(canReview && !mine && onSave)) return null;

  async function remove() {
    if (!onDelete) return;
    setDeleting(true);
    setError(null);
    try {
      await onDelete(placeKey);
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Your review wasn't deleted. Try again.");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="wp-place-reviews">
      <div className="wp-place-reviews-bar">
        {summary && (
          <button type="button" className="wp-place-reviews-summary" aria-expanded={open}
            onClick={() => setOpen((o) => !o)}>
            <span aria-hidden="true" className="wp-place-reviews-star">★</span>
            <span>{summary.average.toFixed(1)}</span>
            <span className="wp-companion-muted">· {summary.count} {summary.count === 1 ? "review" : "reviews"}</span>
            <span className="sr-only">{open ? ", hide them" : ", show them"}</span>
          </button>
        )}
        {canReview && !mine && onSave && (
          <button type="button" className="wp-place-reviews-write" onClick={() => setEditing("new")}>Review it</button>
        )}
      </div>
      {open && list.length > 0 && (
        <ul className="wp-place-reviews-list" aria-label={`Reviews of ${placeName}`}>
          {list.map((r: Review) => (
            <li key={r.uid} className="wp-place-review">
              <p className="wp-place-review-head">
                <Stars value={r.stars} label={`${r.stars} out of 5 stars`} />
                <span className="wp-place-review-who">@{r.username || "traveler"}</span>
                {r.updatedAt !== r.createdAt && <span className="wp-companion-muted">(edited)</span>}
              </p>
              <p className="wp-place-review-text">{r.text}</p>
              {r.uid === myUid && (onSave || onDelete) && (
                <p className="wp-place-review-actions">
                  {onSave && <button type="button" onClick={() => setEditing("mine")}>Edit</button>}
                  {onDelete && (
                    <button type="button" onClick={() => void remove()} disabled={deleting}>
                      {deleting ? "Deleting…" : "Delete"}
                    </button>
                  )}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <p className="wp-caption" role="alert" style={{ color: "var(--color-error)" }}>{error}</p>}
    </div>
  );
}

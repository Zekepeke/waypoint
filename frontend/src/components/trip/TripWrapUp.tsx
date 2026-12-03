"use client";

import { useId, useMemo, useState, type ReactNode } from "react";

import { Button } from "@/components/ui";
import { StarPicker, Stars } from "@/components/trip/PlaceReview";
import type { JournalEntry } from "@/lib/api";
import { type PlaceReviews, type RatablePlace, type TripReviews } from "@/lib/travel";

const MAX_ENTRY_CHARS = 2000; // as the journal's (backend services/trip_journal.py)

export interface WrapUpRatings {
  /** The trip's stars, and the member's one favorite activity (its key; null for none). */
  trip: { stars: number; text: string; favoriteKey: string | null };
  /** The member's final journal entry about the trip ("" for none), and whether the group sees it. */
  finalEntry: { text: string; isShared: boolean };
  /** Only the places whose stars the member set or changed here. */
  places: { key: string; stars: number }[];
}

/**
 * Wrapping up a trip (Story 5): the member rates the whole trip (needed before they end it), writes their final
 * journal entry about it if they like (it goes in the trip's journal, after every day's), gives each of its places 1-5 stars (optional, any they like), and picks their one favorite activity.
 * Each place shows the group's average so far (which picks the group's favorite in Trip Wrapped) and how many picked
 * it as their favorite. Starts from what the member already rated.
 */
export default function TripWrapUp({
  places, placeReviews, tripReviews, myUid, finalEntry = null, onSave, onCancel, submitLabel, intro,
}: {
  places: RatablePlace[];
  placeReviews: PlaceReviews | null;
  tripReviews: TripReviews | null;
  myUid: string | null;
  /** The member's final journal entry, when they've written one: the wrap-up starts from it. */
  finalEntry?: JournalEntry | null;
  /** Saves the ratings (and, ending the trip, ends it); throws with a message to show when it can't. */
  onSave: (ratings: WrapUpRatings) => Promise<void>;
  onCancel?: () => void;
  submitLabel: string;
  intro?: ReactNode;
}) {
  const mine = tripReviews?.mine ?? null;
  const myPlaceStars = useMemo(() => {
    const out = new Map<string, number>();
    for (const r of placeReviews?.reviews ?? []) if (r.uid === myUid) out.set(r.activityKey, r.stars);
    return out;
  }, [placeReviews, myUid]);

  const [tripStars, setTripStars] = useState(mine?.stars ?? 0);
  const [entryText, setEntryText] = useState(finalEntry?.text ?? "");
  const [entryShared, setEntryShared] = useState(finalEntry?.isShared !== false);
  const [favorite, setFavorite] = useState<string | null>(mine?.favoriteKey ?? null);
  const [placeStars, setPlaceStars] = useState<Map<string, number>>(() => new Map(myPlaceStars));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const textId = useId();

  const byDay = useMemo(() => {
    const groups = new Map<number, RatablePlace[]>();
    for (const p of places) groups.set(p.day, [...(groups.get(p.day) ?? []), p]);
    return [...groups.entries()].sort(([a], [b]) => a - b);
  }, [places]);
  const rated = places.filter((p) => placeStars.has(p.key)).length;

  async function save() {
    if (tripStars < 1) {
      setError("Give the trip 1 to 5 stars first.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const changed = [...placeStars.entries()]
        .filter(([key, stars]) => myPlaceStars.get(key) !== stars)
        .map(([key, stars]) => ({ key, stars }));
      await onSave({
        trip: { stars: tripStars, text: mine?.text ?? "", favoriteKey: favorite },
        finalEntry: { text: entryText.trim(), isShared: entryShared },
        places: changed,
      });
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Your ratings didn't save. Try again.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="wp-wrapup" aria-label="Rate the trip" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      {intro}
      <section className="wp-wrapup-section" aria-labelledby={`${textId}-trip`}>
        <h3 id={`${textId}-trip`} className="wp-wrapup-title">How was the trip?</h3>
        <StarPicker value={tripStars} onChange={(n) => { setTripStars(n); setError(null); }} label="Stars for the trip"
          showWord={false} />
        {tripReviews && tripReviews.count > 0 && tripReviews.average != null && (
          <p className="wp-caption wp-wrapup-group">
            The group so far: <Stars value={tripReviews.average} /> {tripReviews.average.toFixed(1)} from{" "}
            {tripReviews.count} {tripReviews.count === 1 ? "rating" : "ratings"}
          </p>
        )}
      </section>

      <section className="wp-wrapup-section" aria-labelledby={`${textId}-entry`}>
        <h3 id={`${textId}-entry`} className="wp-wrapup-title">
          Your final journal entry <span className="wp-wrapup-count">optional</span>
        </h3>
        <label htmlFor={textId} className="sr-only">Your final journal entry</label>
        <textarea id={textId} className="wp-control wp-review-text" rows={4} maxLength={MAX_ENTRY_CHARS}
          placeholder="Looking back on the whole trip: the best part, what surprised you, what you'd do again"
          value={entryText} onChange={(e) => setEntryText(e.target.value)} />
        <label className="flex items-center gap-2 wp-caption cursor-pointer">
          <input type="checkbox" checked={entryShared} onChange={(e) => setEntryShared(e.target.checked)} />
          Share it with the group (otherwise only you see it)
        </label>
      </section>

      {places.length > 0 && (
        <section className="wp-wrapup-section" aria-labelledby={`${textId}-places`}>
          <h3 id={`${textId}-places`} className="wp-wrapup-title">
            Rate the places{" "}
            <span className="wp-wrapup-count">{rated} of {places.length} rated · optional</span>
          </h3>
          <p className="wp-caption">
            The group&apos;s average picks its favorite in Trip Wrapped. Tap the heart on your one favorite activity.
          </p>
          <div className="wp-wrapup-places">
            {byDay.map(([day, list]) => (
              <div key={day} className="wp-wrapup-day">
                <p className="wp-wrapup-day-label">Day {day}</p>
                <ul>
                  {list.map((p) => {
                    const group = placeReviews?.places[p.key];
                    const picked = favorite === p.key;
                    const earlier = myPlaceStars.get(p.key);
                    // Others who picked it (the member's own pick shows on the heart).
                    const others = (tripReviews?.favorites?.[p.key]?.uids ?? []).filter((u) => u !== myUid).length;
                    return (
                      <li key={p.key} className="wp-wrapup-place">
                        <span className="wp-wrapup-place-name">
                          {p.name}
                          {earlier != null && (
                            <span className="wp-wrapup-place-mine">
                              You rated it {earlier}★{placeStars.get(p.key) !== earlier ? " (changing it)" : ""}
                            </span>
                          )}
                          {(group || others > 0) && (
                            <span className="wp-wrapup-place-group">
                              {group && `Group ${group.average.toFixed(1)}★ · ${group.count}`}
                              {group && others > 0 && " · "}
                              {others > 0 && `${others} ${others === 1 ? "favorite" : "favorites"}`}
                            </span>
                          )}
                        </span>
                        <span className="wp-wrapup-place-rate">
                          <StarPicker value={placeStars.get(p.key) ?? 0} label={`Stars for ${p.name}`} showWord={false}
                            onChange={(n) => setPlaceStars((m) => new Map(m).set(p.key, n))} />
                          <button type="button" className="wp-favorite" aria-pressed={picked}
                            aria-label={picked ? `${p.name} is your favorite` : `Make ${p.name} your favorite`}
                            title={picked ? "Your favorite (tap to unpick)" : "Your favorite activity of the trip"}
                            onClick={() => setFavorite(picked ? null : p.key)}>
                            {picked ? "♥" : "♡"}
                          </button>
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </div>
        </section>
      )}

      {error && <p className="wp-caption" role="alert" style={{ color: "var(--color-error)" }}>{error}</p>}
      <div className="wp-review-form-actions">
        {onCancel && (
          <Button type="button" variant="secondary" onClick={onCancel} disabled={saving}>Not yet</Button>
        )}
        <Button type="submit" loading={saving}>{submitLabel}</Button>
      </div>
    </form>
  );
}

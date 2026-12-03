"use client";

import { useId, useState } from "react";

import { Button } from "@/components/ui";
import { MAX_REVIEW_CHARS } from "@/lib/travel";

const STAR_WORDS = ["Poor", "Fair", "Good", "Great", "Loved it"];

/**
 * Five stars to pick from (whole stars), as radio buttons: arrow keys move between them. `showWord` says what the
 * stars mean beside them ("Great"); off where the stars must stay put (a list of them, as the trip's wrap-up has).
 */
export function StarPicker({ value, onChange, label, showWord = true }: {
  value: number; onChange: (stars: number) => void; label: string; showWord?: boolean;
}) {
  const [hover, setHover] = useState(0);
  const shown = hover || value;
  return (
    <div className="wp-stars-input" role="radiogroup" aria-label={label} onMouseLeave={() => setHover(0)}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} type="button" role="radio" aria-checked={value === n}
          aria-label={`${n} star${n === 1 ? "" : "s"}: ${STAR_WORDS[n - 1]}`}
          tabIndex={value === n || (value === 0 && n === 1) ? 0 : -1}
          className="wp-star" data-on={n <= shown || undefined}
          onMouseEnter={() => setHover(n)} onClick={() => onChange(n)}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight" || e.key === "ArrowUp") { e.preventDefault(); onChange(Math.min(5, (value || 0) + 1)); }
            if (e.key === "ArrowLeft" || e.key === "ArrowDown") { e.preventDefault(); onChange(Math.max(1, (value || 2) - 1)); }
          }}>
          ★
        </button>
      ))}
      {showWord && shown > 0 && <span className="wp-stars-word">{STAR_WORDS[shown - 1]}</span>}
    </div>
  );
}

/** Stars as text, for a review or a place's average: "★★★★☆". */
export function Stars({ value, label }: { value: number; label?: string }) {
  const full = Math.round(value);
  return (
    <span className="wp-stars" role="img" aria-label={label ?? `${value} out of 5 stars`}>
      <span aria-hidden="true">{"★".repeat(full)}<span className="wp-stars-empty">{"★".repeat(5 - full)}</span></span>
    </span>
  );
}

/**
 * Reviewing a place: 1-5 stars and, if they like, a written review, then Save (or Skip). Asked for right after a place is checked off,
 * and used to edit a review already written.
 */
export default function PlaceReview({ placeName, initialStars = 0, initialText = "", onSave, onCancel, prompt = true }: {
  placeName: string;
  initialStars?: number;
  initialText?: string;
  onSave: (stars: number, text: string) => Promise<void>;
  onCancel: () => void;
  /** Asked after a check-off ("How was it?", with Skip), not an edit ("Edit your review", with Cancel). */
  prompt?: boolean;
}) {
  const [stars, setStars] = useState(initialStars);
  const [text, setText] = useState(initialText);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const textId = useId();
  async function save() {
    if (stars < 1) {
      setError("Pick from 1 to 5 stars.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onSave(stars, text.trim());
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Your review didn't save. Try again.");
      setSaving(false);
    }
  }

  return (
    <form className="wp-review-form" aria-label={`Review ${placeName}`}
      onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <p className="wp-review-form-title">{prompt ? `How was ${placeName}?` : `Edit your review of ${placeName}`}</p>
      <StarPicker value={stars} onChange={(n) => { setStars(n); setError(null); }} label={`Stars for ${placeName}`} />
      <label htmlFor={textId} className="sr-only">Your review of {placeName}</label>
      <textarea id={textId} className="wp-control wp-review-text" rows={3} maxLength={MAX_REVIEW_CHARS}
        placeholder="What was it like? Worth the visit? (optional)" value={text}
        onChange={(e) => { setText(e.target.value); setError(null); }} />
      {error && <p className="wp-caption" role="alert" style={{ color: "var(--color-error)" }}>{error}</p>}
      <div className="wp-review-form-actions">
        <Button type="button" variant="ghost" size="sm" onClick={onCancel} disabled={saving}>
          {prompt ? "Skip" : "Cancel"}
        </Button>
        <Button type="submit" size="sm" loading={saving}>{prompt ? "Save review" : "Save changes"}</Button>
      </div>
    </form>
  );
}

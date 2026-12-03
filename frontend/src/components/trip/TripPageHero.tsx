import type { ReactNode } from "react";

export interface TripPageHeroProps {
  /** The trip's cover photo; a pine-and-sun wash stands in without one. */
  imageUrl?: string | null;
  /** What this page is, above the title ("Packing list", "Group budget"). */
  eyebrow: string;
  title: string;
  /** A line under the title: who's going, the dates, where. */
  meta?: ReactNode;
  /** Buttons at the right of the hero (`.wp-trip-hero-action` for the main one, `.wp-trip-hero-ghost` for others). */
  actions?: ReactNode;
  /** A shorter hero, for pages whose own tools need the room (the calendar). */
  compact?: boolean;
}

/**
 * The opening of each of a trip's own pages (Budget, Packing list, Calendar, Weather): the trip's photo under a dark
 * wash, the page's name as an eyebrow and the trip's name as a display title, as the landing page and the Budget page
 * open. Styles: styles/trip-page.css.
 */
export default function TripPageHero({ imageUrl, eyebrow, title, meta, actions, compact = false }: TripPageHeroProps) {
  return (
    <header className={compact ? "wp-trip-hero wp-trip-hero--compact" : "wp-trip-hero"}>
      {/* eslint-disable-next-line @next/next/no-img-element -- the trip photo is any host's (Unsplash, Commons) */}
      {imageUrl ? <img src={imageUrl} alt="" className="wp-trip-hero-photo" /> : <div className="wp-trip-hero-fallback" />}
      <div className="wp-trip-hero-shade" />
      <div className="flex flex-wrap items-end justify-between gap-6">
        <div className="min-w-0 max-w-2xl">
          <span className="wp-eyebrow">{eyebrow}</span>
          <h1 className="wp-trip-hero-title mt-2">{title}</h1>
          {meta && <div className="wp-trip-hero-meta">{meta}</div>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
      </div>
    </header>
  );
}

/** "← Back to the planner", above a trip page's hero. */
export function TripBackLink({ onClick, label = "Back to the planner" }: { onClick: () => void; label?: string }) {
  return (
    <button type="button" onClick={onClick} className="wp-trip-back">
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
        <path d="M11 3L5 8l6 5" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      {label}
    </button>
  );
}

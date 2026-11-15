"use client";

import type { KeyboardEvent, MouseEvent } from "react";

export interface PhotoCreditProps {
  credit: string;
  /** The photo's page (author and license); without one the credit is plain text. */
  url?: string | null;
  /** Which corner of the photo it sits in (wp-card-chip--start / --end). */
  side?: "start" | "end";
  /** The card is itself a link: an <a> can't sit inside another, so the credit opens its page itself. */
  insideLink?: boolean;
  /** Top of the photo instead of the bottom (when the card lays its own text over the bottom). */
  top?: boolean;
  /** In the card's own text, where it's put (not pinned to a corner of the photo). */
  inline?: boolean;
}

/** A photo's credit on a trip card, linking to the photo's page in a new tab without opening the trip. */
export default function PhotoCredit({
  credit, url, side = "end", insideLink = false, top = false, inline = false,
}: PhotoCreditProps) {
  const className = inline ? "wp-card-chip wp-card-credit wp-card-credit--inline" : `wp-card-chip wp-card-chip--${side} wp-card-credit`;
  const style = top ? { top: "var(--space-3)", bottom: "auto" } : undefined;
  if (!url) return <span className={className} style={style}>{credit}</span>;
  if (!insideLink) {
    return (
      <span className={className} style={style}>
        <a href={url} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}>{credit}</a>
      </span>
    );
  }
  const open = (e: MouseEvent | KeyboardEvent) => {
    e.preventDefault(); // not the card's link
    e.stopPropagation();
    window.open(url, "_blank", "noopener,noreferrer");
  };
  return (
    <span className={className} style={style}>
      <span
        role="link"
        tabIndex={0}
        title={`Photo: ${credit}`}
        onClick={open}
        onKeyDown={(e) => {
          if (e.key === "Enter") open(e);
        }}
      >
        {credit}
      </span>
    </span>
  );
}

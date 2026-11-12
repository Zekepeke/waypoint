"use client";

import { useEffect, useRef, useState } from "react";

import { useAuth } from "@/context/AuthContext";
import { routes } from "@/lib/routes";

/** Ratings run 1-5 stars, in half stars. */
const MIN = 1;
const MAX = 5;

function Star({ fill }: { fill: 0 | 0.5 | 1 }) {
  const stop = fill === 1 ? "100%" : fill === 0.5 ? "50%" : "0%";
  return (
    <svg viewBox="0 0 24 24" className="h-6 w-6" aria-hidden="true">
      <defs>
        <linearGradient id={`half-${fill}`}>
          <stop offset={stop} stopColor="var(--color-sun, #f5b301)" />
          <stop offset={stop} stopColor="transparent" />
        </linearGradient>
      </defs>
      <path
        d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.3 6.1 20.5l1.2-6.5L2.5 9.4l6.6-.9z"
        fill={`url(#half-${fill})`}
        stroke="var(--color-sun, #f5b301)"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/**
 * Rate a shared trip, in a small pop-up that drops from its rating tag (not a dialog over the page): five stars,
 * each one's left half for the half star (3.5) and its right half for the whole (4), from 1 to 5. Picking one is the
 * decision: the pop-up closes at once and the card saves it in the background (SuggestedTripCard). The arrow keys
 * move in half stars and Enter picks. Signed out, it offers to sign in. Closes on a click outside or Escape. As
 * small as it can be: just the stars and the rating they make.
 */
export default function RatingPopover({ current, onPick, onClose }: {
  /** The traveler's rating so far, if known: shown to start from. */
  current: number | null;
  onPick: (stars: number) => void;
  onClose: () => void;
}) {
  const { firebaseUser } = useAuth();
  const [hover, setHover] = useState<number | null>(null);
  const [keyed, setKeyed] = useState<number | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const starsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    starsRef.current?.focus();
    const away = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const escape = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", escape);
    };
  }, [onClose]);

  const shown = hover ?? keyed ?? current ?? 0;
  const fillOf = (n: number): 0 | 0.5 | 1 => (shown >= n ? 1 : shown >= n - 0.5 ? 0.5 : 0);

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Enter" && (keyed ?? current) != null) {
      e.preventDefault();
      onPick((keyed ?? current) as number);
      return;
    }
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const step = e.key === "ArrowRight" ? 0.5 : -0.5;
    setKeyed((k) => {
      const from = k ?? current;
      return Math.min(MAX, Math.max(MIN, from == null ? MIN : from + step));
    });
  }

  return (
    <div
      ref={ref}
      role="dialog"
      aria-label="Rate this trip"
      className="absolute right-3 top-11 z-20 w-auto rounded-lg border px-2.5 py-2 shadow-lg"
      style={{ background: "var(--color-surface)", borderColor: "var(--color-border)" }}
    >
      {/* The little point up to the rating tag it came from. */}
      <span
        aria-hidden="true"
        className="absolute -top-1.5 right-5 h-2.5 w-2.5 rotate-45 border-l border-t"
        style={{ background: "var(--color-surface)", borderColor: "var(--color-border)" }}
      />
      {!firebaseUser ? (
        <p className="whitespace-nowrap text-xs">
          <a className="font-semibold underline" style={{ color: "var(--color-accent)" }}
            href={`${routes.login}?next=${encodeURIComponent("/browse")}`}>
            Sign in
          </a>{" "}
          to rate trips.
        </p>
      ) : (
        <>
          <p className="text-[11px] font-semibold">Rate this trip</p>
          <div
            ref={starsRef}
            role="radiogroup"
            aria-label="Stars, 1 to 5"
            tabIndex={0}
            onKeyDown={onKeyDown}
            onMouseLeave={() => setHover(null)}
            className="mt-0.5 flex items-center rounded-md outline-none focus-visible:ring-2"
          >
            {[1, 2, 3, 4, 5].map((n) => (
              <span key={n} className="relative inline-block">
                <Star fill={fillOf(n)} />
                {/* The star's left half is the half star (n - 0.5), its right half the whole one. The first star is
                    1 all across: there's no half star under 1. */}
                {(n === MIN ? [MIN] : [n - 0.5, n]).map((v, half, values) => (
                  <button
                    key={v}
                    type="button"
                    role="radio"
                    aria-checked={(keyed ?? current) === v}
                    aria-label={`${v} ${v === 1 ? "star" : "stars"}`}
                    tabIndex={-1}
                    className={`absolute inset-y-0 cursor-pointer ${values.length === 1 ? "inset-x-0" : half === 0 ? "left-0 w-1/2" : "right-0 w-1/2"}`}
                    onMouseEnter={() => setHover(v)}
                    onClick={() => onPick(v)}
                  />
                ))}
              </span>
            ))}
            <span className="ml-1 w-7 text-xs font-semibold tabular-nums" aria-live="polite">
              {shown ? shown.toFixed(1) : "–"}
            </span>
          </div>
        </>
      )}
    </div>
  );
}

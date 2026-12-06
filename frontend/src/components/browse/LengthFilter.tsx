"use client";

import { useEffect, useId, useRef, useState } from "react";

import { MAX_TRIP_DAYS } from "@/lib/browseFilters";

/** How long the filter waits after the last change (a slider being dragged) before asking for trips again. */
const SETTLE_MS = 350;

const clamp = (n: number) => Math.min(MAX_TRIP_DAYS, Math.max(1, Math.round(n)));

/**
 * Browse Trips' trip-length filter: a slider with two handles (shortest and longest) and, beside it, a box for each
 * to type a length into, from 1 to MAX_TRIP_DAYS days (the longest a trip can be). They follow each other as they
 * change: the boxes show where the handles are while one is dragged, and a length typed moves its handle at once
 * (one that would pass the other end waits until the box is left: "1" on the way to "15" doesn't pull the shortest
 * down). The shorter end never passes the longer. The new range is handed on once it settles, so dragging or typing
 * asks for trips once, not at every step.
 */
export default function LengthFilter({ min, max, onChange, className = "" }: {
  min: number;
  max: number;
  onChange: (min: number, max: number) => void;
  /** Its width in the row: the slider takes whatever the boxes beside it leave. */
  className?: string;
}) {
  const id = useId();
  const [range, setRange] = useState<[number, number]>([min, max]);
  // What's typed, while it's being typed (it may be empty, or not a number yet); null when the box shows the range.
  const [typed, setTyped] = useState<[string | null, string | null]>([null, null]);
  const changed = useRef(false);

  // The range it was given changed (the section cleared its filters, or took this one's last change): show it.
  const [from, setFrom] = useState<[number, number]>([min, max]);
  if (from[0] !== min || from[1] !== max) {
    setFrom([min, max]);
    setRange([min, max]);
  }

  useEffect(() => {
    if (!changed.current) return;
    const timer = setTimeout(() => {
      changed.current = false;
      onChange(range[0], range[1]);
    }, SETTLE_MS);
    return () => clearTimeout(timer);
  }, [range, onChange]);

  function set(lo: number, hi: number, moved: "lo" | "hi") {
    let a = clamp(lo);
    let b = clamp(hi);
    if (a > b) {
      if (moved === "lo") b = a;
      else a = b;
    }
    changed.current = true;
    setRange([a, b]);
  }

  /** A length being typed: shown as typed, and moving its handle as soon as it's a length that fits. */
  function type(which: 0 | 1, text: string) {
    const digits = text.replace(/\D/g, "").slice(0, 2); // digits only, at most two (30 is the longest)
    setTyped(which === 0 ? [digits, typed[1]] : [typed[0], digits]);
    const n = Number(digits);
    if (!digits || n < 1 || n > MAX_TRIP_DAYS) return; // not a length yet
    if (which === 0 && n <= range[1]) set(n, range[1], "lo");
    if (which === 1 && n >= range[0]) set(range[0], n, "hi");
  }

  function commitTyped(which: 0 | 1) {
    const text = typed[which];
    setTyped(which === 0 ? [null, typed[1]] : [typed[0], null]);
    if (text === null) return;
    const n = Number(text);
    if (!Number.isFinite(n) || text.trim() === "") return; // left as it was
    if (which === 0) set(n, range[1], "lo");
    else set(range[0], n, "hi");
  }

  const pct = (n: number) => ((n - 1) / (MAX_TRIP_DAYS - 1)) * 100;
  // A handle dragged: the boxes show where the handles are now, not what was being typed.
  const slide = (lo: number, hi: number, moved: "lo" | "hi") => {
    setTyped([null, null]);
    set(lo, hi, moved);
  };

  return (
    <div className={`max-w-full ${className}`} role="group" aria-labelledby={`${id}-label`}>
      <span id={`${id}-label`} className="wp-label">Length</span>
      {/* Always one row: the slider on the left, taking the width the boxes leave (never under 6rem), the lengths to type on its right. */}
      <div className="mt-2 flex items-center gap-3">
      <div
        className="wp-dual-range min-w-24 flex-1"
        style={{ "--lo": `${pct(range[0])}%`, "--hi": `${pct(range[1])}%` } as React.CSSProperties}
      >
        <input
          type="range"
          min={1}
          max={MAX_TRIP_DAYS}
          value={range[0]}
          aria-label="Shortest trip, days"
          onChange={(e) => slide(Number(e.target.value), range[1], "lo")}
        />
        <input
          type="range"
          min={1}
          max={MAX_TRIP_DAYS}
          value={range[1]}
          aria-label="Longest trip, days"
          onChange={(e) => slide(range[0], Number(e.target.value), "hi")}
        />
      </div>
      <div className="flex shrink-0 items-center gap-2 wp-caption">
        <input
          // A plain box (no up/down arrows) that takes digits; the keyboard on a phone is the number pad.
          type="text"
          inputMode="numeric"
          maxLength={2}
          className="wp-control w-10! min-h-0! px-1! py-1! text-center text-sm [@media(pointer:coarse)]:min-h-11! [@media(pointer:coarse)]:w-11! [@media(pointer:coarse)]:text-base"
          aria-label="Shortest trip, days (type)"
          value={typed[0] ?? String(range[0])}
          onChange={(e) => type(0, e.target.value)}
          onBlur={() => commitTyped(0)}
          onKeyDown={(e) => e.key === "Enter" && commitTyped(0)}
        />
        <span aria-hidden="true">-</span>
        <input
          // A plain box (no up/down arrows) that takes digits; the keyboard on a phone is the number pad.
          type="text"
          inputMode="numeric"
          maxLength={2}
          className="wp-control w-10! min-h-0! px-1! py-1! text-center text-sm [@media(pointer:coarse)]:min-h-11! [@media(pointer:coarse)]:w-11! [@media(pointer:coarse)]:text-base"
          aria-label="Longest trip, days (type)"
          value={typed[1] ?? String(range[1])}
          onChange={(e) => type(1, e.target.value)}
          onBlur={() => commitTyped(1)}
          onKeyDown={(e) => e.key === "Enter" && commitTyped(1)}
        />
        <span>days</span>
      </div>
      </div>
    </div>
  );
}

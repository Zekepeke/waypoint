"use client";

import { useEffect, useRef, type RefObject } from "react";

/**
 * How far a section has been scrolled through, from 0 to 1, reported once per animation frame.
 *
 * - `"pinned"`: 0 when the section's top reaches the viewport top, 1 when its bottom reaches the viewport
 *   bottom. For tall sections with a `position: sticky` stage inside.
 * - `"pass"`: 0 when the section's top enters at the bottom of the viewport, 1 when its bottom leaves the top.
 */
export function useScrollProgress<T extends HTMLElement>(
  ref: RefObject<T | null>,
  onProgress: (p: number, el: T) => void,
  mode: "pinned" | "pass" = "pinned",
): void {
  const callback = useRef(onProgress);
  useEffect(() => {
    callback.current = onProgress;
  });

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let frame = 0;
    const update = () => {
      frame = 0;
      const r = el.getBoundingClientRect();
      const vh = window.innerHeight;
      const p = mode === "pinned" ? -r.top / Math.max(1, r.height - vh) : (vh - r.top) / Math.max(1, vh + r.height);
      callback.current(Math.max(0, Math.min(1, p)), el);
    };
    const schedule = () => {
      if (!frame) frame = window.requestAnimationFrame(update);
    };
    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule, { passive: true });
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      window.cancelAnimationFrame(frame);
    };
  }, [ref, mode]);
}

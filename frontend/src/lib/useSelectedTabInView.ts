"use client";

import { useEffect, useRef } from "react";

/**
 * For a tab strip that scrolls sideways (`.wp-segmented--scroll`): keeps the selected tab in view, centred when it
 * had to move, so a phone that opens on a tab past the edge shows which one it is. Put the ref on the strip, and
 * pass what's selected so it runs when that changes.
 */
export function useSelectedTabInView<T extends HTMLElement>(selected: unknown) {
  const ref = useRef<T>(null);
  useEffect(() => {
    const strip = ref.current;
    const tab = strip?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (!strip || !tab || strip.scrollWidth <= strip.clientWidth) return;
    const box = strip.getBoundingClientRect();
    const at = tab.getBoundingClientRect();
    if (at.left >= box.left && at.right <= box.right) return;
    strip.scrollLeft += at.left - box.left - (box.width - at.width) / 2;
  }, [selected]);
  return ref;
}

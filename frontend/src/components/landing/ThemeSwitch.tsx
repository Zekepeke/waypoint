"use client";

import { useEffect, useState, useSyncExternalStore } from "react";

/** localStorage key for the landing page's day/night choice. Also read by the pre-paint script in the root layout. */
export const THEME_KEY = "waypoint-theme";

/** How long colors cross-fade after a flip, in ms. Matches the sky's fade in Landscape. */
const FADE_MS = 800;
/** How long the circular reveal takes to cover the page, in ms. */
const REVEAL_MS = 900;

const html = () => document.documentElement;

function subscribe(onChange: () => void) {
  const observer = new MutationObserver(onChange);
  observer.observe(html(), { attributes: true, attributeFilter: ["data-theme"] });
  return () => observer.disconnect();
}

const isDark = () => html().dataset.theme === "dark";

function stored(): string | null {
  try {
    return localStorage.getItem(THEME_KEY);
  } catch {
    return null;
  }
}

/**
 * The day/night switch in the hero. Night turns the landing dark and runs its day backwards, so the moon
 * travels the ridges and the sun comes up at the end. The choice is remembered, and only the landing (and
 * its auth modal routes) wears it: leaving the page puts the light theme back.
 */
export default function ThemeSwitch() {
  const dark = useSyncExternalStore(subscribe, isDark, () => false);
  // The knob only squishes once the reader has flipped it, not when the page loads.
  const [moved, setMoved] = useState(false);

  // Arriving from another page skips the pre-paint script, so apply the saved choice here too.
  useEffect(() => {
    if (stored() === "dark") html().dataset.theme = "dark";
    return () => {
      delete html().dataset.theme;
    };
  }, []);

  function flip(e: React.MouseEvent<HTMLButtonElement>) {
    const next = !dark;
    setMoved(true);
    const root = html();
    const apply = () => {
      if (next) root.dataset.theme = "dark";
      else delete root.dataset.theme;
    };
    try {
      localStorage.setItem(THEME_KEY, next ? "dark" : "light");
    } catch {
      // Private mode: the switch still works for this visit.
    }

    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      apply();
      return;
    }
    // The new theme spreads out from the switch in a widening circle. The sky jumps straight to the new theme
    // underneath it (data-theme-instant), since the circle already does the blending.
    if (typeof document.startViewTransition === "function") {
      const knob = e.currentTarget.querySelector(".lp-switch-knob")?.getBoundingClientRect() ?? e.currentTarget.getBoundingClientRect();
      const x = knob.left + knob.width / 2;
      const y = knob.top + knob.height / 2;
      const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
      root.dataset.themeInstant = "";
      const transition = document.startViewTransition(apply);
      void transition.ready.then(() => {
        root.animate(
          { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
          { duration: REVEAL_MS, easing: "cubic-bezier(0.65, 0, 0.35, 1)", pseudoElement: "::view-transition-new(root)" },
        );
      });
      void transition.finished.finally(() => delete root.dataset.themeInstant);
      return;
    }
    // Otherwise colors cross-fade, in step with the sky.
    root.dataset.themeFade = "";
    window.setTimeout(() => delete root.dataset.themeFade, FADE_MS);
    apply();
  }

  return (
    <button
      type="button"
      role="switch"
      aria-checked={dark}
      aria-label="Night mode"
      className="lp-switch"
      data-moved={moved || undefined}
      onClick={flip}
    >
      <span className="lp-switch-label" data-on={!dark || undefined} aria-hidden="true">
        Day
      </span>
      <span className="lp-switch-track" aria-hidden="true">
        <span className="lp-switch-knob">
          <span className="lp-switch-face" />
        </span>
      </span>
      <span className="lp-switch-label" data-on={dark || undefined} aria-hidden="true">
        Night
      </span>
    </button>
  );
}

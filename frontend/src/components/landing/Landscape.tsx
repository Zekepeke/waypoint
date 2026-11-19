"use client";

import { useEffect, useRef } from "react";

import {
  DARK_FRAMES,
  FRAMES,
  STOP_X,
  VIEW_H,
  VIEW_W,
  geometry,
  lerp,
  locate,
  luminance,
  mixRGB,
  parseColor,
  peakRise,
  rgbString,
  ridgeRise,
  skyPath,
  type ColorToken,
  type FrameName,
  type LandFrame,
  type RGB,
  type Station,
} from "@/components/landing/landGeometry";

/** Section ids the landscape keys its scenes to, in page order. */
export const SCENE_IDS = { hero: "lp-hero", trips: "trips", planner: "planner", crew: "groups", cta: "lp-cta" } as const;

/** A small integer hash (mulberry32), so star positions are identical on the server and in every browser. */
function seeded(seed: number): () => number {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// A fixed scatter, rounded to whole hundredths so server and client render the same style strings.
const STARS = (() => {
  const rand = seeded(307);
  const round = (n: number) => Math.round(n * 100) / 100;
  return Array.from({ length: 46 }, () => ({
    x: round(rand() * 100),
    y: round(rand() * 58),
    size: rand() > 0.82 ? 3 : 2,
    delay: round(rand() * 4),
  }));
})();

const clamp01 = (v: number) => Math.max(0, Math.min(1, v));

/** Space kept between the closing scene's content and the tallest peak, and between the orb and the ridge, in px. */
const CTA_GAP = 32;
const ORB_GAP = 10;
/** The top of the travelling body's arc, as a share of the viewport height. */
const NOON = 0.14;
/** How long the travelling body takes to catch up most of the way (63%) to where the scroll says it should be, in
 * ms: by time, not by frame, so it glides the same at 60 Hz and 120 Hz and through a dropped frame. */
const GLIDE_MS = 120;
/** How long the sky takes to cross-fade when the theme flips, in ms. */
const THEME_FADE = 800;

interface Layout {
  stations: Station[];
  /** The final scene's reveal, lowered when the closing content needs the room. */
  finalReveal: number;
  /** Where the closing content starts and ends, measured from the top of the scene (the top of the viewport at rest). */
  ctaContentTop: number;
  ctaContentBottom: number;
}

/** Document y where each scene starts holding its frame and where it lets go, and the closing scene's fit. */
function measure(vh: number, pxPerUnit: number): Layout | null {
  const box = (id: string) => {
    const el = document.getElementById(id);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { el, top: r.top + window.scrollY, bottom: r.bottom + window.scrollY };
  };
  const trips = box(SCENE_IDS.trips);
  const planner = box(SCENE_IDS.planner);
  const crew = box(SCENE_IDS.crew);
  const cta = box(SCENE_IDS.cta);
  if (!trips || !planner || !crew || !cta) return null;

  const crewHold = Math.max(crew.top, crew.bottom - vh);
  const raw: Station[] = [
    { y: 0, frame: "hero" },
    { y: trips.top, frame: "trips" },
    { y: trips.bottom - vh, frame: "trips" },
    { y: planner.top, frame: "planner" },
    { y: planner.bottom - vh, frame: "planner" },
    { y: crew.top, frame: "crew" },
    { y: crewHold, frame: "crew" },
    { y: (crewHold + cta.top) / 2, frame: "dusk" },
    { y: cta.top, frame: "final" },
  ];
  // Keep the stations in order even when a scene is shorter than the viewport.
  let floor = 0;
  const stations = raw.map((s) => ({ ...s, y: (floor = Math.max(floor, s.y)) }));

  // Size the last ridges so the tallest peak stays clear of the closing content at rest.
  const content = cta.el.querySelector<HTMLElement>(".lp-cta-inner");
  const ctaContentTop = content ? content.getBoundingClientRect().top + window.scrollY - cta.top : vh * 0.2;
  const ctaContentBottom = content ? content.getBoundingClientRect().bottom + window.scrollY - cta.top : vh * 0.5;
  const final = FRAMES.final;
  const room = vh - ctaContentBottom - CTA_GAP - (final.lift ?? 0) * vh - peakRise(final.amp) * pxPerUnit;
  const finalReveal = Math.max(0.1, Math.min(final.reveal ?? 0.32, room / vh));
  return { stations, finalReveal, ctaContentTop, ctaContentBottom };
}

const isDark = () => document.documentElement.dataset.theme === "dark";

/**
 * The sky and the ridgelines behind the whole landing page. Sits at the foot of the hero, then stays
 * pinned to the bottom of the viewport and reshapes itself scene by scene as the page scrolls.
 * In the light theme the day runs from morning to night; in the dark theme from night to morning, so the
 * sun and the moon trade places. With reduced motion it rests at the bottom of the hero and does not move.
 */
export default function Landscape() {
  const skyRef = useRef<HTMLDivElement>(null);
  const travelSunRef = useRef<HTMLDivElement>(null);
  const travelMoonRef = useRef<HTMLDivElement>(null);
  const finaleSunRef = useRef<HTMLDivElement>(null);
  const finaleMoonRef = useRef<HTMLDivElement>(null);
  const starsRef = useRef<HTMLDivElement>(null);
  const landRef = useRef<HTMLDivElement>(null);
  const farRef = useRef<SVGPathElement>(null);
  const midRef = useRef<SVGPathElement>(null);
  const nearRef = useRef<SVGPathElement>(null);
  const routeRef = useRef<SVGPathElement>(null);
  const haloRef = useRef<SVGCircleElement>(null);
  const stopRefs = useRef<(HTMLSpanElement | null)[]>([]);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const land = landRef.current;
    const sky = skyRef.current;
    if (!land || !sky) return;
    const html = document.documentElement;

    const root = getComputedStyle(html);
    const colors = new Map<ColorToken, RGB>();
    const color = (token: ColorToken) => {
      let c = colors.get(token);
      if (!c) colors.set(token, (c = parseColor(root.getPropertyValue(token))));
      return c;
    };

    let layout: Layout | null = null;
    let frame = 0;
    let skyFlag = "";
    // 0 is the light theme, 1 the dark one; eased between them when the theme flips.
    let theme = isDark() ? 1 : 0;
    let themeFrom = theme;
    let themeTo = theme;
    let themeStart = 0;
    // How far along its arc the travelling body is drawn, easing toward where the scroll says it should be.
    let travelS: number | null = null;
    let lastFrame = 0;
    // Where the closing bodies rest (centers, in px), measured once per layout rather than every frame: reading
    // offsetLeft/Top right after writing styles would make the browser lay the page out again on every scroll frame.
    let rests: { moon: { x: number; y: number }; sun: { x: number; y: number } } | null = null;

    // Content above the ridges has to clear their real height, not their average: publish the tallest crest the trips
    // scene's land reaches, so the shelf can leave exactly that much room (TripShelf's padding reads it).
    const publishRidge = () => {
      const pxPerUnit = land.getBoundingClientRect().height / VIEW_H || 1;
      html.style.setProperty("--lp-ridge-trips", `${Math.ceil(ridgeRise(FRAMES.trips, pxPerUnit, window.innerHeight))}px`);
    };
    publishRidge();

    const update = (now = performance.now()) => {
      frame = 0;
      const vh = window.innerHeight;
      const vw = window.innerWidth;
      const landBox = land.getBoundingClientRect();
      const pxPerUnit = landBox.height / VIEW_H || 1;
      layout ??= measure(vh, pxPerUnit);
      if (!layout) return;
      const { stations, finalReveal, ctaContentTop, ctaContentBottom } = layout;

      if (theme !== themeTo) {
        const p = Math.min(1, (now - themeStart) / THEME_FADE);
        theme = lerp(themeFrom, themeTo, p * p * (3 - 2 * p));
        if (p < 1) schedule();
      }

      const y = window.scrollY;
      const { a: an, b: bn, t } = locate(stations, y);
      // The closing ridges stay under the closing content the whole way in, not only once it comes to rest:
      // while the content is still low, they wait lower and rise behind it as it settles.
      const ctaContentNow = stations[stations.length - 1].y - y + ctaContentBottom;
      const roomNow = vh - ctaContentNow - CTA_GAP - (FRAMES.final.lift ?? 0) * vh - peakRise(FRAMES.final.amp) * pxPerUnit;
      const cap = Math.max(0.03, roomNow / vh);
      const ctaOnScreen = stations[stations.length - 1].y - y + ctaContentTop < vh;
      const fit = (f: LandFrame, name: FrameName): LandFrame => {
        const reveal = name === "final" ? Math.min(finalReveal, cap) : f.reveal;
        // Any frame's land gives way to the closing content once it comes on screen: the hills drop away to
        // let it through, and the peaks rise behind it as it settles.
        return reveal === null || !ctaOnScreen ? { ...f, reveal } : { ...f, reveal: Math.min(reveal, cap) };
      };
      const la = fit(FRAMES[an], an);
      const lb = fit(FRAMES[bn], bn);
      const da = DARK_FRAMES[an];
      const db = DARK_FRAMES[bn];
      const g = geometry(la, lb, t, (y / vh) * 0.9, pxPerUnit, vh);

      // Colors: each theme's blend along the page, then blended between the themes.
      const pick = (key: "sky" | "far" | "mid" | "near"): RGB =>
        mixRGB(mixRGB(color(la[key]), color(lb[key]), t), mixRGB(color(da[key]), color(db[key]), t), theme);
      const skyRGB = pick("sky");
      const nearRGB = pick("near");

      farRef.current?.setAttribute("d", g.far);
      midRef.current?.setAttribute("d", g.mid);
      nearRef.current?.setAttribute("d", g.near);
      routeRef.current?.setAttribute("d", g.route);
      farRef.current?.style.setProperty("fill", rgbString(pick("far")));
      midRef.current?.style.setProperty("fill", rgbString(pick("mid")));
      nearRef.current?.style.setProperty("fill", rgbString(nearRGB));
      g.stops.forEach(([sx, sy], i) => {
        const el = stopRefs.current[i];
        if (el) el.style.top = `${(sy / VIEW_H) * 100}%`;
        if (i === g.stops.length - 1) {
          haloRef.current?.setAttribute("cx", String(sx));
          haloRef.current?.setAttribute("cy", String(sy));
        }
      });

      sky.style.backgroundColor = rgbString(skyRGB);
      html.style.setProperty("--lp-ground", rgbString(nearRGB));
      const flag = luminance(skyRGB) > 0.5 ? "light" : "dark";
      if (flag !== skyFlag) html.dataset.lpSky = skyFlag = flag;

      const along = (p: number, q: number) => p + (q - p) * t;

      // Where each closing body rests: top right on wide screens; on phones, in the gap between the closing
      // content and the peaks. The travelling body ends its line at exactly that spot.
      const finales: [HTMLDivElement | null, number][] = [
        [finaleMoonRef.current, 1 - theme],
        [finaleSunRef.current, theme],
      ];
      if (!rests) {
        const peaksTop = vh * (1 - finalReveal - (FRAMES.final.lift ?? 0)) - peakRise(FRAMES.final.amp) * pxPerUnit;
        for (const [el] of finales) {
          if (!el) continue;
          if (vw < 768) {
            const h = el.offsetHeight;
            el.style.top = `${Math.min((ctaContentBottom + peaksTop) / 2 - h / 2, peaksTop - h - ORB_GAP).toFixed(0)}px`;
          } else {
            el.style.top = "";
          }
        }
        const restOf = (el: HTMLDivElement | null) =>
          el ? { x: el.offsetLeft + el.offsetWidth / 2, y: el.offsetTop + el.offsetHeight / 2 } : null;
        const moon = restOf(finaleMoonRef.current) ?? { x: vw * 0.8, y: vh * 0.2 };
        rests = { moon, sun: restOf(finaleSunRef.current) ?? moon };
      }
      const end = { x: lerp(rests.moon.x, rests.sun.x, theme), y: lerp(rests.moon.y, rests.sun.y, theme) };

      // The travelling body glides along one straight line for the whole page: from just below the bottom-left of the
      // screen to where the closing body rests, and fades into it there. The line is measured against the viewport,
      // not the hills (which reshape scene by scene), and nothing on the page moves it: it passes behind the content
      // (the sky sits under everything). Only its progress along the line is eased, so it never leaves the line.
      const finalY = stations[stations.length - 1].y;
      const sTarget = Math.max(0, Math.min(1, y / Math.max(1, finalY)));
      const dt = lastFrame ? Math.min(100, now - lastFrame) : 0;
      lastFrame = now;
      if (travelS === null) travelS = sTarget;
      else {
        travelS += (sTarget - travelS) * (1 - Math.exp(-dt / GLIDE_MS));
        if (Math.abs(sTarget - travelS) > 0.0001) schedule();
        else {
          travelS = sTarget;
          lastFrame = 0; // at rest: the next scroll starts timing afresh
        }
      }
      const { p, fade } = skyPath(travelS);
      const travelSun = travelSunRef.current;
      const travelMoon = travelMoonRef.current;
      if (travelSun && travelMoon) {
        const r = travelSun.offsetWidth / 2;
        const startX = 0.07 * vw;
        const startY = vh + r; // just below the bottom of the screen: it rises into view
        const x = lerp(startX, end.x, p);
        const ty = lerp(startY, end.y, p);
        const transform = `translate3d(${(x - r).toFixed(2)}px, ${(ty - r).toFixed(2)}px, 0)`;
        travelSun.style.transform = transform;
        travelMoon.style.transform = transform;
        travelSun.style.opacity = String((1 - fade) * (1 - theme));
        travelMoon.style.opacity = String((1 - fade) * theme);
        // Low in the sky the sun warms toward terracotta, as at sunrise; it brightens as it climbs.
        const h = clamp01((startY - ty) / Math.max(1, startY - Math.min(end.y, vh * NOON)));
        travelSun.style.backgroundColor = rgbString(mixRGB(color("--palette-sun"), color("--palette-terracotta"), (1 - h) ** 2 * 0.55));
      }

      // The closing body is where the line ends, and takes over from the travelling one as it fades.
      for (const [el, weight] of finales) {
        if (!el) continue;
        el.style.transform = "";
        el.style.opacity = String(fade * weight);
      }
      if (starsRef.current) {
        starsRef.current.style.opacity = String(lerp(along(la.stars, lb.stars), along(da.stars, db.stars), theme));
      }
    };
    function schedule() {
      if (!frame) frame = window.requestAnimationFrame(update);
    }
    const remeasure = () => {
      layout = null;
      rests = null;
      publishRidge();
      schedule();
    };

    // Cross-fade the sky when the day/night switch changes data-theme on <html>.
    const themeObserver = new MutationObserver(() => {
      const target = isDark() ? 1 : 0;
      if (target === themeTo) return;
      // A circular reveal (ThemeSwitch) already blends the old and new pages, so the sky just switches.
      themeFrom = "themeInstant" in html.dataset ? target : theme;
      themeTo = target;
      themeStart = performance.now();
      schedule();
    });
    themeObserver.observe(html, { attributes: true, attributeFilter: ["data-theme"] });

    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", remeasure, { passive: true });
    // Scene heights change as images load, filters run and fonts swap.
    const observer = new ResizeObserver(remeasure);
    observer.observe(document.body);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", remeasure);
      observer.disconnect();
      themeObserver.disconnect();
      window.cancelAnimationFrame(frame);
      delete html.dataset.lpSky;
      html.style.removeProperty("--lp-ground");
      html.style.removeProperty("--lp-ridge-trips");
    };
  }, []);

  const rest = geometry(FRAMES.hero, FRAMES.hero, 0, 0, 1, 0);

  return (
    <>
      <div className="lp-sky" ref={skyRef} aria-hidden="true">
        <div className="lp-stars" ref={starsRef}>
          {STARS.map((s, i) => (
            <span
              key={i}
              className="lp-star"
              style={{ left: `${s.x}%`, top: `${s.y}%`, width: s.size, height: s.size, animationDelay: `${s.delay}s` }}
            />
          ))}
        </div>
        <div className="lp-orb lp-orb--moon lp-orb--finale" ref={finaleMoonRef} />
        <div className="lp-orb lp-orb--sun lp-orb--finale" ref={finaleSunRef} />
        <div className="lp-orb lp-orb--sun lp-orb--travel" ref={travelSunRef} />
        <div className="lp-orb lp-orb--moon lp-orb--travel" ref={travelMoonRef} />
      </div>

      <div className="lp-land" ref={landRef} aria-hidden="true">
        <svg className="lp-land-svg" viewBox={`0 0 ${VIEW_W} ${VIEW_H}`} preserveAspectRatio="xMidYMax meet" focusable="false">
          <path ref={farRef} className="lp-ridge lp-ridge--far" d={rest.far} />
          <path ref={midRef} className="lp-ridge lp-ridge--mid" d={rest.mid} />
          <path ref={nearRef} className="lp-ridge lp-ridge--near" d={rest.near} />
          <path ref={routeRef} className="lp-land-route" d={rest.route} />
          <circle ref={haloRef} className="lp-land-halo" cx={rest.stops[3][0]} cy={rest.stops[3][1]} r="26" />
        </svg>
        {rest.stops.map(([, sy], i) => (
          <span
            key={i}
            ref={(el) => {
              stopRefs.current[i] = el;
            }}
            className="wp-marker lp-land-stop"
            style={{ left: `${(STOP_X[i] / VIEW_W) * 100}%`, top: `${(sy / VIEW_H) * 100}%` }}
          >
            {i + 1}
          </span>
        ))}
      </div>
    </>
  );
}

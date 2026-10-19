"use client";

import { useEffect, useRef } from "react";

const smoothstep = (t: number) => t * t * (3 - 2 * t);
const clamp = (v: number, min: number, max: number) => Math.max(min, Math.min(max, v));

const FINAL_SCALE = 1.45;
/** Share of the scaled horizon pushed below the dark band's bottom edge so the peaks clear the stats. */
const FINAL_SINK = 0.12;

const STOPS: [number, number][] = [
  [360, 318],
  [640, 340],
  [940, 300],
  [1260, 290],
];

/**
 * Layered ridgelines with the gold route threading four stops. Rises with the intro, rests at the
 * bottom of the hero, then drifts up and scales into the dark statement band as the page scrolls.
 */
export default function RouteHorizon({ active }: { active: boolean }) {
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const wrap = wrapRef.current;
    const hero = document.getElementById("lp-hero");
    const dark = document.getElementById("lp-dark");
    if (!active || !wrap || !hero || !dark) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const rest = () => {
      wrap.style.top = "";
      wrap.style.left = "";
      wrap.style.bottom = "";
      wrap.style.transform = "";
      wrap.style.transformOrigin = "";
    };

    let frame = 0;
    const update = () => {
      frame = 0;
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const baseW = Math.max(vw, vw < 640 ? 900 : 1400);
      const heroRect = hero.getBoundingClientRect();
      const darkRect = dark.getBoundingClientRect();
      const imgH = wrap.offsetHeight;

      const triggerPoint = -(heroRect.height * 0.3);
      const endPoint = heroRect.top - (darkRect.bottom - vh);
      const progress = clamp((heroRect.top - triggerPoint) / (endPoint - triggerPoint), 0, 1);
      if (progress <= 0) return rest();

      const t = smoothstep(smoothstep(progress));
      const startX = (vw - baseW) / 2;
      const startY = vh - imgH;
      const finalX = (vw - baseW * FINAL_SCALE) / 2;
      const finalY = darkRect.bottom - imgH * FINAL_SCALE * (1 - FINAL_SINK);

      const x = startX + (finalX - startX) * t;
      const y = startY + (finalY - startY) * t;
      const scale = 1 + (FINAL_SCALE - 1) * t;

      wrap.style.bottom = "auto";
      wrap.style.top = "0";
      wrap.style.left = "0";
      wrap.style.transformOrigin = "top left";
      wrap.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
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
      rest();
    };
  }, [active]);

  return (
    <div className="lp-horizon" ref={wrapRef} aria-hidden="true">
      <div className="lp-horizon-inner">
        <svg className="lp-horizon-svg" viewBox="0 0 1400 400" preserveAspectRatio="xMidYMax meet" focusable="false">
          <path
            className="lp-ridge lp-ridge--far"
            d="M0 400 L0 262 L90 228 L170 246 L262 196 L338 222 L420 170 L512 214 L590 188 L676 232 L760 178 L846 150 L930 196 L1012 172 L1100 214 L1186 186 L1270 224 L1340 204 L1400 220 L1400 400 Z"
          />
          <path
            className="lp-ridge lp-ridge--mid"
            d="M0 400 L0 300 L110 268 L214 292 L318 248 L404 276 L498 236 L600 280 L700 252 L792 290 L880 246 L968 270 L1060 232 L1160 276 L1250 254 L1330 284 L1400 268 L1400 400 Z"
          />
          <path
            className="lp-ridge lp-ridge--near"
            d="M0 400 L0 336 C 120 318, 210 350, 330 328 S 540 300, 660 324 S 880 352, 1000 326 S 1220 300, 1400 330 L1400 400 Z"
          />
          <path
            className="lp-horizon-route"
            d="M40 380 C 180 352, 250 312, 360 318 S 520 360, 640 340 S 820 290, 940 300 S 1140 340, 1260 290"
          />
          <circle className="lp-horizon-halo" cx={STOPS[3][0]} cy={STOPS[3][1]} r="26" />
          {STOPS.map(([cx, cy], i) => (
            <g key={i}>
              <circle className="lp-horizon-stop" cx={cx} cy={cy} r="14" />
              <text className="lp-horizon-num" x={cx} y={cy} dy="0.35em">
                {i + 1}
              </text>
            </g>
          ))}
        </svg>
      </div>
    </div>
  );
}

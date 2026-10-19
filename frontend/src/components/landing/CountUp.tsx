"use client";

import { useEffect, useRef, useState } from "react";

const DURATION = 2000;

/** Counts from 0 to `end` once, when 30% of it scrolls into view. Screen readers get the final value. */
export default function CountUp({ end, suffix = "", className }: { end: number; suffix?: string; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [value, setValue] = useState(0);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let frame = 0;

    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      frame = window.requestAnimationFrame(() => setValue(end));
      return () => window.cancelAnimationFrame(frame);
    }

    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        observer.disconnect();
        const start = performance.now();
        const step = (now: number) => {
          const p = Math.min((now - start) / DURATION, 1);
          setValue(Math.round((1 - Math.pow(1 - p, 3)) * end));
          if (p < 1) frame = window.requestAnimationFrame(step);
        };
        frame = window.requestAnimationFrame(step);
      },
      { threshold: 0.3 },
    );
    observer.observe(el);
    return () => {
      observer.disconnect();
      window.cancelAnimationFrame(frame);
    };
  }, [end]);

  return (
    <>
      <span ref={ref} className={className} aria-hidden="true">
        {value}
        {suffix}
      </span>
      <span className="sr-only">
        {end}
        {suffix}
      </span>
    </>
  );
}

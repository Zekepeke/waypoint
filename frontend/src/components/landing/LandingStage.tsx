"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import Browse from "@/components/landing/Browse";
import ClosingCta from "@/components/landing/ClosingCta";
import { type StyleFilter, type TripFilters } from "@/components/landing/filters";
import GroupTrips from "@/components/landing/GroupTrips";
import Hero from "@/components/landing/Hero";
import HowItWorks from "@/components/landing/HowItWorks";
import {
  CHAR_INTERVAL,
  DONE_AT,
  INTRO_WORD,
  LIFT_AT,
  REVEAL_AT,
  TYPE_START,
  type IntroPhase,
} from "@/components/landing/intro";
import Preloader from "@/components/landing/Preloader";
import RouteHorizon from "@/components/landing/RouteHorizon";
import StatementBand from "@/components/landing/StatementBand";
import TripGallery from "@/components/landing/TripGallery";

/** Owns the intro timeline and the trip filters shared by the hero search and the trip grid. */
export default function LandingStage() {
  const [phase, setPhase] = useState<IntroPhase>("intro");
  const [typed, setTyped] = useState(0);
  const [cursor, setCursor] = useState(true);
  const timers = useRef<number[]>([]);

  const [filters, setFilters] = useState<TripFilters>({ region: "all", style: "all", duration: "all" });
  const setRegion = useCallback((region: string) => setFilters((f) => ({ ...f, region })), []);
  const setStyle = useCallback((style: StyleFilter) => setFilters((f) => ({ ...f, style })), []);
  const setDuration = useCallback((duration: string) => setFilters((f) => ({ ...f, duration })), []);
  const clearFilters = useCallback(() => setFilters({ region: "all", style: "all", duration: "all" }), []);

  const finish = useCallback(() => {
    timers.current.forEach(window.clearTimeout);
    timers.current = [];
    setTyped(INTRO_WORD.length);
    setCursor(false);
    setPhase("done");
    if (document.documentElement.dataset.wpIntro === "play") document.documentElement.dataset.wpIntro = "done";
  }, []);

  useEffect(() => {
    const at = (ms: number, fn: () => void) => timers.current.push(window.setTimeout(fn, ms));

    if (document.documentElement.dataset.wpIntro !== "play") {
      at(0, () => setPhase("done"));
    } else {
      for (let i = 0; i < INTRO_WORD.length; i++) at(TYPE_START + i * CHAR_INTERVAL, () => setTyped(i + 1));
      at(LIFT_AT - 150, () => setCursor(false));
      at(LIFT_AT, () => setPhase("lifting"));
      at(REVEAL_AT, () => setPhase("revealed"));
      at(DONE_AT, finish);
    }

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && document.documentElement.dataset.wpIntro === "play") finish();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      timers.current.forEach(window.clearTimeout);
      timers.current = [];
      window.removeEventListener("keydown", onKey);
    };
  }, [finish]);

  return (
    <div className="lp-stage" data-phase={phase}>
      <Preloader phase={phase} typed={typed} cursor={cursor} onSkip={finish} />
      <main>
        <Hero filters={filters} setRegion={setRegion} setStyle={setStyle} setDuration={setDuration}>
          <RouteHorizon active={phase === "done"} />
        </Hero>
        <StatementBand />
        <TripGallery />
        <Browse filters={filters} setStyle={setStyle} clearFilters={clearFilters} />
        <HowItWorks />
        <GroupTrips />
        <ClosingCta />
      </main>
    </div>
  );
}

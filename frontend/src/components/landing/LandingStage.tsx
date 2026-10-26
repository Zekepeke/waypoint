"use client";

import { useCallback, useState } from "react";

import ClosingCta from "@/components/landing/ClosingCta";
import CrewScene from "@/components/landing/CrewScene";
import { type StyleFilter, type TripFilters } from "@/components/landing/filters";
import Hero from "@/components/landing/Hero";
import { LAND_REVEAL } from "@/components/landing/landGeometry";
import Landscape from "@/components/landing/Landscape";
import PlannerTour from "@/components/landing/PlannerTour";
import TripShelf from "@/components/landing/TripShelf";

/** How much of the viewport the ridges fill in each scene, so scene layouts keep their content above them. */
const LAND_VARS = Object.fromEntries(
  Object.entries(LAND_REVEAL).map(([scene, reveal]) => [`--lp-land-${scene}`, `${reveal * 100}vh`]),
) as React.CSSProperties;

/** Owns the trip filters shared by the hero search and the trip shelf. */
export default function LandingStage() {
  const [filters, setFilters] = useState<TripFilters>({ region: "all", style: "all", duration: "all" });
  const setRegion = useCallback((region: string) => setFilters((f) => ({ ...f, region })), []);
  const setStyle = useCallback((style: StyleFilter) => setFilters((f) => ({ ...f, style })), []);
  const setDuration = useCallback((duration: string) => setFilters((f) => ({ ...f, duration })), []);
  const clearFilters = useCallback(() => setFilters({ region: "all", style: "all", duration: "all" }), []);

  return (
    <div className="lp-stage" style={LAND_VARS}>
      <main>
        <Hero filters={filters} setRegion={setRegion} setStyle={setStyle} setDuration={setDuration}>
          <Landscape />
        </Hero>
        <TripShelf filters={filters} setStyle={setStyle} clearFilters={clearFilters} />
        <PlannerTour />
        <CrewScene />
        <ClosingCta />
      </main>
    </div>
  );
}

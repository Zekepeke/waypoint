"use client";

import { useCallback, useState } from "react";

import Browse from "@/components/landing/Browse";
import ClosingCta from "@/components/landing/ClosingCta";
import { type StyleFilter, type TripFilters } from "@/components/landing/filters";
import GroupTrips from "@/components/landing/GroupTrips";
import Hero from "@/components/landing/Hero";
import HowItWorks from "@/components/landing/HowItWorks";
import RouteHorizon from "@/components/landing/RouteHorizon";
import StatementBand from "@/components/landing/StatementBand";
import TripGallery from "@/components/landing/TripGallery";

/** Owns the trip filters shared by the hero search and the trip grid. */
export default function LandingStage() {
  const [filters, setFilters] = useState<TripFilters>({ region: "all", style: "all", duration: "all" });
  const setRegion = useCallback((region: string) => setFilters((f) => ({ ...f, region })), []);
  const setStyle = useCallback((style: StyleFilter) => setFilters((f) => ({ ...f, style })), []);
  const setDuration = useCallback((duration: string) => setFilters((f) => ({ ...f, duration })), []);
  const clearFilters = useCallback(() => setFilters({ region: "all", style: "all", duration: "all" }), []);

  return (
    <div className="lp-stage">
      <main>
        <Hero filters={filters} setRegion={setRegion} setStyle={setStyle} setDuration={setDuration}>
          <RouteHorizon />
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

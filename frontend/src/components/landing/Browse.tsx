"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import Dropdown, { type DropdownOption } from "@/components/Dropdown";
import TripCard from "@/components/landing/TripCard";
import { durationBucket, premadeTrips, type TripStyle } from "@/lib/premadeTrips";

type StyleFilter = TripStyle | "all";

const REGIONS: DropdownOption[] = [
  { value: "all", label: "Everywhere" },
  { value: "europe", label: "Europe" },
  { value: "asia", label: "Asia" },
  { value: "north-america", label: "North America" },
];

const STYLES: { value: StyleFilter; label: string; chip: string }[] = [
  { value: "all", label: "All styles", chip: "All trips" },
  { value: "city", label: "City breaks", chip: "City breaks" },
  { value: "road", label: "Road trips", chip: "Road trips" },
  { value: "outdoors", label: "Outdoors", chip: "Outdoors" },
  { value: "food", label: "Food", chip: "Food" },
];

const DURATIONS: DropdownOption[] = [
  { value: "all", label: "Any length" },
  { value: "weekend", label: "Weekend", meta: "2-3 days" },
  { value: "short", label: "Short trip", meta: "4-5 days" },
  { value: "week", label: "One week", meta: "6-8 days" },
  { value: "extended", label: "Extended", meta: "9+ days" },
];

const CHECK = (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M20 6L9 17l-5-5" />
  </svg>
);

export default function Browse() {
  const router = useRouter();
  const [region, setRegion] = useState("all");
  const [style, setStyle] = useState<StyleFilter>("all");
  const [duration, setDuration] = useState("all");

  const trips = premadeTrips.filter(
    (t) =>
      (region === "all" || t.region === region) &&
      (style === "all" || t.style === style) &&
      (duration === "all" || durationBucket(t.days) === duration),
  );

  function getCreateTripUrl(): string {
    const params = new URLSearchParams();
    if (region && region !== "all") {
      params.set("region", region);
      const regionNames: Record<string, string> = {
        europe: "Europe",
        asia: "Asia",
        "north-america": "North America",
      };
      params.set("destination", regionNames[region] ?? region);
    }
    if (style && style !== "all") {
      params.set("style", style);
      if (style === "road") {
        params.set("tripType", "road_trip");
      }
    }
    if (duration && duration !== "all") {
      params.set("duration", duration);
    }
    const qs = params.toString();
    return qs ? `/trips/create?${qs}` : "/trips/create";
  }

  function handleFind(e: React.FormEvent) {
    e.preventDefault();
    router.push(getCreateTripUrl());
  }

  return (
    <>
      <section className="lp-hero">
        <div className="wp-container lp-hero-inner">
          <h1 className="wp-display lp-hero-title">
            Trip planning, <span className="wp-emphasis">minus the spreadsheet.</span>
          </h1>
          <p className="wp-body-lg lp-muted lp-hero-sub">
            Skip forty hours of research. Describe where you want to go and Waypoint builds an editable day-by-day itinerary from real places, with routes, stops, and a plan your whole crew can shape.
          </p>

          <form className="wp-search lp-search" onSubmit={handleFind} aria-label="Find a trip">
            <Dropdown variant="search" label="Destination" options={REGIONS} value={region} onChange={setRegion} />
            <Dropdown
              variant="search"
              label="Travel style"
              options={STYLES.map((s) => ({ value: s.value, label: s.label }))}
              value={style}
              onChange={(v) => setStyle(v as StyleFilter)}
            />
            <Dropdown variant="search" label="Duration" options={DURATIONS} value={duration} onChange={setDuration} />
            <Link className="wp-button wp-button--primary wp-button--lg wp-search-submit" href={getCreateTripUrl()}>
              Find
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M5 12h14M13 6l6 6-6 6" />
              </svg>
            </Link>
          </form>

          <ul className="lp-trust">
            <li>{CHECK}Real places from OpenStreetMap &amp; Wikipedia</li>
            <li>{CHECK}City breaks and multi-stop road trips</li>
            <li>{CHECK}Edit everything, invite your crew</li>
          </ul>
        </div>
      </section>

      <section className="wp-section" id="trips">
        <div className="wp-container">
          <div className="lp-trips-head">
            <div className="lp-head-stack">
              <span className="wp-eyebrow">Premade trips</span>
              <h2 className="wp-h2">
                Start from someone else&apos;s <span className="wp-emphasis">good idea</span>
              </h2>
              <p className="wp-body lp-muted lp-trips-sub">
                Every trip includes a day-by-day schedule, mapped stops, and suggestions you can swap. Browse without an account.
              </p>
            </div>
            <div className="lp-filters" role="group" aria-label="Filter trips by style">
              {STYLES.map((s) => (
                <button
                  key={s.value}
                  type="button"
                  className="wp-chip"
                  aria-pressed={style === s.value}
                  onClick={() => setStyle(s.value)}
                >
                  {s.chip}
                </button>
              ))}
            </div>
          </div>

          {trips.length > 0 ? (
            <div className="lp-grid">
              {trips.map((t) => (
                <TripCard key={t.id} trip={t} />
              ))}
            </div>
          ) : (
            <div className="wp-state">
              <h3 className="wp-h3">No trips match those filters</h3>
              <p className="wp-body-sm lp-muted">Try a different destination, style, or length.</p>
              <button
                type="button"
                className="wp-button wp-button--secondary lp-state-action"
                onClick={() => {
                  setRegion("all");
                  setStyle("all");
                  setDuration("all");
                }}
              >
                Clear filters
              </button>
            </div>
          )}
        </div>
      </section>
    </>
  );
}

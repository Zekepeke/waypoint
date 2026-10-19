"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

import Dropdown from "@/components/Dropdown";
import {
  DURATIONS,
  REGIONS,
  STYLES,
  createTripUrl,
  type StyleFilter,
  type TripFilters,
} from "@/components/landing/filters";
import { tripPhotos } from "@/lib/tripPhotos";

const CHECK = (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M20 6L9 17l-5-5" />
  </svg>
);

interface HeroProps {
  filters: TripFilters;
  setRegion: (v: string) => void;
  setStyle: (v: StyleFilter) => void;
  setDuration: (v: string) => void;
  /** The route horizon, which lives in the hero so reduced-motion users get it as a static footer. */
  children?: ReactNode;
}

export default function Hero({ filters, setRegion, setStyle, setDuration, children }: HeroProps) {
  const router = useRouter();
  const href = createTripUrl(filters);
  const backdrop = tripPhotos.smokies;

  function handleFind(e: React.FormEvent) {
    e.preventDefault();
    router.push(href);
  }

  return (
    <section className="lp-hero" id="lp-hero" aria-labelledby="lp-hero-title">
      <div className="lp-hero-backdrop" aria-hidden="true">
        <Image src={backdrop.src} alt="" fill preload sizes="100vw" className="lp-hero-photo" />
        <div className="wp-hero-wash lp-hero-wash" />
      </div>

      <div className="lp-hero-type lp-reveal">
        <div className="lp-hero-top">
          <p className="lp-hero-kicker" aria-hidden="true">Trip planning,</p>
          <p className="lp-hero-sub lp-hero-sub--desktop">
            Describe where you want to go.
            <br />
            Get an editable day-by-day plan from real places.
          </p>
        </div>
        <div className="lp-hero-headline-wrap">
          <h1 className="lp-hero-headline" id="lp-hero-title">
            <span className="sr-only">Trip planning, </span>
            minus the <span className="wp-emphasis">spreadsheet.</span>
          </h1>
        </div>
        <p className="lp-hero-sub lp-hero-sub--mobile">
          Describe a trip. Get an editable,
          <br />
          day-by-day itinerary from real places.
        </p>
      </div>

      <div className="lp-hero-actions lp-reveal">
        <form className="wp-search lp-search" onSubmit={handleFind} aria-label="Find a trip">
          <Dropdown variant="search" label="Destination" options={REGIONS} value={filters.region} onChange={setRegion} />
          <Dropdown
            variant="search"
            label="Travel style"
            options={STYLES.map((s) => ({ value: s.value, label: s.label }))}
            value={filters.style}
            onChange={(v) => setStyle(v as StyleFilter)}
          />
          <Dropdown variant="search" label="Duration" options={DURATIONS} value={filters.duration} onChange={setDuration} />
          <Link className="wp-button wp-button--primary wp-button--lg wp-search-submit" href={href}>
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

      {children}
    </section>
  );
}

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
import ThemeSwitch from "@/components/landing/ThemeSwitch";
import { routes } from "@/lib/routes";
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
  /** The landscape, which lives in the hero so reduced-motion users get it as a static footer. */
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
        <Image src={backdrop.src} alt="" fill loading="eager" fetchPriority="high" sizes="100vw" className="lp-hero-photo" />
        <div className="wp-hero-wash lp-hero-wash" />
      </div>

      <div className="lp-hero-type">
        <div className="lp-hero-top">
          <p className="lp-hero-kicker" aria-hidden="true">Trip planning,</p>
          <ThemeSwitch />
        </div>
        <div className="lp-hero-headline-wrap">
          <h1 className="lp-hero-headline" id="lp-hero-title">
            <span className="sr-only">Trip planning, </span>
            minus the <span className="wp-emphasis">spreadsheet.</span>
          </h1>
        </div>
      </div>

      <div className="lp-hero-actions">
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

        <Link className="wp-button wp-button--secondary wp-button--sm lp-example-link" href={routes.exampleTrip}>
          See an example trip
        </Link>

        <ul className="lp-trust">
          <li>{CHECK}Itineraries built around real places</li>
          <li>{CHECK}Getaways and multi-stop road trips</li>
          <li>{CHECK}Plan together, relive it together</li>
        </ul>
      </div>

      {children}
    </section>
  );
}

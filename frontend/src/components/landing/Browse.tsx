import { STYLES, type StyleFilter, type TripFilters } from "@/components/landing/filters";
import TripCard from "@/components/landing/TripCard";
import { durationBucket, premadeTrips } from "@/lib/premadeTrips";
import { tripPhotos } from "@/lib/tripPhotos";

interface BrowseProps {
  filters: TripFilters;
  setStyle: (v: StyleFilter) => void;
  clearFilters: () => void;
}

const credits = premadeTrips.map((t) => tripPhotos[t.id]).filter((p) => p !== undefined);

export default function Browse({ filters, setStyle, clearFilters }: BrowseProps) {
  const { region, style, duration } = filters;
  const trips = premadeTrips.filter(
    (t) =>
      (region === "all" || t.region === region) &&
      (style === "all" || t.style === style) &&
      (duration === "all" || durationBucket(t.days) === duration),
  );

  return (
    <section className="lp-section lp-browse" id="trips" aria-labelledby="lp-trips-title">
      <div className="wp-container">
        <div className="lp-trips-head">
          <div className="lp-head-stack">
            <span className="wp-eyebrow">Premade trips</span>
            <h2 className="lp-title" id="lp-trips-title">
              Start from someone else&apos;s <span className="wp-emphasis">good idea</span>
            </h2>
            <p className="wp-body-lg lp-muted lp-trips-sub">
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
            <button type="button" className="wp-button wp-button--secondary lp-state-action" onClick={clearFilters}>
              Clear filters
            </button>
          </div>
        )}

        <p className="wp-caption lp-credits">
          Photos from Wikimedia Commons:{" "}
          {credits.map((p, i) => (
            <span key={p.src}>
              <a href={p.source} target="_blank" rel="noopener noreferrer">
                {p.credit}
              </a>{" "}
              ({p.license}){i < credits.length - 1 ? ", " : "."}
            </span>
          ))}
        </p>
      </div>
    </section>
  );
}

import CountUp from "@/components/landing/CountUp";
import { premadeTrips, STYLE_LABELS } from "@/lib/premadeTrips";

// Every number is derived from the trip data on this page, so it stays true as trips are added.
const STATS = [
  { end: premadeTrips.length, label: "Premade trips to start from" },
  { end: premadeTrips.reduce((sum, t) => sum + t.stops, 0), label: "Mapped stops across them" },
  { end: Object.keys(STYLE_LABELS).length, label: "Travel styles, food to road" },
];

/** Sticky ink band: the statement and stats hold while the gallery slides up over them. */
export default function StatementBand() {
  return (
    <div className="lp-dark-outer">
      <div className="lp-dark-spacer" aria-hidden="true" />
      <section className="lp-dark" id="lp-dark" data-nav-dark aria-labelledby="lp-dark-title">
        <div className="lp-dark-content">
          <div className="lp-statement-wrap">
            <span className="lp-eyebrow-inverse">Why Waypoint</span>
            <h2 className="lp-statement" id="lp-dark-title">
              Every stop we suggest is a real place,
              <br className="lp-break" /> mapped, timed, and weighed against
              <br className="lp-break" /> the way you like to travel. Then the
              <br className="lp-break" /> plan is <span className="lp-emphasis-inverse">yours to bend.</span>
            </h2>
          </div>
          <dl className="lp-stats">
            {STATS.map((s) => (
              <div className="lp-stat" key={s.label}>
                <dt className="lp-stat-label">{s.label}</dt>
                <dd className="lp-stat-value">
                  <CountUp end={s.end} className="lp-stat-num" />
                </dd>
              </div>
            ))}
          </dl>
        </div>
      </section>
    </div>
  );
}

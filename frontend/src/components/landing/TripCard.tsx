import Link from "next/link";
import { routes } from "@/lib/routes";
import { STYLE_LABELS, type PremadeTrip } from "@/lib/premadeTrips";

export default function TripCard({ trip }: { trip: PremadeTrip }) {
  const n = (trip.route.match(/-?\d+(\.\d+)?/g) ?? []).map(Number);
  const dots: [number, number][] = [
    [n[0], n[1]],
    [n[6], n[7]],
    [n[n.length - 2], n[n.length - 1]],
  ];

  return (
    <Link className="wp-card lp-trip-card" href={routes.tripPreview(trip.id)}>
      {/* Placeholder art until real photos exist. */}
      <div className={`wp-card-image lp-art lp-art--${trip.tone}`}>
        <span className="wp-badge">{trip.place}</span>
        <svg viewBox="0 0 300 200" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          {/* Inset so the route clears the badge and chips under center-crop. */}
          <g transform="translate(60 25) scale(0.7)">
            <path className="lp-route" d={trip.route} />
            {dots.map(([cx, cy], i) => (
              <circle key={i} className="lp-dot" cx={cx} cy={cy} r="7" />
            ))}
          </g>
        </svg>
        <span className="wp-card-chip wp-card-chip--start">★ {trip.rating.toFixed(2)} ({trip.reviews})</span>
        <span className="wp-card-chip wp-card-chip--end">{trip.days} days</span>
      </div>
      <div className="wp-card-body lp-trip-body">
        <h3 className="wp-h3">{trip.title}</h3>
        <p className="wp-body-sm lp-muted">{trip.blurb}</p>
        <div className="lp-card-foot">
          <span className="wp-meta">{STYLE_LABELS[trip.style]} · {trip.stops} stops · {"$".repeat(trip.price)}</span>
          <span className="wp-button wp-button--ghost wp-button--sm">View trip</span>
        </div>
      </div>
    </Link>
  );
}

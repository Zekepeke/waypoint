import Image from "next/image";
import Link from "next/link";

import { routes } from "@/lib/routes";
import { STYLE_LABELS, type PremadeTrip } from "@/lib/premadeTrips";
import { tripPhotos } from "@/lib/tripPhotos";

export default function TripCard({ trip }: { trip: PremadeTrip }) {
  const photo = tripPhotos[trip.id];

  return (
    <Link className="wp-card lp-trip-card" href={routes.tripPreview(trip.id)}>
      <div className="wp-card-image lp-trip-image">
        {photo ? (
          <Image src={photo.src} alt={photo.alt} fill sizes="(max-width: 767px) 100vw, (max-width: 1023px) 50vw, 33vw" />
        ) : (
          <div className="wp-image-fallback" />
        )}
        <span className="wp-badge">{trip.place}</span>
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

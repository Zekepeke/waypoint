import Image from "next/image";
import Link from "next/link";

import { premadeTrips } from "@/lib/premadeTrips";
import { routes } from "@/lib/routes";
import { tripPhotos } from "@/lib/tripPhotos";

const FEATURED = ["lisbon", "pch", "smokies", "tokyo", "route66"];
const featured = FEATURED.map((id) => premadeTrips.find((t) => t.id === id)).filter((t) => t !== undefined);

const TICKER = Array.from({ length: 8 }, () => "Waypoint.").join("   ");

/** Slides up over the statement band. Tiles expand on hover or keyboard focus; a 2-column grid below 1024px. */
export default function TripGallery() {
  return (
    <section className="lp-gallery" id="lp-gallery" data-nav-dark aria-labelledby="lp-gallery-title">
      <div className="lp-ticker" aria-hidden="true">
        <div className="lp-ticker-track">
          <span>{TICKER}</span>
          <span>{TICKER}</span>
        </div>
      </div>

      <div className="lp-gallery-content">
        <div className="lp-gallery-head">
          <span className="lp-eyebrow-inverse">Featured trips</span>
          <h2 className="lp-gallery-title" id="lp-gallery-title">
            Five trips, <span className="lp-emphasis-inverse">ready to steal.</span>
          </h2>
        </div>

        <ul className="lp-gallery-row">
          {featured.map((trip) => {
            const photo = tripPhotos[trip.id];
            return (
              <li className="lp-tile" key={trip.id}>
                <Link className="lp-tile-link" href={routes.tripPreview(trip.id)}>
                  <Image
                    src={photo.src}
                    alt={photo.alt}
                    fill
                    sizes="(max-width: 1023px) 50vw, 60vw"
                    className="lp-tile-img"
                  />
                  <span className="lp-tile-place">{trip.place}</span>
                  <span className="lp-tile-caption">
                    <span className="lp-tile-title">{trip.title}</span>
                    <span className="lp-tile-meta">
                      {trip.days} days · {trip.stops} stops
                    </span>
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}

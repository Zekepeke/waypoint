"use client";

/* eslint-disable @next/next/no-img-element */

import { useEffect, useRef, useState, type MouseEvent } from "react";
import { fetchPlacePhoto, peekPlacePhoto, type PlacePhoto } from "@/lib/api";
import { lookupKnownAirportOrCityCoords, geocodeViaBackend } from "@/lib/cityCoords";

const MAPBOX_TOKEN = process.env.NEXT_PUBLIC_MAPBOX_TOKEN || "";

/** A Mapbox map of the exact spot with a pin: accurate for any place, used when there's no photo. */
function staticMapUrl(lat: number, lng: number): string | null {
  if (!MAPBOX_TOKEN) return null;
  const at = `${lng.toFixed(5)},${lat.toFixed(5)}`;
  return (
    `https://api.mapbox.com/styles/v1/mapbox/streets-v12/static/pin-s+c6923b(${at})/${at},15.5,0/320x240@2x` +
    `?access_token=${encodeURIComponent(MAPBOX_TOKEN)}&attribution=false&logo=false`
  );
}

function isWikimedia(url: string): boolean {
  return /(^|\.)wikimedia\.org\//.test(url.replace(/^https?:\/\//, ""));
}

export interface PlaceImageProps {
  name: string;
  lat?: number | null;
  lng?: number | null;
  /** An image the place already has (Wikipedia/Wikidata); tried first. */
  imageUrl?: string | null;
  /** Sizing and rounding for the frame, e.g. "w-28 h-24 rounded-lg". */
  className?: string;
  imgClassName?: string;
  /** Show the photo credit its license requires (on by default; off only for thumbnails too small to read,
   * whose place shows the credit in its detail view). */
  showCredit?: boolean;
  /** Where the credit sits, so it stays clear of text laid over the image. */
  creditPosition?: "bottom-right" | "top-left";
  /** One of the first images on screen: fetched at once and ahead of others. The rest load as they near the
   * viewport, so a plan's dozens of cards don't compete with the few the traveler is looking at. */
  priority?: boolean;
  /** What the trip already stored for this place: its id (so a photo found now is stored too), the credit of a
   * stored photo, and whether one was looked for (none found: the map shows at once, with no lookup). */
  stored?: {
    placeId?: string | null;
    imageCredit?: string | null;
    imageCreditUrl?: string | null;
    photoChecked?: boolean;
  };
}

type Shown = { url: string; credit: string | null; creditUrl: string | null };

/**
 * Every place gets an accurate image: its own Wikipedia image, else a real photo of it found by the backend
 * (Wikimedia Commons, else a Mapillary street-level photo facing it), else a map of the exact spot. An image
 * that fails to load falls through to the next. The photo is looked up once the card is on (or near) the screen,
 * through a batched queue that never crowds out other requests (pages also prefetch their plan's photos with
 * prefetchPlacePhotos), and one already found shows on the first render, so
 * these load like Wikipedia images do; while it's being looked up the frame shows a quiet placeholder rather than
 * spending a map load.
 */
export default function PlaceImage({
  name,
  lat,
  lng,
  imageUrl,
  className = "",
  imgClassName = "",
  showCredit = true,
  creditPosition = "bottom-right",
  priority = false,
  stored,
}: PlaceImageProps) {
  // If coordinates are not passed directly (e.g. for a trip destination), resolve them from known hubs or backend geocoder
  const [resolvedCoords, setResolvedCoords] = useState<{ lat: number; lng: number } | null>(() => {
    if (lat != null && lng != null && Number.isFinite(lat) && Number.isFinite(lng)) {
      return { lat, lng };
    }
    return lookupKnownAirportOrCityCoords(name);
  });

  // Coordinates passed in later win over the resolved ones (adjusting state while rendering, not in an effect).
  if (
    lat != null && lng != null && Number.isFinite(lat) && Number.isFinite(lng) &&
    (resolvedCoords?.lat !== lat || resolvedCoords?.lng !== lng)
  ) {
    setResolvedCoords({ lat, lng });
  }

  const effectiveLat = lat ?? resolvedCoords?.lat;
  const effectiveLng = lng ?? resolvedCoords?.lng;
  const hasCoords =
    effectiveLat != null &&
    effectiveLng != null &&
    Number.isFinite(effectiveLat) &&
    Number.isFinite(effectiveLng);

  // The primary name of the place (e.g. "Barcelona" from "Barcelona, Spain") for photo lookup
  const lookupName = name.split(",")[0].trim() || name;

  // undefined: not looked up yet. A photo another card (or the page's prefetch) already found shows at once.
  const [found, setFound] = useState<PlacePhoto | null | undefined>(() =>
    stored?.photoChecked
      ? null
      : hasCoords
        ? peekPlacePhoto(lookupName, effectiveLat as number, effectiveLng as number)
        : undefined
  );
  const [broken, setBroken] = useState<ReadonlySet<string>>(() => new Set());
  const ownImage = imageUrl && !broken.has(imageUrl) ? imageUrl : null;
  // Only cards on screen (or about to be) ask for their photo: a list of hundreds mounts all at once.
  const frameRef = useRef<HTMLDivElement | null>(null);
  const [near, setNear] = useState(() => typeof IntersectionObserver === "undefined");

  useEffect(() => {
    const frame = frameRef.current;
    if (near || !frame) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setNear(true);
          observer.disconnect();
        }
      },
      { rootMargin: "600px" }
    );
    observer.observe(frame);
    return () => observer.disconnect();
  }, [near]);

  // Geocode destination if coords are missing and card is in/near viewport
  useEffect(() => {
    if (resolvedCoords || ownImage || !name || !near) return;
    let cancelled = false;
    geocodeViaBackend(name).then((coords) => {
      if (!cancelled && coords) {
        setResolvedCoords(coords);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [resolvedCoords, ownImage, name, near]);

  useEffect(() => {
    if (ownImage || !hasCoords || found !== undefined || !near) return;
    let cancelled = false;
    fetchPlacePhoto(
      lookupName,
      effectiveLat as number,
      effectiveLng as number,
      "visible",
      stored?.placeId ?? null
    ).then((photo) => {
      if (!cancelled) setFound(photo);
    });
    return () => {
      cancelled = true;
    };
  }, [ownImage, hasCoords, found, near, lookupName, effectiveLat, effectiveLng, stored?.placeId]);

  const mapUrl = hasCoords ? staticMapUrl(effectiveLat as number, effectiveLng as number) : null;
  let shown: Shown | null = null;
  if (ownImage) {
    shown = {
      url: ownImage,
      credit: stored?.imageCredit ?? (isWikimedia(ownImage) ? "Wikimedia Commons" : null),
      creditUrl: stored?.imageCreditUrl ?? null,
    };
  } else if (found?.imageUrl && !broken.has(found.imageUrl)) {
    shown = { url: found.imageUrl, credit: found.credit, creditUrl: found.creditUrl };
  } else if (found !== undefined || !hasCoords) {
    shown = mapUrl && !broken.has(mapUrl) ? { url: mapUrl, credit: "© Mapbox © OpenStreetMap", creditUrl: "https://www.mapbox.com/about/maps/" } : null;
  }
  const lookingUp = !shown && (hasCoords || !resolvedCoords) && found === undefined;

  // A stored Mapillary photo's link is signed and expires after a while: when it stops loading, look the place
  // up once more for a fresh link (the backend stores it over the old one) instead of settling for the map.
  const [refreshed, setRefreshed] = useState(false);

  function onError(url: string) {
    setBroken((prev) => new Set(prev).add(url));
    if (!refreshed && hasCoords && url === ownImage && stored?.imageCredit?.includes("Mapillary")) {
      setRefreshed(true);
      void fetchPlacePhoto(
        lookupName,
        effectiveLat as number,
        effectiveLng as number,
        "visible",
        stored?.placeId ?? null
      ).then(setFound);
    }
  }

  function stop(event: MouseEvent) {
    event.stopPropagation(); // the credit link shouldn't also open the card
  }

  return (
    <div ref={frameRef} className={`relative overflow-hidden bg-surface ${className}`}>
      {shown ? (
        <>
          <img
            key={shown.url}
            src={shown.url}
            alt={name}
            loading={priority ? "eager" : "lazy"}
            fetchPriority={priority ? "high" : "auto"}
            decoding="async"
            onError={() => onError(shown.url)}
            className={`w-full h-full object-cover ${imgClassName}`}
          />
          {showCredit && shown.credit && (
            <span
              className={`absolute max-w-full truncate bg-black/45 px-1 py-px text-[8px] leading-tight text-white/90 ${
                creditPosition === "top-left" ? "top-0 left-0 rounded-br" : "bottom-0 right-0 rounded-tl"
              }`}
            >
              {shown.creditUrl ? (
                <a href={shown.creditUrl} target="_blank" rel="noopener noreferrer" onClick={stop} className="hover:underline">
                  {shown.credit}
                </a>
              ) : (
                shown.credit
              )}
            </span>
          )}
        </>
      ) : lookingUp ? (
        <div className="w-full h-full animate-pulse bg-border/40" aria-label={`Loading a photo of ${name}`} />
      ) : (
        <div className="w-full h-full flex items-center justify-center text-muted" aria-label={name}>
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor">
            <path d="M4 20V8l8-4 8 4v12M9 20v-6h6v6" />
          </svg>
        </div>
      )}
    </div>
  );
}

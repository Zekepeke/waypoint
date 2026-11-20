/**
 * Getting photos ready for a trip's shared album: checked (a JPEG, PNG or WebP, by its first bytes; at most 20 MB to
 * start), shrunk and compressed in the browser (lib/tripPhoto.ts, with the album's larger limits), and their day and
 * place filled in from what the photo says about itself (lib/photoExif.ts) when it can be. The backend checks each
 * again (backend/app/services/trip_album.py: at most 900 KB and 2400 px).
 */
import { fetchAlbumImage, type AlbumPhoto, type JournalEntry, type PlanDay, type PlanStop, type TripResponse } from "@/lib/api";
import type { TripLocation } from "@/components/planning/types";
import { readPhotoMetadata } from "@/lib/photoExif";
import { prepareTripPhoto, type PreparedPhoto } from "@/lib/tripPhoto";

export const ALBUM_LIMITS = { maxSide: 2000, targetBytes: 700 * 1024, minSide: 100 };

// Thumbnails and photos fetched once per visit (with the member's token), as object URLs.
const imageCache = new Map<string, Promise<string>>();

export function albumImage(tripId: string, photoId: string, size: "thumb" | "full" = "thumb"): Promise<string> {
  const key = `${tripId}/${photoId}/${size}`;
  let found = imageCache.get(key);
  if (!found) {
    found = fetchAlbumImage(tripId, photoId, size).then((blob) => URL.createObjectURL(blob));
    found.catch(() => imageCache.delete(key)); // tried again next time
    imageCache.set(key, found);
  }
  return found;
}

/** The uploaded album photos that belong to a specific itinerary location. */
export function photosForLocation(photos: AlbumPhoto[] | undefined, loc: TripLocation | null | undefined): AlbumPhoto[] {
  if (!photos || photos.length === 0 || !loc) return [];
  const normName = loc.name.trim().toLowerCase();
  return photos.filter((p) => {
    if (p.location?.placeId && loc.placeId && p.location.placeId === loc.placeId) return true;
    if (p.location?.name && p.location.name.trim().toLowerCase() === normName) {
      if (p.day != null && loc.dayNumber != null) {
        return p.day === loc.dayNumber;
      }
      return true;
    }
    return false;
  });
}

/** The journal entries that belong to a specific itinerary location. */
export function entriesForLocation(entries: JournalEntry[] | undefined, loc: TripLocation | null | undefined): JournalEntry[] {
  if (!entries || entries.length === 0 || !loc) return [];
  const normName = loc.name.trim().toLowerCase();
  return entries.filter((e) => {
    if (e.location?.placeId && loc.placeId && e.location.placeId === loc.placeId) return true;
    if (e.location?.name && e.location.name.trim().toLowerCase() === normName) {
      if (e.day != null && loc.dayNumber != null) {
        return e.day === loc.dayNumber;
      }
      return true;
    }
    return false;
  });
}

/** A place a photo can be tagged with: one of the trip's places or stops, or a name the traveler typed. */
export interface AlbumPlace {
  key: string;
  name: string;
  placeId?: string | null;
  lat?: number | null;
  lng?: number | null;
  /** The day it's planned on (places), for grouping the choices: its first, when it's on more than one. */
  day?: number | null;
  /** Every day it's planned on (a place visited twice is on both). Empty for destinations. */
  days?: number[];
  /** Where it comes in each of those days' plans (0 = the day's first activity), by day. */
  order?: Record<number, number>;
}

/** Where a place comes in a day's plan; places not planned that day (destinations) come after all of them. */
export function orderOn(place: AlbumPlace | undefined, day: number | null): number {
  return day != null && place?.order?.[day] != null ? place.order[day] : Number.MAX_SAFE_INTEGER;
}

/** Whether a place can be picked for a photo or entry about `day` (null: any day): planned that day, or a
 * destination (on every day). */
export function onDay(place: AlbumPlace, day: number | null): boolean {
  return day == null || place.day == null || (place.days ?? [place.day]).includes(day);
}

/** A photo ready to upload, with what it says about itself. */
export interface PreparedAlbumPhoto extends PreparedPhoto {
  takenAt: string | null;
  gps: { lat: number; lng: number } | null;
}

export async function prepareAlbumPhoto(file: File): Promise<PreparedAlbumPhoto> {
  // Read first: compressing drops the metadata (and with it the GPS, which so never leaves the browser).
  const meta = await readPhotoMetadata(file);
  const prepared = await prepareTripPhoto(file, ALBUM_LIMITS);
  return { ...prepared, takenAt: meta.takenAt, gps: meta.location };
}

/** Days from the trip's first (1) to a date (YYYY-MM-DD...); null outside the trip. */
export function dayOfTrip(trip: Pick<TripResponse, "startDate" | "endDate">, takenAt: string | null): number | null {
  if (!takenAt) return null;
  const at = Date.parse(`${takenAt.slice(0, 10)}T00:00:00Z`);
  const start = Date.parse(`${trip.startDate.slice(0, 10)}T00:00:00Z`);
  const end = Date.parse(`${trip.endDate.slice(0, 10)}T00:00:00Z`);
  if ([at, start, end].some(Number.isNaN) || at < start || at > end) return null;
  return Math.round((at - start) / 86_400_000) + 1;
}

/** Every place the trip's plan visits (once each, in plan order) and its stops: what a photo can be tagged with. */
export function albumPlaces(days: PlanDay[], stops: PlanStop[]): AlbumPlace[] {
  const seen = new Map<string, AlbumPlace>();
  const places: AlbumPlace[] = [];
  days.forEach((day, i) => {
    let position = 0;
    for (const a of day.activities) {
      const key = a.placeId || a.name;
      if (!key || a.isMeal) continue;
      const at = position++;
      const known = seen.get(key);
      if (known) {  // planned again on another day: listed once, on each of its days
        if (!known.days?.includes(i + 1)) known.days = [...(known.days ?? []), i + 1];
        known.order = { [i + 1]: at, ...known.order };
        continue;
      }
      const place: AlbumPlace = { key, name: a.name, placeId: a.placeId ?? null, lat: a.location?.lat, lng: a.location?.lng,
        day: i + 1, days: [i + 1], order: { [i + 1]: at } };
      seen.set(key, place);
      places.push(place);
    }
  });
  for (const stop of stops) {
    const key = stop.placeId || stop.name;
    if (!key || seen.has(key)) continue;
    seen.set(key, { key, name: stop.name });
    places.push({ key, name: stop.name, placeId: stop.placeId ?? null, lat: stop.location?.lat, lng: stop.location?.lng });
  }
  return places;
}

function km(a: { lat: number; lng: number }, b: { lat: number; lng: number }): number {
  const rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad;
  const dLng = (b.lng - a.lng) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
  return 12_742 * Math.asin(Math.sqrt(h));
}

/** A planned place within this distance of where a photo was taken is where it was taken. */
const NEAR_PLACE_KM = 1.5;
/** Else a stop (a city) this close: "in Lisbon". */
const NEAR_STOP_KM = 40;

/** The trip's place a photo was taken at, from its GPS: the nearest planned place close by, else the nearest stop
 * (a city) around it; null when it's near neither. */
export function nearestPlace(places: AlbumPlace[], gps: { lat: number; lng: number } | null): AlbumPlace | null {
  if (!gps) return null;
  let bestPlace: { place: AlbumPlace; km: number } | null = null;
  let bestStop: { place: AlbumPlace; km: number } | null = null;
  for (const place of places) {
    if (place.lat == null || place.lng == null) continue;
    const distance = km(gps, { lat: place.lat, lng: place.lng });
    if (place.day != null) {
      if (distance <= NEAR_PLACE_KM && (!bestPlace || distance < bestPlace.km)) {
        bestPlace = { place, km: distance };
      }
    } else {
      if (distance <= NEAR_STOP_KM && (!bestStop || distance < bestStop.km)) {
        bestStop = { place, km: distance };
      }
    }
  }
  return bestPlace?.place ?? bestStop?.place ?? null;
}

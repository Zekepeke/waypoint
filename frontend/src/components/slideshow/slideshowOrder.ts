/**
 * The order of a trip's photo slideshow: day by day, and through each day's places in the order the plan visits them.
 * A day's photos taken at one of its planned places are shown together, by when they were taken; the day's other
 * photos (no place, or a place that isn't one of the day's stops, like the city itself) come between those places,
 * where their time puts them, or spread evenly between them when there's no time to go by. Photos with no day (and no
 * date to tell it from) come last.
 */
import { albumPlaces, dayOfTrip, orderOn, type AlbumPlace } from "@/lib/albumPhoto";
import type { AlbumPhoto, PlanDay, PlanStop, TripResponse } from "@/lib/api";

export interface SlideshowSlide {
  photo: AlbumPhoto;
  /** The trip day it's shown under (null: the photos with no day, at the end). */
  day: number | null;
  /** The planned place it was taken at, or null for a photo between places. */
  place: string | null;
  /** A photo between the day's places: what it's tagged with, if anything ("Lisbon"), else nothing. */
  between: boolean;
  /** The first slide of its day, and of its place: the slideshow says where it is. */
  firstOfDay: boolean;
  firstOfPlace: boolean;
}

const FAR = "9999";
const byTime = (a: AlbumPhoto, b: AlbumPhoto) =>
  (a.takenAt ?? FAR).localeCompare(b.takenAt ?? FAR) || a.createdAt.localeCompare(b.createdAt);

/** The planned place a photo was taken at on `day`: by place id, else by name. Only the day's own stops count. */
function plannedPlace(photo: AlbumPhoto, places: AlbumPlace[], day: number | null): AlbumPlace | null {
  const loc = photo.location;
  if (!loc || day == null) return null;
  const name = loc.name.trim().toLowerCase();
  const onDay = places.filter((p) => p.order?.[day] != null);
  return onDay.find((p) => loc.placeId && p.placeId === loc.placeId)
    ?? onDay.find((p) => p.name.trim().toLowerCase() === name)
    ?? null;
}

/** The day a photo goes under: the one it was tagged with, else the day its date falls on. */
function photoDay(photo: AlbumPhoto, trip: Pick<TripResponse, "startDate" | "endDate">): number | null {
  return photo.day ?? dayOfTrip(trip, photo.takenAt);
}

/**
 * Where each of a day's between-places photos goes: gap 0 is before its first place, gap i after its i-th. A photo
 * with a time goes after the places whose first photo was taken before it; one without goes in the gaps between the
 * places, spread evenly (after the only place, when there's one).
 */
function gapsFor(between: AlbumPhoto[], groups: AlbumPhoto[][]): AlbumPhoto[][] {
  const n = groups.length;
  const gaps: AlbumPhoto[][] = Array.from({ length: n + 1 }, () => []);
  const starts = groups.map((g) => g.find((p) => p.takenAt)?.takenAt ?? null);
  const timed = starts.some((t) => t != null);
  const untimed: AlbumPhoto[] = [];
  for (const photo of between) {
    if (photo.takenAt && timed) {
      // After every place that had started by then (a place with no times counts as started).
      let gap = 0;
      for (let i = 0; i < n; i++) {
        if (starts[i] == null || starts[i]! <= photo.takenAt) gap = i + 1;
        else break;
      }
      gaps[gap].push(photo);
    } else {
      untimed.push(photo);
    }
  }
  untimed.forEach((photo, i) => {
    const gap = n <= 1 ? n : 1 + Math.floor((i * (n - 1)) / untimed.length);
    gaps[gap].push(photo);
  });
  return gaps.map((g) => [...g].sort(byTime));
}

export function buildSlideshow(
  photos: AlbumPhoto[],
  plan: { days: PlanDay[]; stops: PlanStop[] },
  trip: Pick<TripResponse, "startDate" | "endDate">,
): SlideshowSlide[] {
  const places = albumPlaces(plan.days, plan.stops);
  const byDay = new Map<number | null, AlbumPhoto[]>();
  for (const photo of photos) {
    const day = photoDay(photo, trip);
    byDay.set(day, [...(byDay.get(day) ?? []), photo]);
  }
  const days = [...byDay.keys()].sort((a, b) => (a ?? Infinity) - (b ?? Infinity));

  const slides: SlideshowSlide[] = [];
  for (const day of days) {
    const dayPhotos = byDay.get(day)!;
    const grouped = new Map<string, { place: AlbumPlace; photos: AlbumPhoto[] }>();
    const between: AlbumPhoto[] = [];
    for (const photo of dayPhotos) {
      const place = plannedPlace(photo, places, day);
      if (!place) {
        between.push(photo);
        continue;
      }
      const group = grouped.get(place.key) ?? { place, photos: [] };
      group.photos.push(photo);
      grouped.set(place.key, group);
    }
    const groups = [...grouped.values()]
      .sort((a, b) => orderOn(a.place, day) - orderOn(b.place, day))
      .map((g) => ({ ...g, photos: [...g.photos].sort(byTime) }));
    const gaps = gapsFor(between, groups.map((g) => g.photos));

    let firstOfDay = true;
    const push = (photo: AlbumPhoto, place: string | null, firstOfPlace: boolean) => {
      slides.push({ photo, day, place, between: place == null, firstOfDay, firstOfPlace });
      firstOfDay = false;
    };
    gaps[0].forEach((p) => push(p, null, false));
    groups.forEach((g, i) => {
      g.photos.forEach((p, j) => push(p, g.place.name, j === 0));
      gaps[i + 1].forEach((p) => push(p, null, false));
    });
  }
  return slides;
}

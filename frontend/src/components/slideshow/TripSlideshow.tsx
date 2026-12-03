"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { buildSlideshow, type SlideshowSlide } from "@/components/slideshow/slideshowOrder";
import { albumImage } from "@/lib/albumPhoto";
import type { AlbumPhoto, PlanDay, PlanStop, TripResponse } from "@/lib/api";

/** How long each photo shows while it plays. */
export const SLIDE_MS = 5000;

function dayLabel(startDate: string, day: number): string {
  const date = new Date(`${startDate.slice(0, 10)}T00:00:00`);
  date.setDate(date.getDate() + day - 1);
  return `Day ${day} · ${date.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}`;
}

/** A photo of the album at full size (fetched with the member's token), faded and slowly zoomed in. */
function SlideImage({ tripId, slide, index }: { tripId: string; slide: SlideshowSlide; index: number }) {
  const [loaded, setLoaded] = useState<{ id: string; src: string | null } | null>(null);
  useEffect(() => {
    let live = true;
    albumImage(tripId, slide.photo.id, "full").then(
      (url) => live && setLoaded({ id: slide.photo.id, src: url }),
      () => live && setLoaded({ id: slide.photo.id, src: null }),
    );
    return () => {
      live = false;
    };
  }, [tripId, slide.photo.id]);
  const current = loaded?.id === slide.photo.id ? loaded : null;
  if (!current) return <div className="wp-slideshow-loading" aria-hidden="true"><span className="wp-spinner" /></div>;
  if (!current.src) return <div className="wp-slideshow-missing">Couldn&apos;t load this photo</div>;
  return (
    // A blob of the member's own album: not something next/image can optimize.
    // eslint-disable-next-line @next/next/no-img-element
    <img key={slide.photo.id} src={current.src} className="wp-slideshow-image" data-pan={index % 4}
      alt={slide.photo.caption ?? slide.place ?? slide.photo.location?.name ?? "A photo from the trip"} />
  );
}

/**
 * A trip's photo slideshow (separate from Trip Wrapped): the photos day by day, through each day's places in the
 * order the trip visited them, with the photos taken between places shown between them (slideshowOrder.ts). Plays on
 * its own; arrow keys or the buttons step through, space pauses, Escape closes. Just the traveler's own photos, or
 * everyone's on the trip.
 */
export default function TripSlideshow({ tripId, trip, plan, photos, myUid, onClose }: {
  tripId: string;
  trip: Pick<TripResponse, "name" | "startDate" | "endDate">;
  plan: { days: PlanDay[]; stops: PlanStop[] };
  photos: AlbumPhoto[];
  myUid: string | null;
  onClose: () => void;
}) {
  const mineCount = photos.filter((p) => p.uploadedBy === myUid).length;
  const [whose, setWhose] = useState<"mine" | "everyone">(mineCount > 0 ? "mine" : "everyone");
  const shown = useMemo(
    () => (whose === "mine" ? photos.filter((p) => p.uploadedBy === myUid) : photos),
    [photos, whose, myUid],
  );
  const slides = useMemo(() => buildSlideshow(shown, plan, trip), [shown, plan, trip]);
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(true);
  const last = slides.length - 1;
  const atEnd = slides.length > 0 && index >= last && !playing;

  const go = useCallback((to: number) => setIndex(Math.max(0, Math.min(last, to))), [last]);
  const choose = (next: "mine" | "everyone") => {
    setWhose(next);
    setIndex(0);
    setPlaying(true);
  };

  // Plays on: the next photo every SLIDE_MS, stopping on the last.
  useEffect(() => {
    if (!playing || slides.length === 0) return;
    const timer = window.setTimeout(() => {
      if (index >= last) setPlaying(false);
      else setIndex(index + 1);
    }, SLIDE_MS);
    return () => window.clearTimeout(timer);
  }, [playing, index, last, slides.length]);

  // The next two photos load while this one shows.
  useEffect(() => {
    for (const s of slides.slice(index + 1, index + 3)) void albumImage(tripId, s.photo.id, "full").catch(() => {});
  }, [slides, index, tripId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowRight") { setPlaying(false); go(index + 1); }
      else if (e.key === "ArrowLeft") { setPlaying(false); go(index - 1); }
      else if (e.key === " ") { e.preventDefault(); setPlaying((p) => !p); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, index, onClose]);

  const slide = slides[Math.min(index, Math.max(0, last))];

  return (
    <div className="wp-slideshow" role="dialog" aria-modal="true" aria-label={`${trip.name}: photo slideshow`}>
      <div className="wp-slideshow-top">
        <div className="min-w-0">
          <p className="wp-slideshow-trip">{trip.name}</p>
          {slides.length > 0 && <p className="wp-slideshow-count" aria-live="polite">{index + 1} / {slides.length}</p>}
        </div>
        <div className="wp-slideshow-whose" role="group" aria-label="Whose photos">
          <button type="button" aria-pressed={whose === "mine"} onClick={() => choose("mine")} disabled={mineCount === 0}>
            Just mine{mineCount > 0 ? ` (${mineCount})` : ""}
          </button>
          <button type="button" aria-pressed={whose === "everyone"} onClick={() => choose("everyone")}>
            Everyone&apos;s ({photos.length})
          </button>
        </div>
        <button type="button" className="wp-slideshow-close" onClick={onClose} aria-label="Close the slideshow">✕</button>
      </div>
      {slides.length > 0 && (
        <div className="wp-slideshow-progress" aria-hidden="true">
          <span style={{ width: `${((index + 1) / slides.length) * 100}%` }} />
        </div>
      )}

      {!slide ? (
        <div className="wp-slideshow-empty">
          <p>{whose === "mine" ? "You haven't added any photos to this trip." : "No photos were added to this trip."}</p>
        </div>
      ) : (
        <>
          <div className="wp-slideshow-stage" key={`${whose}-${index}`}>
            <SlideImage tripId={tripId} slide={slide} index={index} />
          </div>
          <div className="wp-slideshow-caption" key={`caption-${whose}-${index}`}>
            <p className="wp-slideshow-day">{slide.day != null ? dayLabel(trip.startDate, slide.day) : "More moments"}</p>
            <p className={`wp-slideshow-place${slide.firstOfPlace || slide.firstOfDay ? " wp-slideshow-place--new" : ""}`}>
              {slide.place ?? (slide.photo.location?.name ? `Around ${slide.photo.location.name}` : "Along the way")}
            </p>
            {slide.photo.caption && <p className="wp-slideshow-text">{slide.photo.caption}</p>}
            {slide.photo.uploadedByUsername && (
              <p className="wp-slideshow-by">
                {slide.photo.uploadedBy === myUid ? "Your photo" : `@${slide.photo.uploadedByUsername}`}
              </p>
            )}
          </div>
          {atEnd && (
            <div className="wp-slideshow-end">
              <p>That&apos;s the trip.</p>
              <div className="wp-slideshow-end-actions">
                <button type="button" onClick={() => { setIndex(0); setPlaying(true); }}>Watch again</button>
                <button type="button" className="wp-slideshow-end-close" onClick={onClose}>Close</button>
              </div>
            </div>
          )}
        </>
      )}

      <div className="wp-slideshow-controls">
        <button type="button" onClick={() => { setPlaying(false); go(index - 1); }} disabled={index === 0 || !slide}
          aria-label="Previous photo">‹</button>
        <button type="button" onClick={() => {
          if (index >= last && !playing) setIndex(0);
          setPlaying((p) => !p);
        }} disabled={!slide} aria-label={playing ? "Pause" : "Play"}>
          {playing ? "❚❚" : "▶"}
        </button>
        <button type="button" onClick={() => { setPlaying(false); go(index + 1); }} disabled={index >= last || !slide}
          aria-label="Next photo">›</button>
      </div>
    </div>
  );
}

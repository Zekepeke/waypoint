"use client";

import { Viewer } from "mapillary-js";
import { useEffect, useRef } from "react";

import { MAPILLARY_TOKEN } from "@/lib/game";

export interface StreetViewProps {
  /** A Mapillary 360° image id. */
  imageId: string;
  /** The image couldn't be shown: the page goes back to the photo. */
  onError?: () => void;
  className?: string;
}

/** A Mapillary 360° image the player can look around in but not move from: walking to the nearest street sign would
 * make the guess too easy. Mapillary's own attribution is off because it links to the image's page, which gives the
 * spot away; the page credits Mapillary instead, and links the image once the round is revealed. */
export default function StreetView({ imageId, onError, className }: StreetViewProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const onErrorRef = useRef(onError);

  useEffect(() => {
    onErrorRef.current = onError;
  }, [onError]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    if (!MAPILLARY_TOKEN) {
      queueMicrotask(() => onErrorRef.current?.());
      return;
    }
    let viewer: Viewer;
    try {
      viewer = new Viewer({
        accessToken: MAPILLARY_TOKEN,
        container,
        component: {
          cover: false, // start in the image, not on a "click to load" cover
          attribution: false,
          bearing: false,
          cache: false, // no neighbors to prefetch when there's nowhere to go
          direction: false, // the arrows to the next image
          sequence: false, // play / step along the capture sequence
          spatial: false,
          keyboard: { keyPlay: false, keySequenceNavigation: false, keySpatialNavigation: false, keyZoom: true },
          zoom: true,
          pointer: true,
        },
      });
    } catch {
      queueMicrotask(() => onErrorRef.current?.()); // no WebGL
      return;
    }
    let alive = true;
    viewer.moveTo(imageId).catch(() => {
      if (alive) onErrorRef.current?.();
    });
    return () => {
      alive = false;
      viewer.remove();
    };
  }, [imageId]);

  return (
    <div ref={containerRef} className={className} role="application"
      aria-label="Street view of the place to guess. Drag to look around." />
  );
}

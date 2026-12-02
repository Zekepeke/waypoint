"use client";

import mapboxgl from "mapbox-gl";
import { useEffect, useRef, useState } from "react";

import type { LatLng } from "@/lib/game";

const MAPBOX_TOKEN = process.env.NEXT_PUBLIC_MAPBOX_TOKEN || "";
const MAP_STYLE_URL = process.env.NEXT_PUBLIC_MAPBOX_STYLE_URL || "mapbox://styles/mapbox/standard";
const LINE_SOURCE = "guess-line";

export interface GuessMapProps {
  guess: LatLng | null;
  /** The real spot, once revealed: shown with a line from the guess, and the map stops taking clicks. */
  answer?: LatLng | null;
  onGuess?: (point: LatLng) => void;
  className?: string;
}

function pin(color: string, label: string): HTMLDivElement {
  const el = document.createElement("div");
  el.setAttribute("role", "img");
  el.setAttribute("aria-label", label);
  el.style.cssText = `width:18px;height:18px;border-radius:50%;background:${color};border:3px solid #f8f5ec;` +
    "box-shadow:0 2px 6px rgb(0 0 0 / 35%)";
  return el;
}

/** The world map the guess is dropped on (Mapbox Standard, labels off so it gives nothing away), and after the guess
 * the same map with the real spot. */
export default function GuessMap({ guess, answer = null, onGuess, className }: GuessMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<mapboxgl.Map | null>(null);
  const guessMarker = useRef<mapboxgl.Marker | null>(null);
  const answerMarker = useRef<mapboxgl.Marker | null>(null);
  const onGuessRef = useRef(onGuess);
  const revealedRef = useRef(answer !== null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    onGuessRef.current = onGuess;
    revealedRef.current = answer !== null;
  }, [onGuess, answer]);

  useEffect(() => {
    if (!containerRef.current) return;
    if (!MAPBOX_TOKEN) {
      queueMicrotask(() => setError("The map needs NEXT_PUBLIC_MAPBOX_TOKEN."));
      return;
    }
    let map: mapboxgl.Map;
    try {
      map = new mapboxgl.Map({
        container: containerRef.current,
        accessToken: MAPBOX_TOKEN,
        style: MAP_STYLE_URL,
        // Place names would give the answer away: the Standard style's labels are off.
        config: { basemap: { showPlaceLabels: false, showPointOfInterestLabels: false, showRoadLabels: false,
                             showTransitLabels: false } },
        center: [10, 25],
        zoom: 0.8,
        projection: "mercator",
        dragRotate: false,
        pitchWithRotate: false,
        maxPitch: 0,
      });
    } catch {
      containerRef.current.replaceChildren();
      queueMicrotask(() => setError("This browser can't draw the map (WebGL is off)."));
      return;
    }
    map.touchZoomRotate.disableRotation();
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "top-right");
    map.on("click", (e) => {
      if (revealedRef.current) return;
      onGuessRef.current?.({ lat: e.lngLat.lat, lng: e.lngLat.wrap().lng });
    });
    map.on("load", () => setReady(true));
    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
      guessMarker.current = null;
      answerMarker.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (!guess) {
      guessMarker.current?.remove();
      guessMarker.current = null;
      return;
    }
    if (!guessMarker.current) {
      guessMarker.current = new mapboxgl.Marker({ element: pin("#16291f", "Your guess") }).setLngLat([guess.lng, guess.lat])
        .addTo(map);
    } else {
      guessMarker.current.setLngLat([guess.lng, guess.lat]);
    }
  }, [guess]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    answerMarker.current?.remove();
    answerMarker.current = null;
    if (map.getLayer(LINE_SOURCE)) map.removeLayer(LINE_SOURCE);
    if (map.getSource(LINE_SOURCE)) map.removeSource(LINE_SOURCE);
    if (!answer) {
      map.easeTo({ center: [10, 25], zoom: 0.8 });
      return;
    }
    answerMarker.current = new mapboxgl.Marker({ element: pin("#b95a2b", "The spot") })
      .setLngLat([answer.lng, answer.lat]).addTo(map);
    if (!guess) {
      map.flyTo({ center: [answer.lng, answer.lat], zoom: 4 });
      return;
    }
    map.addSource(LINE_SOURCE, { type: "geojson", data: { type: "Feature", properties: {}, geometry: {
      type: "LineString", coordinates: [[guess.lng, guess.lat], [answer.lng, answer.lat]] } } });
    map.addLayer({ id: LINE_SOURCE, type: "line", source: LINE_SOURCE,
                   paint: { "line-color": "#234a39", "line-width": 2.5, "line-dasharray": [2, 1.5] } });
    const bounds = new mapboxgl.LngLatBounds([guess.lng, guess.lat], [guess.lng, guess.lat]).extend([answer.lng, answer.lat]);
    map.fitBounds(bounds, { padding: 48, maxZoom: 9, duration: 900 });
  }, [answer, guess, ready]);

  return (
    <div className={className} style={{ position: "relative" }}>
      {/* Sized by width/height, not inset: Mapbox gives its container `position: relative`, which cancels inset. */}
      <div ref={containerRef} className="h-full w-full" aria-label={answer ? "Map of your guess and the spot"
        : "World map. Click where you think the photo was taken."} role="application" />
      {error && (
        <div className="absolute inset-0 flex items-center justify-center p-4 text-center text-sm bg-(color:--color-surface-muted) text-(color:--color-text-secondary)">
          {error}
        </div>
      )}
    </div>
  );
}

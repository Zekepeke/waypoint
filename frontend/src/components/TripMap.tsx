"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import type { TripLocation } from "@/app/trip-planning/page";
import {
  generateRouteCacheKey,
  getCachedRoute,
  getMapViewport,
  getNormalizedCoords,
  loadGoogleMapsScript,
  saveMapViewport,
  setCachedRouteData,
} from "@/lib/mapCache";

export type TripMapProps = {
  locations: TripLocation[];
  selectedLocation?: TripLocation | null;
  onSelectLocation?: (location: TripLocation) => void;
  tripId?: string;
  className?: string;
  routePoints?: { lat: number; lng: number }[] | null;
  routeDistance?: string | null;
  routeDuration?: string | null;
};

const DEFAULT_CENTER = { lat: 39.8283, lng: -98.5795 }; // Geographic center of USA

export default function TripMap({
  locations,
  selectedLocation,
  onSelectLocation,
  tripId = "default-trip",
  className = "w-full h-full",
  routePoints,
  routeDistance,
  routeDuration,
}: TripMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<google.maps.Map | null>(null);
  const polylineRef = useRef<google.maps.Polyline | null>(null);
  const markersRef = useRef<google.maps.Marker[]>([]);
  const currentRoutePointsRef = useRef<{ lat: number; lng: number }[] | null>(null);

  const apiKey = process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY;

  // React state for the initialized map instance ensures effects run immediately on mount
  const [mapInstance, setMapInstance] = useState<google.maps.Map | null>(null);
  const [loading, setLoading] = useState(Boolean(apiKey));
  const [error, setError] = useState<string | null>(null);
  const [isFromCache, setIsFromCache] = useState(false);
  const [routeInfo, setRouteInfo] = useState<{ distance?: string; duration?: string } | null>(null);

  /**
   * Helper: Fits map viewport to encompass all pins AND the driving route with comfortable padding.
   */
  const fitMapToRouteAndPins = useCallback(
    (extraRoutePoints?: { lat: number; lng: number }[]) => {
      const map = mapInstance ?? mapRef.current;
      if (!map || typeof window === "undefined" || !window.google?.maps) return;

      const bounds = new window.google.maps.LatLngBounds();
      let hasCoordinates = false;

      // 1. Include all stop pin positions
      locations.forEach((loc) => {
        const coords = getNormalizedCoords(loc);
        if (coords) {
          bounds.extend(coords);
          hasCoordinates = true;
        }
      });

      // 2. Include driving route polyline points (ensures highway arcs/curves are not clipped)
      const pointsToInclude = extraRoutePoints ?? currentRoutePointsRef.current;
      if (pointsToInclude && pointsToInclude.length > 0) {
        const step = Math.max(1, Math.floor(pointsToInclude.length / 40));
        for (let i = 0; i < pointsToInclude.length; i += step) {
          bounds.extend(pointsToInclude[i]);
          hasCoordinates = true;
        }
        bounds.extend(pointsToInclude[pointsToInclude.length - 1]);
      }

      if (!hasCoordinates) return;

      // Generous padding so pins & routes clear header, floating route badges, and breadcrumb bar
      const padding = { top: 60, bottom: 90, left: 60, right: 60 };
      map.fitBounds(bounds, padding);

      // Re-apply on short timeout to guarantee DOM layout dimensions are fully calculated
      setTimeout(() => {
        const currentMap = mapInstance ?? mapRef.current;
        if (currentMap && !selectedLocation) {
          currentMap.fitBounds(bounds, padding);
        }
      }, 100);
    },
    [mapInstance, locations, selectedLocation]
  );

  // 1. Initialize Google Map with auth listener for RefererNotAllowedMapError
  useEffect(() => {
    if (!apiKey) return;

    let isMounted = true;

    // Google Maps API triggers window.gm_authFailure when key or referrer restriction fails
    if (typeof window !== "undefined") {
      window.gm_authFailure = () => {
        if (!isMounted) return;
        setError(
          "Google Maps API Authorization Error (RefererNotAllowedMapError): " +
            "Your API key has HTTP referrer restrictions that block 'http://localhost:3000/*'. " +
            "To fix this: Go to Google Cloud Console > APIs & Services > Credentials > your key > 'Website restrictions' " +
            "and add 'http://localhost:3000/*' (or select 'None' for local development)."
        );
        setLoading(false);
      };
    }

    loadGoogleMapsScript(apiKey)
      .then((maps) => {
        if (!isMounted || !containerRef.current) return;

        // Restore viewport from cache if available, or fall back to default
        const savedViewport = getMapViewport(tripId);
        const center = savedViewport?.center ?? DEFAULT_CENTER;
        const zoom = savedViewport?.zoom ?? 5;

        if (!mapRef.current) {
          const map = new maps.Map(containerRef.current, {
            center,
            zoom,
            // 1. Strict 2D Standard Roadmap: Enforces flat 2D top-down view, blocks 3D aerials/buildings
            mapTypeId: "roadmap",
            tilt: 0,
            rotateControl: false,

            // 2. Cost-prevention: Disable Street View (Dynamic Street View SKU is billed at 2x cost)
            streetViewControl: false,

            // 3. Disable Satellite/Hybrid switching to keep baseline 2D roadmap
            mapTypeControl: false,

            // 4. Disable clickable points of interest (prevents background Places detail queries)
            clickableIcons: false,

            // 5. Lightweight essential UI controls only
            zoomControl: true,
            fullscreenControl: true,
            scaleControl: true,
          });

          mapRef.current = map;
          setMapInstance(map);
        }

        setLoading(false);
      })
      .catch((err: Error) => {
        if (!isMounted) return;
        setError(err.message || "Failed to load Google Maps SDK.");
        setLoading(false);
      });

    return () => {
      isMounted = false;
    };
  }, [apiKey, tripId]);

  // 2. Render Custom Numbered Markers & Sync Selection
  // Re-runs immediately when mapInstance is set so pins appear without needing user clicks
  useEffect(() => {
    const map = mapInstance ?? mapRef.current;
    if (!map || typeof window === "undefined" || !window.google?.maps) return;

    // Clear previous markers
    markersRef.current.forEach((marker) => marker.setMap(null));
    markersRef.current = [];

    const bounds = new window.google.maps.LatLngBounds();
    let validLocationsCount = 0;

    locations.forEach((loc, index) => {
      const pos = getNormalizedCoords(loc);
      if (!pos) return;

      bounds.extend(pos);
      validLocationsCount++;

      const hasSelection = Boolean(selectedLocation);
      const isSelected = selectedLocation?.id === loc.id;

      // Styling:
      // When a pin IS selected:
      //   - Selected pin: vibrant brand amber (#d97706), prominent scale (1.6), white border, high zIndex (100)
      //   - Other pins: grayed out slate (#94a3b8), reduced opacity (0.75), smaller scale (1.15), low zIndex (1)
      // When NO pin is selected:
      //   - All pins: normal brand amber (#f59e0b), standard scale (1.3), full opacity
      let pinFillColor = "#f59e0b";
      let pinFillOpacity = 1;
      let pinStrokeColor = "#ffffff";
      let pinStrokeWeight = 2;
      let pinScale = 1.3;
      let pinZIndex = 10;
      let labelColor = "#ffffff";

      if (hasSelection) {
        if (isSelected) {
          pinFillColor = "#d97706"; // Vibrant active amber
          pinFillOpacity = 1;
          pinStrokeColor = "#ffffff";
          pinStrokeWeight = 2.5;
          pinScale = 1.6;
          pinZIndex = 100;
          labelColor = "#ffffff";
        } else {
          // Grayed out inactive pins
          pinFillColor = "#94a3b8"; // Slate gray
          pinFillOpacity = 0.75;
          pinStrokeColor = "#e2e8f0";
          pinStrokeWeight = 1.5;
          pinScale = 1.15;
          pinZIndex = 1;
          labelColor = "#f8fafc";
        }
      }

      // Create SVG marker pin with stop sequence number
      const marker = new window.google.maps.Marker({
        position: pos,
        map,
        title: loc.name,
        zIndex: pinZIndex,
        label: {
          text: String(index + 1),
          color: labelColor,
          fontWeight: "bold",
          fontSize: isSelected ? "13px" : "11px",
        },
        icon: {
          path: "M12 0C7.03 0 3 4.03 3 9c0 5.25 7.15 13.9 8.21 15.16a1 1 0 0 0 1.58 0C13.85 22.9 21 14.25 21 9c0-4.97-4.03-9-9-9Z",
          fillColor: pinFillColor,
          fillOpacity: pinFillOpacity,
          strokeColor: pinStrokeColor,
          strokeWeight: pinStrokeWeight,
          scale: pinScale,
          anchor: new window.google.maps.Point(12, 24),
          labelOrigin: new window.google.maps.Point(12, 9),
        },
      });

      marker.addListener("click", () => {
        onSelectLocation?.(loc);
      });

      markersRef.current.push(marker);
    });

    // Auto-frame map to encompass all stops if bounds not empty
    if (validLocationsCount > 0 && !selectedLocation) {
      fitMapToRouteAndPins();
    }
  }, [mapInstance, locations, onSelectLocation, selectedLocation, fitMapToRouteAndPins]);

  // 3. Pan to selected location when clicked, or re-fit route when deselected
  useEffect(() => {
    const map = mapInstance ?? mapRef.current;
    if (!map) return;

    if (selectedLocation) {
      const coords = getNormalizedCoords(selectedLocation);
      if (coords) {
        map.panTo(coords);
      }
    } else {
      // When deselected, automatically re-frame the full trip
      fitMapToRouteAndPins();
    }
  }, [mapInstance, selectedLocation, fitMapToRouteAndPins]);

  // 4. Calculate Driving Route with Modern Polyline Rendering, Safe Caching, & Auto-fit
  // Re-runs immediately when mapInstance is set so polyline appears without needing user clicks
  useEffect(() => {
    const map = mapInstance ?? mapRef.current;
    if (!map || typeof window === "undefined" || !window.google?.maps) return;

    // Filter valid stops with coordinates
    const validStops = locations
      .map((loc) => ({ loc, coords: getNormalizedCoords(loc) }))
      .filter(
        (item): item is { loc: TripLocation; coords: { lat: number; lng: number } } =>
          item.coords !== null
      );

    // If fewer than 2 stops, remove polyline
    if (validStops.length < 2) {
      if (polylineRef.current) {
        polylineRef.current.setMap(null);
        polylineRef.current = null;
      }
      currentRoutePointsRef.current = null;
      queueMicrotask(() => {
        setIsFromCache(false);
        setRouteInfo(null);
      });
      return;
    }

    const cacheKey = generateRouteCacheKey(locations);

    // Helper: Render route polyline on map and auto-fit viewport
    const renderPolyline = (points: { lat: number; lng: number }[], isDirectFallback = false) => {
      if (polylineRef.current) {
        polylineRef.current.setMap(null);
      }
      currentRoutePointsRef.current = points;

      if (isDirectFallback) {
        // Dotted line for direct fallback between waypoints
        const lineSymbol = {
          path: window.google.maps.SymbolPath.CIRCLE,
          fillOpacity: 1,
          fillColor: "#f59e0b",
          strokeColor: "#f59e0b",
          strokeWeight: 1,
          scale: 3,
        };
        polylineRef.current = new window.google.maps.Polyline({
          path: points,
          strokeOpacity: 0, // hide base solid line
          icons: [
            {
              icon: lineSymbol,
              offset: "0",
              repeat: "16px",
            },
          ],
          map,
        });
      } else {
        // Solid line for routes calculated via Google Routes API or passed from backend
        polylineRef.current = new window.google.maps.Polyline({
          path: points,
          strokeColor: "#f59e0b", // Amber brand color
          strokeOpacity: 0.85,
          strokeWeight: 5,
          map,
        });
      }

      // Automatically frame all pins and the route line
      if (!selectedLocation) {
        fitMapToRouteAndPins(points);
      }
    };

    // Step A: Explicit route points provided via props (e.g. from backend two-tier response)
    if (routePoints && routePoints.length > 0) {
      renderPolyline(routePoints, false);
      queueMicrotask(() => {
        setIsFromCache(true);
        setRouteInfo({
          distance: routeDistance || undefined,
          duration: routeDuration || undefined,
        });
      });
      return;
    }

    // Step B: Check Cache First! (Zero network requests)
    const cachedRoute = getCachedRoute(cacheKey);
    if (cachedRoute && cachedRoute.points.length > 0) {
      renderPolyline(cachedRoute.points, false);
      queueMicrotask(() => {
        setIsFromCache(true);
        setRouteInfo({
          distance: cachedRoute.totalDistance,
          duration: cachedRoute.totalDuration,
        });
      });
      return;
    }

    // Step C: Cache miss -> Request driving route from backend API (never call Directions API from frontend)
    queueMicrotask(() => setIsFromCache(false));

    const apiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
    let isCancelled = false;

    fetch(`${apiBaseUrl}/places/route`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        stops: validStops.map((s) => s.coords),
      }),
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as {
          distanceText?: string;
          durationText?: string;
          overviewPolyline?: string;
          points?: { lat: number; lng: number }[];
        };
      })
      .then((data) => {
        if (isCancelled) return;
        if (data && data.points && data.points.length > 0) {
          setCachedRouteData(cacheKey, {
            points: data.points,
            overviewPolyline: data.overviewPolyline,
            totalDistance: data.distanceText,
            totalDuration: data.durationText,
          });
          renderPolyline(data.points, false);
          setRouteInfo({
            distance: data.distanceText,
            duration: data.durationText,
          });
        } else {
          // Direct fallback connecting stops if backend returned no points (dotted line)
          const directPoints = validStops.map((s) => s.coords);
          renderPolyline(directPoints, true);
        }
      })
      .catch(() => {
        if (isCancelled) return;
        // Direct fallback connecting stops without calling Google Directions API (dotted line)
        const directPoints = validStops.map((s) => s.coords);
        renderPolyline(directPoints, true);
      });

    return () => {
      isCancelled = true;
    };
  }, [mapInstance, locations, selectedLocation, fitMapToRouteAndPins, routePoints, routeDistance, routeDuration]);

  // 5. Save Viewport State on Unmount
  useEffect(() => {
    return () => {
      const map = mapInstance ?? mapRef.current;
      if (map) {
        const center = map.getCenter();
        const zoom = map.getZoom();
        if (center && zoom != null) {
          saveMapViewport(tripId, { lat: center.lat(), lng: center.lng() }, zoom);
        }
      }
    };
  }, [mapInstance, tripId]);

  // Fallback: If no API key configured in .env
  if (!apiKey) {
    return (
      <div className={`relative flex flex-col items-center justify-center bg-surface p-6 ${className}`}>
        <div className="max-w-md w-full rounded-2xl border border-border bg-panel p-8 text-center shadow-sm">
          <div className="w-14 h-14 rounded-full bg-surface border border-border mx-auto flex items-center justify-center text-amber mb-4">
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
              <path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3V6Z" />
              <path d="M9 3v15M15 6v15" />
            </svg>
          </div>
          <h3 className="font-display text-xl font-bold text-ink">Google Maps API Key Required</h3>
          <p className="text-xs text-muted mt-2 leading-relaxed">
            Add your key to the project root <code className="bg-surface px-1.5 py-0.5 rounded font-mono">.env</code> file to activate the live interactive map:
          </p>
          <div className="mt-4 p-3 bg-surface rounded-lg text-left text-xs font-mono text-muted overflow-x-auto select-all">
            NEXT_PUBLIC_GOOGLE_MAPS_API_KEY=your_key_here
          </div>

          <div className="mt-6 pt-6 border-t border-border text-left">
            <p className="text-xs font-semibold text-muted uppercase tracking-wider mb-3">
              Route Coordinates ({locations.length} stops)
            </p>
            <div className="space-y-2">
              {locations.map((loc, idx) => {
                const coords = getNormalizedCoords(loc);
                return (
                  <div
                    key={loc.id}
                    onClick={() => onSelectLocation?.(loc)}
                    className={`flex items-center justify-between p-2 rounded-lg cursor-pointer text-xs ${
                      selectedLocation?.id === loc.id
                        ? "bg-amber/10 border border-amber/30 text-amber font-semibold"
                        : "hover:bg-surface text-ink"
                    }`}
                  >
                    <div className="flex items-center gap-2">
                      <span className="w-5 h-5 rounded-full bg-amber/20 text-amber flex items-center justify-center text-[10px] font-bold">
                        {idx + 1}
                      </span>
                      <span>{loc.name}</span>
                    </div>
                    {coords && (
                      <span className="text-[10px] text-muted font-mono">
                        {coords.lat.toFixed(2)}, {coords.lng.toFixed(2)}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className={`relative w-full h-full ${className}`}>
      {/* Map Canvas */}
      <div ref={containerRef} className="w-full h-full" />

      {/* Loading Spinner */}
      {loading && (
        <div className="absolute inset-0 bg-surface/80 flex items-center justify-center backdrop-blur-sm z-10">
          <div className="flex items-center gap-3 bg-panel border border-border px-4 py-2.5 rounded-xl shadow-md">
            <div className="w-4 h-4 rounded-full border-2 border-amber border-t-transparent animate-spin" />
            <span className="text-xs font-medium text-ink">Loading Google Maps…</span>
          </div>
        </div>
      )}

      {/* Error Notice */}
      {error && (
        <div className="absolute top-4 left-4 right-4 bg-red-50 dark:bg-red-950/90 border border-red-200 dark:border-red-800 p-4 rounded-xl shadow-lg text-xs text-red-800 dark:text-red-200 z-20">
          <div className="flex items-start gap-2">
            <svg
              className="w-5 h-5 text-red-600 shrink-0 mt-0.5"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={2}
                d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"
              />
            </svg>
            <div>
              <p className="font-semibold text-sm">Google Maps Configuration Error</p>
              <p className="mt-1 leading-relaxed">{error}</p>
            </div>
          </div>
        </div>
      )}

      {/* Route Badge & Cache Status */}
      {!loading && !error && (
        <div className="absolute top-3 left-3 flex items-center gap-2 z-10">
          {routeInfo && (
            <div className="bg-panel/90 backdrop-blur border border-border px-3 py-1 rounded-full shadow-sm text-[11px] font-medium text-ink">
              {routeInfo.distance && <span>{routeInfo.distance}</span>}
              {routeInfo.distance && routeInfo.duration && <span className="mx-1 text-muted">•</span>}
              {routeInfo.duration && <span className="text-muted">{routeInfo.duration} drive</span>}
            </div>
          )}
          {isFromCache && (
            <div className="bg-panel/90 backdrop-blur border border-border px-2.5 py-1 rounded-full shadow-sm text-[10px] font-medium text-muted flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
              <span>Route cached (0 API calls)</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

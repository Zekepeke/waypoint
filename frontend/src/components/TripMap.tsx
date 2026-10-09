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
import { getRoadTripClusters, type ClusteredStop } from "@/lib/mapClustering";

export type TripMapProps = {
  locations: TripLocation[];
  selectedLocation?: TripLocation | null;
  onSelectLocation?: (location: TripLocation) => void;
  selectedDay?: number | null;
  tripId?: string;
  className?: string;
  routePoints?: { lat: number; lng: number }[] | null;
  routeDistance?: string | null;
  routeDuration?: string | null;
  tripType?: "destination" | "road_trip" | string;
  startCityName?: string | null;
  destinationCityName?: string | null;
  preferredAirline?: string | null;
  startCoords?: { lat: number; lng: number } | null;
  destinationCoords?: { lat: number; lng: number } | null;
};

// Known airport and major city coordinates used for instant mock flight paths and geocoding fallbacks
const KNOWN_AIRPORT_OR_CITY_COORDS: Record<string, { lat: number; lng: number; code?: string }> = {
  "new york": { lat: 40.7128, lng: -74.006, code: "JFK" },
  jfk: { lat: 40.6413, lng: -73.7781, code: "JFK" },
  chicago: { lat: 41.8781, lng: -87.6298, code: "ORD" },
  ord: { lat: 41.9742, lng: -87.9073, code: "ORD" },
  "los angeles": { lat: 34.0522, lng: -118.2437, code: "LAX" },
  lax: { lat: 33.9416, lng: -118.4085, code: "LAX" },
  "san francisco": { lat: 37.7749, lng: -122.4194, code: "SFO" },
  sfo: { lat: 37.6213, lng: -122.379, code: "SFO" },
  london: { lat: 51.5074, lng: -0.1278, code: "LHR" },
  lhr: { lat: 51.47, lng: -0.4543, code: "LHR" },
  paris: { lat: 48.8566, lng: 2.3522, code: "CDG" },
  cdg: { lat: 49.0097, lng: 2.5479, code: "CDG" },
  tokyo: { lat: 35.6762, lng: 139.6503, code: "HND" },
  hnd: { lat: 35.5494, lng: 139.7798, code: "HND" },
  nrt: { lat: 35.772, lng: 140.3929, code: "NRT" },
  barcelona: { lat: 41.3879, lng: 2.1699, code: "BCN" },
  bcn: { lat: 41.2974, lng: 2.0833, code: "BCN" },
  madrid: { lat: 40.4168, lng: -3.7038, code: "MAD" },
  mad: { lat: 40.4839, lng: -3.568, code: "MAD" },
  rome: { lat: 41.9028, lng: 12.4964, code: "FCO" },
  fco: { lat: 41.8003, lng: 12.2389, code: "FCO" },
  miami: { lat: 25.7617, lng: -80.1918, code: "MIA" },
  mia: { lat: 25.7959, lng: -80.287, code: "MIA" },
  seattle: { lat: 47.6062, lng: -122.3321, code: "SEA" },
  sea: { lat: 47.4502, lng: -122.3088, code: "SEA" },
  atlanta: { lat: 33.749, lng: -84.388, code: "ATL" },
  atl: { lat: 33.6407, lng: -84.4277, code: "ATL" },
  boston: { lat: 42.3601, lng: -71.0589, code: "BOS" },
  bos: { lat: 42.3656, lng: -71.0096, code: "BOS" },
  dallas: { lat: 32.7767, lng: -96.797, code: "DFW" },
  dfw: { lat: 32.8998, lng: -97.0403, code: "DFW" },
  denver: { lat: 39.7392, lng: -104.9903, code: "DEN" },
  den: { lat: 39.8561, lng: -104.6737, code: "DEN" },
  austin: { lat: 30.2672, lng: -97.7431, code: "AUS" },
  aus: { lat: 30.1975, lng: -97.6664, code: "AUS" },
  toronto: { lat: 43.6532, lng: -79.3832, code: "YYZ" },
  yyz: { lat: 43.6777, lng: -79.6248, code: "YYZ" },
  sydney: { lat: -33.8688, lng: 151.2093, code: "SYD" },
  syd: { lat: -33.9399, lng: 151.1753, code: "SYD" },
};

function lookupKnownAirportOrCityCoords(query?: string | null): { lat: number; lng: number } | null {
  if (!query) return null;
  const qLower = query.toLowerCase().trim();
  for (const [key, val] of Object.entries(KNOWN_AIRPORT_OR_CITY_COORDS)) {
    if (qLower.includes(key) || key.includes(qLower)) {
      return { lat: val.lat, lng: val.lng };
    }
  }
  return null;
}

const DEFAULT_CENTER = { lat: 39.8283, lng: -98.5795 }; // Geographic center of USA

export default function TripMap({
  locations,
  selectedLocation,
  onSelectLocation,
  selectedDay,
  tripId = "default-trip",
  className = "w-full h-full",
  routePoints,
  routeDistance,
  routeDuration,
  tripType = "road_trip",
  startCityName,
  destinationCityName,
  preferredAirline,
  startCoords,
  destinationCoords,
}: TripMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<google.maps.Map | null>(null);
  const polylineRef = useRef<google.maps.Polyline | null>(null);
  const markersRef = useRef<google.maps.Marker[]>([]);
  const circlesRef = useRef<google.maps.Circle[]>([]);
  const currentRoutePointsRef = useRef<{ lat: number; lng: number }[] | null>(null);
  const flightPolylineRef = useRef<google.maps.Polyline | null>(null);
  const flightMarkersRef = useRef<google.maps.Marker[]>([]);
  const flightEndpointsRef = useRef<{ start: { lat: number; lng: number }; dest: { lat: number; lng: number } } | null>(null);
  const [flightActive, setFlightActive] = useState<boolean>(false);

  // Guard refs to prevent map fighting user gestures
  const hasFittedInitialBoundsRef = useRef<boolean>(false);
  const prevSelectedRef = useRef<TripLocation | null>(null);
  const prevSelectedDayRef = useRef<number | null | undefined>(undefined);
  const prevTripIdRef = useRef<string>(tripId);
  const prevLocationsLenRef = useRef<number>(locations.length);

  const apiKey = process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY;

  // Track map overview clustering threshold (< 14 for destination trips within cities, < 12 for road trips)
  const [isOverview, setIsOverview] = useState<boolean>(() => {
    const saved = getMapViewport(tripId);
    const threshold = tripType === "destination" ? 14 : 12;
    return (saved?.zoom ?? 5) < threshold;
  });

  // Re-enable initial auto-fit if the user switches trips or stop count changes
  useEffect(() => {
    if (prevTripIdRef.current !== tripId || prevLocationsLenRef.current !== locations.length) {
      prevTripIdRef.current = tripId;
      prevLocationsLenRef.current = locations.length;
      hasFittedInitialBoundsRef.current = false;
    }
  }, [tripId, locations.length]);

  // Calculate connected-component pin clusters dynamically scaled by road trip span
  const {
    isRoadTrip,
    clusters,
    combiningRadiusMiles,
    combinedClustersCount,
  } = React.useMemo(() => {
    return getRoadTripClusters(locations, tripType, routeDistance);
  }, [locations, tripType, routeDistance]);

  const hasMapData =
    locations.length > 0 ||
    Boolean(startCityName || destinationCityName || startCoords || destinationCoords);

  // React state for the initialized map instance ensures effects run immediately on mount
  const [mapInstance, setMapInstance] = useState<google.maps.Map | null>(null);
  const [loading, setLoading] = useState(Boolean(apiKey && hasMapData));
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

      // 0. Include flight endpoints if destination trip and not viewing a specific day
      if (flightEndpointsRef.current && selectedDay == null) {
        bounds.extend(flightEndpointsRef.current.start);
        bounds.extend(flightEndpointsRef.current.dest);
        hasCoordinates = true;
      }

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
      if (pointsToInclude && pointsToInclude.length > 0 && selectedDay == null) {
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
    },
    [mapInstance, locations, selectedDay]
  );

  // 1. Initialize Google Map with auth listener for RefererNotAllowedMapError
  useEffect(() => {
    if (!apiKey || !hasMapData) return;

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

            // 5. Lightweight essential UI controls & smooth direct gesture handling
            zoomControl: true,
            fullscreenControl: false,
            scaleControl: true,
            gestureHandling: "greedy",
          });

          mapRef.current = map;
          setMapInstance(map);

          map.addListener("zoom_changed", () => {
            const z = map.getZoom();
            if (z != null) {
              const threshold = tripType === "destination" ? 14 : 12;
              const nextIsOverview = z < threshold;
              setIsOverview((prev) => (prev !== nextIsOverview ? nextIsOverview : prev));
            }
          });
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
  }, [apiKey, tripId, hasMapData, tripType]);

  // 2. Render Custom Numbered Markers, Combined Road Trip Clusters & Sync Selection
  // When in large overview mode on road trips, nearby pins within scaled radius combine to a single pin
  useEffect(() => {
    const map = mapInstance ?? mapRef.current;
    if (!map || typeof window === "undefined" || !window.google?.maps) return;

    // Clear previous markers & circles
    markersRef.current.forEach((marker) => marker.setMap(null));
    markersRef.current = [];
    circlesRef.current.forEach((circle) => circle.setMap(null));
    circlesRef.current = [];

    const bounds = new window.google.maps.LatLngBounds();
    let validLocationsCount = 0;
    const isDestination = tripType === "destination";

    const renderIndividualStops = (stops: ClusteredStop[]) => {
      stops.forEach((stopItem) => {
        const pos = stopItem.coords;
        const loc = stopItem.loc;
        const originalIndex = stopItem.originalIndex;

        bounds.extend(pos);
        validLocationsCount++;

        const hasSelection = Boolean(selectedLocation);
        const isSelected = selectedLocation?.id === loc.id;

        let pinFillColor = "#f59e0b";
        let pinFillOpacity = 1;
        let pinStrokeColor = "#ffffff";
        let pinStrokeWeight = 2;
        let pinScale = 1.3;
        let pinZIndex = 10;
        let labelColor = "#ffffff";

        if (hasSelection) {
          if (isSelected) {
            pinFillColor = "#d97706";
            pinFillOpacity = 1;
            pinStrokeColor = "#ffffff";
            pinStrokeWeight = 2.5;
            pinScale = 1.6;
            pinZIndex = 100;
            labelColor = "#ffffff";
          } else {
            pinFillColor = "#94a3b8";
            pinFillOpacity = 0.75;
            pinStrokeColor = "#e2e8f0";
            pinStrokeWeight = 1.5;
            pinScale = 1.15;
            pinZIndex = 1;
            labelColor = "#f8fafc";
          }
        }

        const marker = new window.google.maps.Marker({
          position: pos,
          map,
          title: loc.name,
          zIndex: pinZIndex,
          label: {
            text: String(originalIndex + 1),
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
    };

    const isDayFiltered = selectedDay != null;

    clusters.forEach((cluster) => {
      // When a specific day is selected, remove overview circles and show individual pins directly
      if (isDayFiltered) {
        renderIndividualStops(cluster.stops);
        return;
      }

      // 1. Destination trip cluster: use a density circle that shows the number of pins inside in overview,
      // and when zoomed in changes to the individual smaller pins
      if (isDestination && cluster.isCluster) {
        cluster.stops.forEach((s) => {
          bounds.extend(s.coords);
          validLocationsCount++;
        });

        const isAnyInClusterSelected = selectedLocation
          ? cluster.stops.some((s) => s.loc.id === selectedLocation.id)
          : false;

        // Draw large geographic circle area on the map to indicate density
        const densityCircle = new window.google.maps.Circle({
          center: cluster.centroid,
          radius: cluster.radiusMeters || 600,
          map,
          fillColor: isAnyInClusterSelected ? "#d97706" : "#f59e0b",
          fillOpacity: isAnyInClusterSelected ? 0.28 : isOverview ? 0.20 : 0.13,
          strokeColor: isAnyInClusterSelected ? "#b45309" : "#d97706",
          strokeOpacity: isAnyInClusterSelected ? 0.9 : 0.75,
          strokeWeight: isAnyInClusterSelected ? 2.5 : 2,
          clickable: true,
          zIndex: 2,
        });

        densityCircle.addListener("click", () => {
          const clusterBounds = new window.google.maps.LatLngBounds();
          cluster.stops.forEach((s) => clusterBounds.extend(s.coords));
          map.fitBounds(clusterBounds, { top: 60, bottom: 60, left: 60, right: 60 });
          window.google.maps.event.addListenerOnce(map, "idle", () => {
            if ((map.getZoom() ?? 0) < 15) map.setZoom(15);
          });
          onSelectLocation?.(cluster.stops[0].loc);
        });

        circlesRef.current.push(densityCircle);

        // When in overview, render only the circular count badge at the center (no pin) showing the number of stops
        if (isOverview) {
          const countText = String(cluster.stops.length);

          const circleMarker = new window.google.maps.Marker({
            position: cluster.centroid,
            map,
            title: `${cluster.stops.length} locations in this area: ${cluster.stops
              .map((s) => s.loc.name)
              .join(" · ")} (Click or zoom in to view individual stops)`,
            zIndex: isAnyInClusterSelected ? 120 : 40,
            label: {
              text: countText,
              color: "#ffffff",
              fontWeight: "bold",
              fontSize: "13px",
            },
            icon: {
              path: window.google.maps.SymbolPath.CIRCLE,
              scale: isAnyInClusterSelected ? 22 : 19,
              fillColor: isAnyInClusterSelected ? "#d97706" : "#f59e0b",
              fillOpacity: 1,
              strokeColor: "#ffffff",
              strokeWeight: 3.5,
            },
          });

          circleMarker.addListener("click", () => {
            const clusterBounds = new window.google.maps.LatLngBounds();
            cluster.stops.forEach((s) => clusterBounds.extend(s.coords));
            map.fitBounds(clusterBounds, { top: 60, bottom: 60, left: 60, right: 60 });
            window.google.maps.event.addListenerOnce(map, "idle", () => {
              if ((map.getZoom() ?? 0) < 15) map.setZoom(15);
            });
            onSelectLocation?.(cluster.stops[0].loc);
          });

          markersRef.current.push(circleMarker);
        } else {
          // Zoomed in: show individual smaller pins inside the density circle
          renderIndividualStops(cluster.stops);
        }
      } else if (isRoadTrip && cluster.isCluster && isOverview) {
        // 2. Road trip cluster in overview: display a circle showing the number of pins inside
        cluster.stops.forEach((s) => {
          bounds.extend(s.coords);
          validLocationsCount++;
        });

        const isAnyInClusterSelected = selectedLocation
          ? cluster.stops.some((s) => s.loc.id === selectedLocation.id)
          : false;

        const countText = String(cluster.stops.length);

        const clusterMarker = new window.google.maps.Marker({
          position: cluster.centroid,
          map,
          title: `${cluster.stops.length} locations in this area: ${cluster.stops
            .map((s) => s.loc.name)
            .join(" · ")} (Click or zoom in to view individual stops)`,
          zIndex: isAnyInClusterSelected ? 120 : 40,
          label: {
            text: countText,
            color: "#ffffff",
            fontWeight: "bold",
            fontSize: "13px",
          },
          icon: {
            path: window.google.maps.SymbolPath.CIRCLE,
            scale: isAnyInClusterSelected ? 22 : 19,
            fillColor: isAnyInClusterSelected ? "#d97706" : "#f59e0b",
            fillOpacity: 1,
            strokeColor: "#ffffff",
            strokeWeight: 3.5,
          },
        });

        clusterMarker.addListener("click", () => {
          // Zoom smoothly into destination to reveal the individual stops
          const clusterBounds = new window.google.maps.LatLngBounds();
          cluster.stops.forEach((s) => clusterBounds.extend(s.coords));
          map.fitBounds(clusterBounds, { top: 60, bottom: 60, left: 60, right: 60 });

          window.google.maps.event.addListenerOnce(map, "idle", () => {
            if ((map.getZoom() ?? 0) < 14) {
              map.setZoom(14);
            }
          });

          onSelectLocation?.(cluster.stops[0].loc);
        });

        markersRef.current.push(clusterMarker);
      } else {
        // 3. Individual pins (single stop or unclustered when zoomed into destination)
        renderIndividualStops(cluster.stops);
      }
    });

    // Auto-frame map only on initial load to encompass all stops if bounds not empty
    if (validLocationsCount > 0 && !selectedLocation && !hasFittedInitialBoundsRef.current) {
      fitMapToRouteAndPins();
      hasFittedInitialBoundsRef.current = true;
    }

    return () => {
      markersRef.current.forEach((marker) => marker.setMap(null));
      markersRef.current = [];
      circlesRef.current.forEach((circle) => circle.setMap(null));
      circlesRef.current = [];
    };
  }, [
    mapInstance,
    clusters,
    isRoadTrip,
    isOverview,
    selectedLocation,
    onSelectLocation,
    fitMapToRouteAndPins,
    tripType,
    selectedDay,
  ]);

  // 3. Pan to selected location when clicked, or re-fit route when deselected
  useEffect(() => {
    const map = mapInstance ?? mapRef.current;
    if (!map) return;

    if (selectedLocation) {
      const coords = getNormalizedCoords(selectedLocation);
      if (coords) {
        map.panTo(coords);
        // Zoom in directly to street-level pin view (zoom 16)
        map.setZoom(16);
      }
    } else if (prevSelectedRef.current !== null) {
      // When deselected, automatically re-frame the full trip
      fitMapToRouteAndPins();
    }
    prevSelectedRef.current = selectedLocation ?? null;
  }, [mapInstance, selectedLocation, fitMapToRouteAndPins]);

  // Re-fit map bounds cleanly when switching between days or resetting to all days
  useEffect(() => {
    const map = mapInstance ?? mapRef.current;
    if (!map) return;

    if (prevSelectedDayRef.current !== undefined && prevSelectedDayRef.current !== selectedDay) {
      if (!selectedLocation && locations.length > 0) {
        fitMapToRouteAndPins();
      }
    }
    prevSelectedDayRef.current = selectedDay;
  }, [selectedDay, mapInstance, selectedLocation, locations, fitMapToRouteAndPins]);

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

    // If destination trip or fewer than 2 stops, remove polyline and skip driving route
    if (tripType === "destination" || validStops.length < 2) {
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

      // Automatically frame all pins and the route line on initial load
      if (!selectedLocation && !hasFittedInitialBoundsRef.current) {
        fitMapToRouteAndPins(points);
        hasFittedInitialBoundsRef.current = true;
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
  }, [mapInstance, locations, selectedLocation, fitMapToRouteAndPins, routePoints, routeDistance, routeDuration, tripType]);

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

  // 6. Draw Mock Flight Path for Destination Trips (departure location -> primary destination)
  useEffect(() => {
    const map = mapInstance ?? mapRef.current;
    if (!map || typeof window === "undefined" || !window.google?.maps) return;

    // Clean up previous flight polyline & markers
    if (flightPolylineRef.current) {
      flightPolylineRef.current.setMap(null);
      flightPolylineRef.current = null;
    }
    flightMarkersRef.current.forEach((m) => m.setMap(null));
    flightMarkersRef.current = [];
    flightEndpointsRef.current = null;

    if (tripType !== "destination" || selectedDay != null) {
      queueMicrotask(() => setFlightActive(false));
      return;
    }

    if (!startCityName && !startCoords) {
      queueMicrotask(() => setFlightActive(false));
      return;
    }

    let isCancelled = false;

    async function setupFlightPath() {
      if (!map || typeof window === "undefined" || !window.google?.maps) return;

      // 1. Resolve destination coords (from props, locations list, or destinationCityName)
      let resolvedDestCoords: { lat: number; lng: number } | null = destinationCoords ?? null;
      if (!resolvedDestCoords && locations.length > 0) {
        resolvedDestCoords = getNormalizedCoords(locations[0]);
      }
      if (!resolvedDestCoords && destinationCityName) {
        resolvedDestCoords = lookupKnownAirportOrCityCoords(destinationCityName);
        if (!resolvedDestCoords && window.google?.maps?.Geocoder) {
          try {
            const geocoder = new window.google.maps.Geocoder();
            const res = await geocoder.geocode({ address: destinationCityName });
            if (res.results?.[0]?.geometry?.location) {
              resolvedDestCoords = {
                lat: res.results[0].geometry.location.lat(),
                lng: res.results[0].geometry.location.lng(),
              };
            }
          } catch {
            // Geocoder failure ignored
          }
        }
      }

      // 2. Resolve departure coords (from props, known airport dictionary, or Google geocoder)
      let resolvedStartCoords: { lat: number; lng: number } | null = startCoords ?? null;
      if (!resolvedStartCoords && startCityName) {
        resolvedStartCoords = lookupKnownAirportOrCityCoords(startCityName);
        if (!resolvedStartCoords && window.google?.maps?.Geocoder) {
          try {
            const geocoder = new window.google.maps.Geocoder();
            const res = await geocoder.geocode({ address: startCityName });
            if (res.results?.[0]?.geometry?.location) {
              resolvedStartCoords = {
                lat: res.results[0].geometry.location.lat(),
                lng: res.results[0].geometry.location.lng(),
              };
            }
          } catch {
            // Geocoder failure ignored
          }
        }
      }

      if (isCancelled || !resolvedStartCoords || !resolvedDestCoords) return;

      flightEndpointsRef.current = {
        start: resolvedStartCoords,
        dest: resolvedDestCoords,
      };

      // Dotted geodesic flight line (curved great-circle arc over Earth)
      // Future-proof: Easily transitions to real airport IATA coordinate pairs
      const flightLineSymbol = {
        path: window.google.maps.SymbolPath.CIRCLE,
        fillOpacity: 1,
        fillColor: "#0284c7", // Sky Blue
        strokeColor: "#0284c7",
        strokeWeight: 1,
        scale: 3,
      };

      const flightPolyline = new window.google.maps.Polyline({
        path: [resolvedStartCoords, resolvedDestCoords],
        geodesic: true, // Curves along great circle
        strokeOpacity: 0, // Transparent baseline
        icons: [
          {
            icon: flightLineSymbol,
            offset: "0",
            repeat: "14px",
          },
        ],
        map,
      });
      flightPolylineRef.current = flightPolyline;

      // Departure marker at starting location
      const departureMarker = new window.google.maps.Marker({
        position: resolvedStartCoords,
        map,
        title: `🛫 Departure: ${startCityName || "Start Location"}${preferredAirline ? ` · ${preferredAirline}` : ""}`,
        zIndex: 120,
        label: {
          text: "🛫",
          fontSize: "14px",
        },
        icon: {
          path: "M12 0C7.03 0 3 4.03 3 9c0 5.25 7.15 13.9 8.21 15.16a1 1 0 0 0 1.58 0C13.85 22.9 21 14.25 21 9c0-4.97-4.03-9-9-9Z",
          fillColor: "#0284c7",
          fillOpacity: 1,
          strokeColor: "#ffffff",
          strokeWeight: 2,
          scale: 1.4,
          anchor: new window.google.maps.Point(12, 24),
          labelOrigin: new window.google.maps.Point(12, 9),
        },
      });

      const infoWindow = new window.google.maps.InfoWindow({
        content: `
          <div style="font-family: inherit; padding: 4px; font-size: 12px; line-height: 1.4;">
            <div style="font-weight: 700; color: #0284c7;">
              🛫 Departure Point
            </div>
            <div style="font-size: 13px; font-weight: 600; margin-top: 2px; color: #0f172a;">
              ${startCityName || "Start Location"}
            </div>
            <div style="font-size: 11px; color: #64748b; margin-top: 3px;">
              Flight to: ${destinationCityName || locations[0]?.name || "Destination"}
            </div>
            ${preferredAirline ? `<div style="font-size: 11px; color: #0284c7; margin-top: 2px; font-weight: 500;">Airline: ${preferredAirline}</div>` : ""}
            <div style="font-size: 10px; color: #94a3b8; margin-top: 4px; font-style: italic;">
              Mock flight path · Real airport IATA routing coming soon
            </div>
          </div>
        `,
      });

      departureMarker.addListener("click", () => {
        infoWindow.open(map, departureMarker);
      });

      flightMarkersRef.current.push(departureMarker);
      queueMicrotask(() => setFlightActive(true));

      // Auto-fit to show entire flight corridor on initial load
      if (!selectedLocation && !hasFittedInitialBoundsRef.current) {
        fitMapToRouteAndPins();
        hasFittedInitialBoundsRef.current = true;
      }
    }

    setupFlightPath();

    return () => {
      isCancelled = true;
      queueMicrotask(() => setFlightActive(false));
      if (flightPolylineRef.current) {
        flightPolylineRef.current.setMap(null);
        flightPolylineRef.current = null;
      }
      flightMarkersRef.current.forEach((m) => m.setMap(null));
      flightMarkersRef.current = [];
    };
  }, [
    mapInstance,
    tripType,
    startCityName,
    destinationCityName,
    preferredAirline,
    startCoords,
    destinationCoords,
    locations,
    selectedLocation,
    fitMapToRouteAndPins,
    selectedDay,
  ]);

  if (!hasMapData) {
    return (
      <div className={`flex flex-col items-center justify-center bg-surface text-muted p-6 text-center select-none ${className}`}>
        <div className="w-12 h-12 rounded-full bg-border/40 flex items-center justify-center mb-3 text-muted">
          <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l4.553 2.276A1 1 0 0021 18.382V7.618a1 1 0 00-.553-.894L15 4m0 13V4m0 0L9 7" />
          </svg>
        </div>
        <p className="text-sm font-semibold text-ink">No map data</p>
        <p className="text-xs text-muted mt-1 max-w-xs">
          Your route and stop locations will appear here once loaded.
        </p>
      </div>
    );
  }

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
              {isRoadTrip && combinedClustersCount > 0 && (
                <span className="ml-2 text-amber text-[10px] lowercase font-normal">
                  ({combinedClustersCount} destination cluster{combinedClustersCount > 1 ? "s" : ""} combined on overview)
                </span>
              )}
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

      {/* Route Badge, Flight Badge & Cache Status */}
      {!loading && !error && (
        <div className="absolute top-3 left-3 flex items-center gap-2 z-10 flex-wrap">
          {tripType === "destination" && flightActive && (
            <div className="bg-panel/90 backdrop-blur border border-sky-300 dark:border-sky-800 px-3 py-1 rounded-full shadow-sm text-[11px] font-medium text-sky-700 dark:text-sky-300 flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-sky-500 animate-pulse" />
              <span>
                🛫 Flight: {startCityName?.split(",")[0]} → {destinationCityName?.split(",")[0] || locations[0]?.name?.split(",")[0] || "Destination"}
              </span>
              {preferredAirline && (
                <>
                  <span className="text-muted">•</span>
                  <span className="font-semibold text-ink">{preferredAirline}</span>
                </>
              )}
            </div>
          )}
          {routeInfo && (
            <div className="bg-panel/90 backdrop-blur border border-border px-3 py-1 rounded-full shadow-sm text-[11px] font-medium text-ink">
              {routeInfo.distance && <span>{routeInfo.distance}</span>}
              {routeInfo.distance && routeInfo.duration && <span className="mx-1 text-muted">•</span>}
              {routeInfo.duration && <span className="text-muted">{routeInfo.duration} drive</span>}
            </div>
          )}
          {isRoadTrip && combinedClustersCount > 0 && isOverview && (
            <div className="bg-panel/90 backdrop-blur border border-border px-2.5 py-1 rounded-full shadow-sm text-[10px] font-medium text-muted flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-amber" />
              <span>
                {combinedClustersCount} destination cluster{combinedClustersCount > 1 ? "s" : ""} combined ({combiningRadiusMiles.toFixed(0)}mi radius)
              </span>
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

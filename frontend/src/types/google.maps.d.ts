// Type declarations for Google Maps JavaScript API without external package dependency

declare namespace google {
  export namespace maps {
    export function importLibrary(libraryName: string): Promise<unknown>;

    export class Map {
      constructor(mapDiv: HTMLElement, opts?: MapOptions);
      panTo(latLng: LatLng | LatLngLiteral): void;
      setCenter(latLng: LatLng | LatLngLiteral): void;
      setZoom(zoom: number): void;
      getCenter(): LatLng | undefined;
      getZoom(): number | undefined;
      fitBounds(bounds: LatLngBounds | LatLngBoundsLiteral, padding?: number | Padding): void;
      addListener(eventName: string, handler: (...args: unknown[]) => void): MapsEventListener;
    }

    export namespace event {
      export function addListener(instance: unknown, eventName: string, handler: (...args: unknown[]) => void): MapsEventListener;
      export function addListenerOnce(instance: unknown, eventName: string, handler: (...args: unknown[]) => void): MapsEventListener;
      export function removeListener(listener: MapsEventListener): void;
      export function clearListeners(instance: unknown, eventName: string): void;
    }

    export interface MapOptions {
      center?: LatLng | LatLngLiteral;
      zoom?: number;
      mapId?: string;
      mapTypeId?: string;
      tilt?: number;
      rotateControl?: boolean;
      clickableIcons?: boolean;
      scaleControl?: boolean;
      disableDefaultUI?: boolean;
      zoomControl?: boolean;
      mapTypeControl?: boolean;
      streetViewControl?: boolean;
      fullscreenControl?: boolean;
      gestureHandling?: string;
      styles?: MapTypeStyle[];
    }

    export interface MapTypeStyle {
      featureType?: string;
      elementType?: string;
      stylers?: object[];
    }

    export interface Padding {
      top?: number;
      right?: number;
      bottom?: number;
      left?: number;
    }

    export class LatLng {
      constructor(lat: number, lng: number);
      lat(): number;
      lng(): number;
    }

    export interface LatLngLiteral {
      lat: number;
      lng: number;
    }

    export class LatLngBounds {
      constructor(sw?: LatLng | LatLngLiteral, ne?: LatLng | LatLngLiteral);
      extend(point: LatLng | LatLngLiteral): LatLngBounds;
      isEmpty(): boolean;
      getCenter(): LatLng;
    }

    export interface LatLngBoundsLiteral {
      east: number;
      north: number;
      south: number;
      west: number;
    }

    export class Marker {
      constructor(opts?: MarkerOptions);
      setMap(map: Map | null): void;
      setPosition(latLng: LatLng | LatLngLiteral | null): void;
      setTitle(title: string): void;
      setIcon(icon: string | Icon | Symbol): void;
      setLabel(label: string | MarkerLabel): void;
      setZIndex(zIndex: number): void;
      addListener(eventName: string, handler: (...args: unknown[]) => void): MapsEventListener;
    }

    export interface MarkerOptions {
      position?: LatLng | LatLngLiteral;
      map?: Map;
      title?: string;
      icon?: string | Icon | Symbol;
      label?: string | MarkerLabel;
      zIndex?: number;
      animation?: unknown;
    }

    export interface Icon {
      url: string;
      scaledSize?: Size;
      size?: Size;
      origin?: Point;
      anchor?: Point;
      labelOrigin?: Point;
    }

    export enum SymbolPath {
      BACK_CLOSED_ARROW = 0,
      BACK_OPEN_ARROW = 1,
      CIRCLE = 2,
      FORWARD_CLOSED_ARROW = 3,
      FORWARD_OPEN_ARROW = 4,
    }

    export interface Symbol {
      path: SymbolPath | string | unknown;
      fillColor?: string;
      fillOpacity?: number;
      strokeColor?: string;
      strokeWeight?: number;
      scale?: number;
      anchor?: Point;
      labelOrigin?: Point;
    }

    export interface MarkerLabel {
      text: string;
      color?: string;
      fontFamily?: string;
      fontSize?: string;
      fontWeight?: string;
    }

    export class Size {
      constructor(width: number, height: number);
      width: number;
      height: number;
    }

    export class Point {
      constructor(x: number, y: number);
      x: number;
      y: number;
    }

    export interface MapsEventListener {
      remove(): void;
    }

    export enum TravelMode {
      DRIVING = "DRIVING",
      BICYCLING = "BICYCLING",
      TRANSIT = "TRANSIT",
      WALKING = "WALKING",
    }

    export enum DirectionsStatus {
      OK = "OK",
      NOT_FOUND = "NOT_FOUND",
      ZERO_RESULTS = "ZERO_RESULTS",
      MAX_WAYPOINTS_EXCEEDED = "MAX_WAYPOINTS_EXCEEDED",
      INVALID_REQUEST = "INVALID_REQUEST",
      OVER_QUERY_LIMIT = "OVER_QUERY_LIMIT",
      REQUEST_DENIED = "REQUEST_DENIED",
      UNKNOWN_ERROR = "UNKNOWN_ERROR",
    }

    export class DirectionsService {
      route(
        request: DirectionsRequest,
        callback?: (result: DirectionsResult | null, status: DirectionsStatus) => void
      ): Promise<DirectionsResult>;
    }

    export interface DirectionsRequest {
      origin: string | LatLng | LatLngLiteral;
      destination: string | LatLng | LatLngLiteral;
      travelMode: TravelMode;
      waypoints?: DirectionsWaypoint[];
      optimizeWaypoints?: boolean;
      avoidHighways?: boolean;
      avoidTolls?: boolean;
    }

    export interface DirectionsWaypoint {
      location: string | LatLng | LatLngLiteral;
      stopover?: boolean;
    }

    export class DirectionsRenderer {
      constructor(opts?: DirectionsRendererOptions);
      setMap(map: Map | null): void;
      setDirections(directions: DirectionsResult | null): void;
      setOptions(options: DirectionsRendererOptions): void;
      getDirections(): DirectionsResult | null;
    }

    export interface DirectionsRendererOptions {
      map?: Map;
      directions?: DirectionsResult;
      suppressMarkers?: boolean;
      preserveViewport?: boolean;
      polylineOptions?: PolylineOptions;
    }

    export class Polyline {
      constructor(opts?: PolylineOptions);
      setMap(map: Map | null): void;
      setPath(path: (LatLng | LatLngLiteral)[]): void;
      getPath(): { getArray(): LatLng[] };
      setOptions(options: PolylineOptions): void;
    }

    export interface PolylineIcon {
      icon?: Symbol | Icon;
      offset?: string;
      repeat?: string;
    }

    export interface PolylineOptions {
      path?: (LatLng | LatLngLiteral)[];
      strokeColor?: string;
      strokeOpacity?: number;
      strokeWeight?: number;
      icons?: PolylineIcon[];
      map?: Map;
      zIndex?: number;
      geodesic?: boolean;
    }

    export class Circle {
      constructor(opts?: CircleOptions);
      setMap(map: Map | null): void;
      setCenter(center: LatLng | LatLngLiteral): void;
      setRadius(radius: number): void;
      setOptions(options: CircleOptions): void;
      getCenter(): LatLng | undefined;
      getRadius(): number;
      addListener(eventName: string, handler: (...args: unknown[]) => void): MapsEventListener;
    }

    export interface CircleOptions {
      center?: LatLng | LatLngLiteral;
      radius?: number;
      fillColor?: string;
      fillOpacity?: number;
      strokeColor?: string;
      strokeOpacity?: number;
      strokeWeight?: number;
      map?: Map;
      zIndex?: number;
      clickable?: boolean;
    }

    export class InfoWindow {
      constructor(opts?: InfoWindowOptions);
      open(map: Map, anchor?: unknown): void;
      close(): void;
      setContent(content: string | Node): void;
    }

    export interface InfoWindowOptions {
      content?: string | Node;
      position?: LatLng | LatLngLiteral;
      zIndex?: number;
    }

    export class Geocoder {
      geocode(
        request: GeocoderRequest,
        callback?: (results: GeocoderResult[] | null, status: string) => void
      ): Promise<GeocoderResponse>;
    }

    export interface GeocoderRequest {
      address?: string;
      location?: LatLng | LatLngLiteral;
      placeId?: string;
    }

    export interface GeocoderResponse {
      results: GeocoderResult[];
    }

    export interface GeocoderResult {
      geometry: {
        location: LatLng;
      };
      formatted_address?: string;
      place_id?: string;
    }

    export namespace geometry {
      export namespace encoding {
        export function decodePath(encodedPath: string): LatLng[];
      }
    }

    export interface DirectionsResult {
      routes: DirectionsRoute[];
      geocoded_waypoints?: unknown[];
    }

    export interface DirectionsRoute {
      legs: DirectionsLeg[];
      overview_polyline: string;
      overview_path?: LatLng[];
      bounds?: LatLngBounds;
      copyrights?: string;
      summary?: string;
      warnings?: string[];
      waypoint_order?: number[];
    }

    export interface DirectionsLeg {
      distance?: { text: string; value: number };
      duration?: { text: string; value: number };
      end_address?: string;
      end_location?: LatLng;
      start_address?: string;
      start_location?: LatLng;
      steps?: unknown[];
    }
  }
}

interface Window {
  google?: typeof google;
  gm_authFailure?: () => void;
}

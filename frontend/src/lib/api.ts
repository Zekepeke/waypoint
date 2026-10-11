import { auth } from "@/lib/firebase";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export type AuthProvider = "password" | "google.com";

const AUTH_PROVIDER_LABELS: Record<AuthProvider, string> = { password: "Email", "google.com": "Google" };

/** Human-readable name for how the user signs in. */
export function authProviderLabel(provider: AuthProvider): string {
  return AUTH_PROVIDER_LABELS[provider];
}

/** The app profile from the class diagram. Separate from the Firebase Auth user. */
export interface User {
  userId: string;
  username: string;
  email: string;
  profilePictureUrl: string | null;
  authProvider: AuthProvider;
}

/** Wire shape of the backend's UserOut. */
interface UserResponse {
  uid: string;
  username: string;
  email: string;
  authProvider: AuthProvider;
  photoUrl: string | null;
  createdAt: string;
}

function toUser(res: UserResponse): User {
  return {
    userId: res.uid,
    username: res.username,
    email: res.email,
    profilePictureUrl: res.photoUrl,
    authProvider: res.authProvider,
  };
}

/** The backend's error envelope: {"error": {"code", "message", "field"?}}. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly field: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** The backend rejected the request's token (401): missing, invalid or expired. */
export class UnauthorizedError extends ApiError {
  constructor(code: string, message: string) {
    super(401, code, message);
    this.name = "UnauthorizedError";
  }
}

/** The signed-in user's fresh ID token, read at request time. Null when signed out or the refresh fails. */
async function currentToken(): Promise<string | null> {
  try {
    return (await auth.currentUser?.getIdToken()) ?? null;
  } catch {
    return null;
  }
}

async function request<T>(path: string, init: RequestInit = {}, explicitToken?: string): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  const token = explicitToken ?? (await currentToken());
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const res = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  if (res.ok) {
    if (res.status === 204 || res.headers.get("content-length") === "0") {
      return undefined as T;
    }
    return (await res.json()) as T;
  }

  let body: { error?: { code?: string; message?: string; field?: string | null } } = {};
  try {
    body = await res.json();
  } catch {
    // Non-JSON error (e.g. a proxy 502): fall through to the generic error below.
  }
  const code = body.error?.code ?? "INTERNAL_ERROR";
  const message = body.error?.message ?? "Something went wrong. Please try again.";
  if (res.status === 401) throw new UnauthorizedError(code, message);
  throw new ApiError(res.status, code, message, body.error?.field ?? null);
}

export async function createProfile(username: string): Promise<User> {
  const res = await request<UserResponse>("/user", { method: "POST", body: JSON.stringify({ username }) });
  return toUser(res);
}

/** The caller's profile, or null when they are signed in but have not created one yet. */
export async function getMe(): Promise<User | null> {
  try {
    return toUser(await request<UserResponse>("/user/me", { method: "GET" }));
  } catch (err) {
    if (err instanceof ApiError && err.status === 404 && err.code === "PROFILE_INCOMPLETE") {
      return null;
    }
    throw err;
  }
}

export async function isUsernameAvailable(username: string): Promise<boolean> {
  const res = await request<{ available: boolean }>(
    `/usernames/${encodeURIComponent(username)}/available`,
  );
  return res.available;
}

export type TripType = "destination" | "road_trip";
export type Pace = "relaxed" | "moderate" | "packed";
export type Visibility = "private" | "link" | "public";

export interface StopInput {
  placeId: string;
  name: string;
}

export interface TripPreferencesPayload {
  budget?: number;
  pace?: Pace;
  styles?: string[];
  tripStyles?: string[];
  maxOffPathMiles?: number;
  preferredAirline?: string | null;
  preferredHotel?: string | null;
  suggestHotels?: boolean;
  suggestTransport?: boolean;
  maxDriveHoursPerDay?: number;
  dailyDrivingDistance?: number;
  stopFrequency?: "few" | "some" | "many";
  detourKm?: number;
  roundTrip?: boolean;
  isRoundTrip?: boolean;
  routeStyle?: "fastest" | "scenic";
}

export interface LocationOptionItem {
  placeId: string;
  name: string;
  description: string;
  types?: string[];
}

export interface LocationOptionsResponse {
  items: LocationOptionItem[];
}

export async function fetchLocationAutocomplete(
  query: string,
  token?: string
): Promise<LocationOptionItem[]> {
  if (!query || query.trim().length < 2) return [];
  try {
    const res = await request<LocationOptionsResponse>(
      `/locations/autocomplete?q=${encodeURIComponent(query.trim())}`,
      { method: "GET" },
      token
    );
    return res.items ?? [];
  } catch (err) {
    console.warn("Location autocomplete request failed:", err);
    return [];
  }
}

/** A real photo of a specific place, with the credit its license requires; all nulls when there's none. */
export interface PlacePhoto {
  imageUrl: string | null;
  source: "wikimedia" | "mapillary" | null;
  credit: string | null;
  creditUrl: string | null;
}

const placePhotoRequests = new Map<string, Promise<PlacePhoto | null>>();
const placePhotosFound = new Map<string, PlacePhoto>();

function placePhotoKey(name: string, lat: number, lng: number): string {
  return `${name.trim().toLowerCase()}|${lat.toFixed(4)},${lng.toFixed(4)}`;
}

/** Starts downloading an image so a card showing it later paints at once from the browser cache. */
function warmImage(url: string): void {
  if (typeof window === "undefined") return;
  const img = new Image();
  img.decoding = "async";
  img.src = url;
}

/** The photo already looked up for this place (undefined while it hasn't been), so a card can show it on its first render. */
export function peekPlacePhoto(name: string, lat: number, lng: number): PlacePhoto | undefined {
  return placePhotosFound.get(placePhotoKey(name, lat, lng));
}

/**
 * Photo for a plan card (Wikimedia Commons, else a Mapillary street-level photo). Shared by every card asking
 * about the same place; a failed request is forgotten so a later card can try again. Null on any failure.
 * A photo that's found starts downloading straight away, before any card shows it.
 */
export function fetchPlacePhoto(name: string, lat: number, lng: number): Promise<PlacePhoto | null> {
  const key = placePhotoKey(name, lat, lng);
  const pending = placePhotoRequests.get(key);
  if (pending) return pending;
  const params = new URLSearchParams({ name: name.trim(), lat: String(lat), lng: String(lng) });
  const lookup = request<PlacePhoto>(`/locations/place-photo?${params}`)
    .then((photo) => {
      placePhotosFound.set(key, photo);
      if (photo.imageUrl) warmImage(photo.imageUrl);
      return photo;
    })
    .catch((err: unknown) => {
      console.warn("Place photo lookup failed:", err);
      placePhotoRequests.delete(key);
      return null;
    });
  placePhotoRequests.set(key, lookup);
  return lookup;
}

/**
 * Looks up the photos of every place in a plan at once, as soon as the plan loads, so cards that aren't on
 * screen yet (other days, collapsed panels, the stop detail view) already have theirs when they appear, just
 * like places that came with a Wikipedia image. Places with their own image are skipped.
 */
export function prefetchPlacePhotos(
  places: ReadonlyArray<{ name: string; lat?: number | null; lng?: number | null; imageUrl?: string | null }>
): void {
  for (const place of places) {
    if (place.imageUrl || place.lat == null || place.lng == null) continue;
    if (!Number.isFinite(place.lat) || !Number.isFinite(place.lng)) continue;
    void fetchPlacePhoto(place.name, place.lat, place.lng);
  }
}

export async function fetchLocationPhoto(
  query: string,
  lat?: number,
  lng?: number,
  token?: string
): Promise<string | null> {
  if (!query || query.trim().length === 0) return null;
  try {
    let path = `/locations/photo?query=${encodeURIComponent(query.trim())}`;
    if (lat !== undefined && lng !== undefined) {
      path += `&lat=${lat}&lng=${lng}`;
    }
    const res = await request<{ imageUrl: string | null }>(
      path,
      { method: "GET" },
      token
    );
    return res.imageUrl;
  } catch (err) {
    console.warn("Location photo fetch failed:", err);
    return null;
  }
}

export interface PlaceSearchResult {
  id: string;
  name: string;
  formattedAddress?: string | null;
  latitude?: number | null;
  longitude?: number | null;
}

/** Free-text place search (OpenStreetMap via the backend). Signed-in users only; [] on any failure. */
export async function searchPlaces(query: string): Promise<PlaceSearchResult[]> {
  if (!query.trim()) return [];
  try {
    return await request<PlaceSearchResult[]>(`/places/search?query=${encodeURIComponent(query.trim())}`);
  } catch (err) {
    console.warn("Place search failed:", err);
    return [];
  }
}

export interface DrivingRoute {
  distanceText?: string;
  durationText?: string;
  overviewPolyline?: string;
  points?: { lat: number; lng: number }[];
}

/** Driving route through the stops in order, computed by the backend. Signed-in users only. */
export async function computeDrivingRoute(
  stops: { latitude: number; longitude: number }[]
): Promise<DrivingRoute | null> {
  return request<DrivingRoute | null>("/places/route", { method: "POST", body: JSON.stringify({ stops }) });
}

/** A specific place the trip must include (story 19), picked from searchMustVisitPlaces. */
export interface MustVisitPlace {
  placeId: string;
  name: string;
  address?: string | null;
  location?: { lat: number; lng: number } | null;
  types?: string[];
  primaryType?: string | null;
  addedBy?: string | null;
  /** Where it sits on the trip, e.g. "In Barcelona" (shown in the picker; not stored by the backend). */
  hint?: string | null;
}

/** A must-visit as the backend stores it (the picker-only `hint` left out). */
export function toStoredMustVisit(place: MustVisitPlace): MustVisitPlace {
  return {
    placeId: place.placeId,
    name: place.name,
    address: place.address ?? null,
    location: place.location ?? null,
    types: place.types ?? [],
    primaryType: place.primaryType ?? null,
    addedBy: place.addedBy ?? null,
  };
}

/** The trip a must-visit search is for: the same stops generation will use. */
export interface MustVisitTripContext {
  tripType: TripType;
  stops: StopInput[];
  roundTrip?: boolean;
  detourKm?: number;
}

export interface MustVisitOption {
  placeId: string;
  name: string;
  address?: string | null;
  location: { lat: number; lng: number };
  types: string[];
  primaryType?: string | null;
  hint: string;
}

export interface MustVisitOutside {
  placeId: string;
  name: string;
  address?: string | null;
  reason: string;
}

export interface MustVisitSearchResult {
  items: MustVisitOption[];
  outside: MustVisitOutside[];
}

export interface MustVisitCheck {
  placeId: string;
  ok: boolean;
  hint?: string | null;
  reason?: string | null;
}

/** Most must-visit places a trip can hold (backend: must_visit.max_places). */
export const MAX_MUST_VISIT = 15;

/** Places matching `query` on this trip, plus matches elsewhere with why they don't fit. */
export function searchMustVisitPlaces(
  context: MustVisitTripContext,
  query: string,
  token?: string,
): Promise<MustVisitSearchResult> {
  return request<MustVisitSearchResult>(
    "/locations/must-visit/search",
    { method: "POST", body: JSON.stringify({ ...context, q: query.trim() }) },
    token,
  );
}

/**
 * Re-check picked must-visits against the trip, e.g. after the destination changed. Free: the backend
 * classifies the coordinates the picks already carry (places without them can't be checked and are skipped).
 */
export async function validateMustVisitPlaces(
  context: MustVisitTripContext,
  places: MustVisitPlace[],
  token?: string,
): Promise<MustVisitCheck[]> {
  const located = places.flatMap((p) => (p.location ? [{ placeId: p.placeId, location: p.location }] : []));
  if (located.length === 0) return [];
  const res = await request<{ results: MustVisitCheck[] }>(
    "/locations/must-visit/validate",
    { method: "POST", body: JSON.stringify({ ...context, places: located }) },
    token,
  );
  return res.results;
}

/** Replace a saved trip's must-visit places (each is re-checked by the backend). Regenerate afterwards. */
export function updateTripMustVisit(
  tripId: string,
  mustVisit: MustVisitPlace[],
  token?: string,
): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/must-visit`,
    { method: "PUT", body: JSON.stringify({ mustVisit }) },
    token,
  );
}

export interface TripCreatePayload {
  name: string;
  tripType: TripType;
  startDate: string;
  endDate: string;
  isRoundTrip?: boolean;
  roundTrip?: boolean;
  visibility?: Visibility;
  isPublic?: boolean;
  sharedUserIds?: string[];
  isSharedOnHomepage?: boolean;

  stops?: StopInput[];

  primaryDestination?: string;
  primaryDestinationPlaceId?: string;
  additionalStops?: string[];
  additionalStopPlaceIds?: string[];

  startingCity?: string;
  startingCityPlaceId?: string;
  endingCity?: string;
  endingCityPlaceId?: string;
  stopsAlongWay?: string[];
  stopsAlongWayPlaceIds?: string[];

  mustVisit?: MustVisitPlace[];

  preferences?: TripPreferencesPayload;
}

export interface TripMember {
  role: "owner" | "editor" | "viewer" | string;
  joinedAt: string;
  sharingLocation: boolean;
  lastLatitude?: number | null;
  lastLongitude?: number | null;
}

export interface TripResponse {
  id: string;
  name: string;
  tripType: TripType;
  startDate: string;
  endDate: string;
  isRoundTrip: boolean;
  roundTrip?: boolean;
  visibility: Visibility;
  isPublic?: boolean;
  sharedUserIds?: string[];
  isSharedOnHomepage?: boolean;
  destinationSummary: string;
  stops?: StopInput[];
  primaryDestination?: string | null;
  primaryDestinationPlaceId?: string | null;
  additionalStops: string[];
  additionalStopPlaceIds?: string[];
  startingCity?: string | null;
  startingCityPlaceId?: string | null;
  endingCity?: string | null;
  endingCityPlaceId?: string | null;
  stopsAlongWay: string[];
  stopsAlongWayPlaceIds?: string[];
  mustVisit?: MustVisitPlace[];
  preferences: TripPreferencesPayload;
  tripMembers: Record<string, TripMember>;
  createdAt: string;
  updatedAt: string;
  shareLink: string | null;
  packingList: string[];
}
export interface PlanActivityWeather {
  temperature?: number | null;
  precipitationLikelihood?: number | null;
  condition?: string | null;
  time?: string | null;
  temperatureUnit?: string;
}

export interface PlanDayWeather {
  maxTemperature?: number | null;
  minTemperature?: number | null;
  precipitationLikelihood?: number | null;
  sunrise?: string | null;
  sunset?: string | null;
  condition?: string | null;
  temperatureUnit?: string;
}

export interface PlanWaypointWeather {
  name?: string | null;
  location: { lat: number; lng: number };
  temperature?: number | null;
  precipitationLikelihood?: number | null;
  condition?: string | null;
  time?: string | null;
}

export interface PlanTransitWeather {
  summary?: string | null;
  condition?: string | null;
  maxTemperature?: number | null;
  minTemperature?: number | null;
  precipitationLikelihood?: number | null;
  waypoints?: PlanWaypointWeather[];
}

export interface PlanActivity {
  placeId?: string | null;
  name: string;
  category: string;
  startTime: string;
  endTime: string;
  isMeal?: boolean;
  travelMinutesFromPrevious?: number;
  score?: number | null;
  reasons?: string[];
  location?: { lat: number; lng: number } | null;
  weather?: PlanActivityWeather | null;
  imageUrl?: string | null;
  rating?: number | null;
  userRatingCount?: number;
  user_rating_count?: number;
  mustVisit?: boolean;
  /** What the place is and how to reach it, so travelers needn't look it up elsewhere. */
  types?: string[];
  primaryType?: string | null;
  address?: string | null;
  website?: string | null;
  phone?: string | null;
  openingHours?: string | null;
  /** One line on what it is ("Basilica under construction since 1882"). */
  summary?: string | null;
  /** A paragraph on what it is: Wikipedia's lead, or one built from its OpenStreetMap data. */
  about?: string | null;
  wikipediaUrl?: string | null;
}

export interface PlanDay {
  date: string;
  dayIndex: number;
  kind: string;
  stopIndex?: number | null;
  stopName: string;
  driveMinutes?: number;
  activities: PlanActivity[];
  pillarPlaceId?: string | null;
  pillarName?: string | null;
  weather?: PlanDayWeather | null;
  transitWeather?: PlanTransitWeather | null;
  imageUrl?: string | null;
}

export interface PlanLeg {
  originIndex: number;
  destinationIndex: number;
  distanceKm: number;
  durationMin: number;
}

export interface PlanStop {
  index: number;
  query: string;
  name: string;
  placeId?: string | null;
  location: { lat: number; lng: number };
  radiusKm: number;
  bubbles?: number;
  days?: number;
  imageUrl?: string | null;
}

export interface PlanSuggestion {
  placeId: string;
  name: string;
  location: { lat: number; lng: number };
  category: string;
  score: number;
  rating?: number | null;
  userRatingCount?: number | null;
  userRatingsTotal?: number | null;
  priceLevel?: number | null;
  types?: string[];
  reasons?: string[];
  imageUrl?: string | null;
  primaryType?: string | null;
  address?: string | null;
  website?: string | null;
  phone?: string | null;
  openingHours?: string | null;
  summary?: string | null;
  about?: string | null;
  wikipediaUrl?: string | null;
  town?: string | null;
  stopIndex?: number | null;
  distanceFromCenterKm?: number | null;
  detourKm?: number | null;
}

export interface TripPlanResponse {
  tripId: string;
  generatedAt?: string | null;
  status: "complete" | "writing" | "not_generated" | string;
  days: PlanDay[];
  legs: PlanLeg[];
  stops: PlanStop[];
  suggestions: PlanSuggestion[];
  warnings?: string[];
}

export interface GenerateResponse {
  tripId: string;
  generatedAt: string;
  configVersion?: string;
  reusedSearchPool?: boolean;
  placesRequests?: number;
  stops: PlanStop[];
  legs: PlanLeg[];
  days: PlanDay[];
  suggestions: PlanSuggestion[];
  warnings?: string[];
}

export function createTrip(payload: TripCreatePayload, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    "/trips",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    token,
  );
}

export function listTrips(token?: string): Promise<TripResponse[]> {
  return request<TripResponse[]>("/trips", { method: "GET" }, token);
}

export function getTrip(id: string, token?: string): Promise<TripResponse> {
  return request<TripResponse>(`/trips/${encodeURIComponent(id)}`, { method: "GET" }, token);
}

export function deleteTrip(id: string, token?: string): Promise<void> {
  return request<void>(`/trips/${encodeURIComponent(id)}`, { method: "DELETE" }, token);
}

export function generateTripPlan(
  tripId: string,
  payload?: Record<string, unknown>,
  token?: string
): Promise<GenerateResponse> {
  return request<GenerateResponse>(
    `/trips/${encodeURIComponent(tripId)}/generate`,
    {
      method: "POST",
      body: payload ? JSON.stringify(payload) : undefined,
    },
    token,
  );
}

/** One visit as the traveler arranged it: which place, and when. The server fills in everything else. */
export interface PlannedVisitEdit {
  placeId?: string | null;
  name: string;
  isMeal?: boolean;
  startTime: string; // "HH:MM"
  endTime: string;
}

export interface PlanDayEdit {
  date: string; // YYYY-MM-DD, one of the plan's days
  activities: PlannedVisitEdit[];
}

/**
 * Saves the traveler's edits to the plan (visits added, removed, reordered or retimed). Every day is sent, in
 * order. Owners and editors only; regenerating the plan replaces these edits.
 */
export function savePlanDays(tripId: string, days: PlanDayEdit[], token?: string): Promise<PlanDay[]> {
  return request<PlanDay[]>(
    `/trips/${encodeURIComponent(tripId)}/plan/days`,
    { method: "PUT", body: JSON.stringify({ days }) },
    token
  );
}

export function getTripPlan(tripId: string, token?: string): Promise<TripPlanResponse> {
  return request<TripPlanResponse>(
    `/trips/${encodeURIComponent(tripId)}/plan`,
    { method: "GET" },
    token,
  );
}

export interface TripRouteStop {
  name: string;
  placeId?: string | null;
  latitude: number;
  longitude: number;
}

export interface TripRouteResult {
  tripId: string;
  distanceMeters: number;
  durationSeconds: number;
  durationText: string;
  distanceText: string;
  overviewPolyline?: string | null;
  points: { lat: number; lng: number }[];
  stops: TripRouteStop[];
}

export function getTripRoute(tripId: string, token?: string): Promise<TripRouteResult> {
  return request<TripRouteResult>(
    `/trips/${encodeURIComponent(tripId)}/route`,
    { method: "GET" },
    token,
  );
}



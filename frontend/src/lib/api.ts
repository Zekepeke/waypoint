import { auth } from "@/lib/firebase";
import type { AssistantDayDiff, AssistantFieldDiff } from "@/lib/assistant";

import { API_BASE_URL } from "@/lib/apiBaseUrl";
import { forgetBrowse } from "@/lib/browseCache";

export type AuthProvider = "password" | "google.com";

const AUTH_PROVIDER_LABELS: Record<AuthProvider, string> = { password: "Email", "google.com": "Google" };

/** Human-readable name for how the user signs in. */
export function authProviderLabel(provider: AuthProvider): string {
  return AUTH_PROVIDER_LABELS[provider];
}

export type Pace = "relaxed" | "moderate" | "packed";

export interface UserPreferences {
  styles?: string[];
  pacing?: Pace;
  /** The first of preferredAirlines (what profiles saved before there could be several). */
  preferredAirline?: string | null;
  preferredAirlines?: string[];
  accommodations?: string[];
  temperatureUnit?: "F" | "C";
  excludedLocations?: LocationOptionItem[];
  suggestHotels?: boolean;
  suggestTransport?: boolean;
  excludedStyles?: string[];
  excludedActivities?: string[];
  /** Kinds of places to stay never suggested ("Hostel"), the same names as `accommodations`. */
  excludedAccommodations?: string[];
  /** Airlines whose flights are never offered. */
  excludedAirlines?: string[];
}

/** The app profile from the class diagram. Separate from the Firebase Auth user. */
/** Where trip members can pay this traveler back (Venmo username, PayPal.me name); shown only to co-members. */
export interface PaymentHandles {
  venmo?: string | null;
  paypal?: string | null;
}

export interface User {
  userId: string;
  username: string;
  email: string;
  profilePictureUrl: string | null;
  authProvider: AuthProvider;
  preferences?: UserPreferences;
  paymentHandles?: PaymentHandles;
}

/** Wire shape of the backend's UserOut. */
interface UserResponse {
  uid: string;
  username: string;
  email: string;
  authProvider: AuthProvider;
  photoUrl: string | null;
  createdAt: string;
  preferences?: UserPreferences;
  paymentHandles?: PaymentHandles;
}

function toUser(res: UserResponse): User {
  return {
    userId: res.uid,
    username: res.username,
    email: res.email,
    profilePictureUrl: res.photoUrl,
    authProvider: res.authProvider,
    preferences: res.preferences,
    paymentHandles: res.paymentHandles,
  };
}

/** The backend's error envelope: {"error": {"code", "message", "field"?, "currentVersion"?}}. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly field: string | null = null,
    /** On trip_conflict (409): the version the trip is at now. */
    readonly currentVersion: number | null = null,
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

/**
 * The backend wants a sign-in from the last few minutes before a sensitive action (401 REQUIRES_RECENT_LOGIN).
 * Deliberately NOT an UnauthorizedError: the session is fine, so callers must re-authenticate, never sign out.
 */
export class RecentLoginRequiredError extends ApiError {
  constructor(message: string) {
    super(401, RECENT_LOGIN_CODE, message);
    this.name = "RecentLoginRequiredError";
  }
}

const RECENT_LOGIN_CODE = "REQUIRES_RECENT_LOGIN";

// ---- Trip versions (Story 12) ----
// Every edit to a trip sends the version the page last saw (?expectedVersion=); the backend refuses it with 409
// trip_conflict if someone else changed the trip since. The version is remembered here, per trip, from every
// response that carries it, so saves one after another (the plan-save chain) each send what the last one returned.

const tripVersions = new Map<string, number>();

/** The version of the trip this tab last saw, if it has seen it. */
export function currentTripVersion(tripId: string): number | undefined {
  return tripVersions.get(tripId);
}

/** Remember a version from the backend. Versions only grow, so an older one (a slow response) is ignored. */
export function rememberTripVersion(tripId: string, version: number | null | undefined): void {
  if (typeof version !== "number") return;
  const known = tripVersions.get(tripId);
  if (known === undefined || version > known) tripVersions.set(tripId, version);
}

function trackTrip(trip: TripResponse): TripResponse {
  rememberTripVersion(trip.id, trip.version);
  return trip;
}

/** "expectedVersion=n" for an edit to this trip. */
function expectedVersion(tripId: string): string {
  const version = tripVersions.get(tripId);
  if (version === undefined) {
    // Every page loads the trip before it edits it, so this means a bug, not a stale tab.
    throw new ApiError(400, "expected_version_required", "Reload this trip before changing it.", "expectedVersion");
  }
  return `expectedVersion=${version}`;
}

export const TRIP_CONFLICT_CODE = "trip_conflict";
export const TRIP_CONFLICT_MESSAGE = "This trip was just updated by someone else. Showing the latest version.";

/** True for the 409 the backend sends when the trip changed since the edit's expectedVersion. */
export function isTripConflict(err: unknown): err is ApiError {
  return err instanceof ApiError && err.status === 409 && err.code === TRIP_CONFLICT_CODE;
}

export const PLAN_GENERATION_FAILED_CODE = "plan_generation_failed";
export const PLAN_GENERATION_FAILED_MESSAGE = "We couldn't generate your plan. Try again.";

/**
 * True for the 502 the backend sends when generating a plan failed on its side. Nothing was saved: the trip still has
 * the plan (and version) it had before.
 */
export function isPlanGenerationFailed(err: unknown): err is ApiError {
  return err instanceof ApiError && err.status === 502 && err.code === PLAN_GENERATION_FAILED_CODE;
}

type TripConflictListener = (tripId: string) => void;
const conflictListeners = new Set<TripConflictListener>();

/**
 * Be told when an edit to a trip was refused because the trip had changed (after its version was updated to the
 * current one). Pages use it to show the toast and load the latest trip. Returns the unsubscribe function.
 */
export function onTripConflict(listener: TripConflictListener): () => void {
  conflictListeners.add(listener);
  return () => conflictListeners.delete(listener);
}

function reportTripConflict(path: string, err: ApiError): void {
  const tripId = /^\/trips\/([^/?]+)/.exec(path)?.[1];
  if (!tripId) return;
  const id = decodeURIComponent(tripId);
  rememberTripVersion(id, err.currentVersion);
  conflictListeners.forEach((listener) => listener(id));
}

/** The signed-in user's fresh ID token, read at request time. Null when signed out or the refresh fails. */
async function currentToken(): Promise<string | null> {
  try {
    return (await auth.currentUser?.getIdToken()) ?? null;
  } catch {
    return null;
  }
}

/** How long a request may take before it's given up (a request may pass its own `timeoutMs`). */
const REQUEST_TIMEOUT_MS = 10_000;
// Generating a plan searches every stop and the whole road: a long road trip, with the place services slow, takes
// longer than an ordinary request. Given up early, the plan is still made and saved, but the page says it failed.
const GENERATE_TIMEOUT_MS = 60_000;
const HOTEL_TIMEOUT_MS = 45_000;
// Book's link lookup: up to two Ignav calls of 8 s each on the backend.
const BOOKING_LINK_TIMEOUT_MS = 20_000;

async function request<T>(
  path: string,
  init: RequestInit & { timeoutMs?: number } = {},
  explicitToken?: string,
): Promise<T> {
  const headers = new Headers(init.headers);
  // A file upload (FormData) sets its own multipart type, with the boundary; everything else sent is JSON.
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const token = explicitToken ?? (await currentToken());
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), init.timeoutMs ?? REQUEST_TIMEOUT_MS);
  const signal = init.signal || controller.signal;

  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { ...init, headers, signal });
  } catch (err: unknown) {
    clearTimeout(timeoutId);
    // A request the caller cancelled stays an AbortError (callers check for it and say nothing). One that timed out
    // here ("The operation was aborted.") or never reached the backend is a connection problem.
    if (init.signal?.aborted) throw err;
    throw new ApiError(0, API_CONNECTION_CODE, API_CONNECTION_MESSAGE);
  }
  try {
    if (res.ok) {
      if (res.status === 204 || res.headers.get("content-length") === "0") {
        return undefined as T;
      }
      return (await res.json()) as T;
    }
    const err = await errorFromResponse(res);
    if (isTripConflict(err)) reportTripConflict(path, err);
    throw err;
  } catch (err: unknown) {
    if (err instanceof DOMException && err.name === "AbortError" && !init.signal?.aborted) {
      throw new ApiError(0, API_CONNECTION_CODE, API_CONNECTION_MESSAGE); // timed out reading the answer
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

/** What the traveler is told when a request timed out, never reached the backend, or the services behind it (places,
 * routing) were unreachable or over their limits. */
export const API_CONNECTION_MESSAGE = "Error: API connection error. Try Again Later.";
export const API_CONNECTION_CODE = "API_CONNECTION_ERROR";
// Backend error codes that mean an outside service didn't answer (a timeout, an outage), not a mistake in what was
// asked. Not RATE_LIMITED or AT_CAPACITY: their messages say how long to wait or which cities can still be planned.
const CONNECTION_ERROR_CODES = new Set(["PLACES_UNAVAILABLE", "SERVICE_UNAVAILABLE"]);

/** The ApiError (or subclass) a failed response's error envelope describes. */
export async function errorFromResponse(res: Response): Promise<ApiError> {
  let body: { error?: { code?: string; message?: string; field?: string | null; currentVersion?: number } } = {};
  try {
    body = await res.json();
  } catch {
    // Non-JSON error (e.g. a proxy 502): fall through to the generic error below.
  }
  const code = body.error?.code ?? "INTERNAL_ERROR";
  // A gateway that gave up waiting (502-504 without the backend's envelope) is a connection problem too.
  const unreachable = CONNECTION_ERROR_CODES.has(code) || (!body.error && res.status >= 502 && res.status <= 504);
  const message = unreachable ? API_CONNECTION_MESSAGE : body.error?.message ?? "Something went wrong. Please try again.";
  // Before the generic 401: a stale login is not a bad session.
  if (res.status === 401 && code === RECENT_LOGIN_CODE) return new RecentLoginRequiredError(message);
  if (res.status === 401) return new UnauthorizedError(code, message);
  return new ApiError(res.status, code, message, body.error?.field ?? null, body.error?.currentVersion ?? null);
}

/** For callers that need the raw response (streams): the backend URL for a path, and the auth header to send. */
export function apiUrl(path: string): string {
  return `${API_BASE_URL}${path}`;
}

export async function authHeaders(): Promise<Record<string, string>> {
  const token = await currentToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** The JSON request helper used throughout this file, for API modules split out of it (lib/assistant.ts). */
export function apiRequest<T>(path: string, init: RequestInit & { timeoutMs?: number } = {}): Promise<T> {
  return request<T>(path, init);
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

/** Permanently deletes the caller's account and data. Throws RecentLoginRequiredError if the sign-in is too old. */
export async function deleteAccount(): Promise<void> {
  await request<void>("/user/me", { method: "DELETE" });
}

export async function isUsernameAvailable(username: string): Promise<boolean> {
  const res = await request<{ available: boolean }>(
    `/usernames/${encodeURIComponent(username)}/available`,
  );
  return res.available;
}

export interface UserUpdatePayload {
  username?: string;
  preferences?: UserPreferences;
  paymentHandles?: PaymentHandles;
}

export async function updateProfile(payload: UserUpdatePayload): Promise<User> {
  const res = await request<UserResponse>("/user/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return toUser(res);
}

/** A username-prefix match. `invited` is true when the user already has a pending invite to the searched trip. */
export interface UserSearchResult {
  uid: string;
  username: string;
  invited: boolean;
}

/** Usernames starting with `query` (at least 2 characters). With `tripId`, leaves out its members and marks invited users. */
export function searchUsers(query: string, tripId?: string, token?: string): Promise<UserSearchResult[]> {
  const params = new URLSearchParams({ q: query });
  if (tripId) params.set("tripId", tripId);
  return request<UserSearchResult[]>(`/users/search?${params.toString()}`, { method: "GET" }, token);
}


export type TripType = "destination" | "road_trip";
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
  accommodations?: string[];
  maxOffPathMiles?: number;
  preferredAirline?: string | null;
  preferredAirlines?: string[];
  preferredHotel?: string | null;
  suggestHotels?: boolean;
  suggestTransport?: boolean;
  maxDriveHoursPerDay?: number;
  dailyDrivingDistance?: number;
  activities?: string[];
  activityRequests?: string | null;
  accommodationRequests?: string | null;
  stopFrequency?: "few" | "some" | "many";
  detourKm?: number;
  roundTrip?: boolean;
  isRoundTrip?: boolean;
  routeStyle?: "fastest" | "scenic";
  excludedLocations?: LocationOptionItem[];
  excludedStyles?: string[];
  /** Single places taken out of the trip (a sight, a restaurant): only them, not the area around them. */
  excludedActivities?: LocationOptionItem[];
  excludedAccommodations?: string[];
  excludedAirlines?: string[];
}

export interface LocationOptionItem {
  placeId: string;
  name: string;
  description: string;
  types?: string[];
}

export interface LocationOptionsResponse {
  items: LocationOptionItem[];
  /** False for instant suggestions (fast) while the full search is still running; ask again without `fast`. */
  complete?: boolean;
}

/** Instant suggestions stand in for a place until picked: resolveLocation gives the place itself. */
export function isInstantSuggestion(placeId: string): boolean {
  return placeId.startsWith("mbx_");
}

/**
 * Verified places matching what's been typed. Throws when the search couldn't run (the backend is busy or
 * unreachable, or `signal` aborted it), so a caller can tell "nothing matches" from "try again".
 */
export async function fetchLocationAutocomplete(
  query: string,
  token?: string,
  signal?: AbortSignal,
  options: { fast?: boolean } = {}
): Promise<{ items: LocationOptionItem[]; complete: boolean }> {
  if (!query || query.trim().length < 2) return { items: [], complete: true };
  const fast = options.fast ? "&fast=true" : "";
  const res = await request<LocationOptionsResponse>(
    `/locations/autocomplete?q=${encodeURIComponent(query.trim())}${fast}`,
    { method: "GET", signal },
    token
  );
  return { items: res.items ?? [], complete: res.complete !== false };
}

/** The verified place an instant suggestion stands for (throws if it can't be verified: search again). */
export function resolveLocation(placeId: string, signal?: AbortSignal): Promise<LocationOptionItem> {
  return request<LocationOptionItem>(
    `/locations/resolve?placeId=${encodeURIComponent(placeId)}`,
    { method: "GET", signal },
  );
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

/*
 * Photo lookups go through one small queue. A plan has hundreds of places, and a request per place would take all
 * of the browser's ~6 connections to the backend, so creating a trip or searching would wait behind photos. Instead
 * places are sent PHOTO_BATCH at a time (POST /locations/place-photos), at most PHOTO_BATCHES_IN_FLIGHT batches at
 * once, leaving the other connections for everything else. Cards on screen go ahead of background prefetches, and
 * leaving a page cancels what it queued (cancelPlacePhotoLookups).
 */
const PHOTO_BATCH = 12; // backend: MAX_PHOTOS_PER_BATCH
const PHOTO_BATCHES_IN_FLIGHT = 2;
// Background lookups (places not on screen: other days, further suggestions) are passive: one small batch at a
// time, a pause between them, and only while nothing on screen is waiting. Each lookup asks Wikimedia, which
// throttles a server that asks too much, and the cards being viewed come first.
const BACKGROUND_PHOTO_BATCH = 4;
const BACKGROUND_PHOTO_GAP_MS = 1500;
let lastBackgroundBatchAt = 0;

type PhotoPriority = "visible" | "background";
interface PhotoJob {
  key: string;
  name: string;
  lat: number;
  lng: number;
  placeId: string | null;
  tripId: string | null;
  priority: PhotoPriority;
  resolve: (photo: PlacePhoto | null) => void;
}

const photoQueue = new Map<string, PhotoJob>(); // waiting to be sent, in the order asked for
const photoBatchesInFlight = new Set<AbortController>();
// The trip the page shows: photos found for its places are stored with it, so it opens with them next time.
let photoTripId: string | null = null;

/** Which trip's places the page is showing (null when none), set by the trip pages. */
export function setPhotoTrip(tripId: string | null): void {
  photoTripId = tripId;
}
let photoPumpTimer: ReturnType<typeof setTimeout> | null = null;

function schedulePhotoPump(): void {
  // A frame's worth of cards mounting at once go out together. A card coming on screen doesn't wait out a
  // background pause.
  if (photoPumpTimer != null && [...photoQueue.values()].some((job) => job.priority === "visible")) {
    clearTimeout(photoPumpTimer);
    photoPumpTimer = null;
  }
  if (photoPumpTimer == null) photoPumpTimer = setTimeout(pumpPhotoQueue, 16);
}

function pumpPhotoQueue(): void {
  photoPumpTimer = null;
  while (photoBatchesInFlight.size < PHOTO_BATCHES_IN_FLIGHT && photoQueue.size > 0) {
    const waiting = [...photoQueue.values()];
    const visible = waiting.filter((job) => job.priority === "visible");
    if (visible.length === 0) {
      // Only background left: one batch at a time, spaced out.
      if (photoBatchesInFlight.size > 0) return; // sendPhotoBatch pumps again when it's answered
      const wait = lastBackgroundBatchAt + BACKGROUND_PHOTO_GAP_MS - Date.now();
      if (wait > 0) {
        photoPumpTimer = setTimeout(pumpPhotoQueue, wait);
        return;
      }
      lastBackgroundBatchAt = Date.now();
    }
    const ordered = visible.length > 0 ? visible : waiting;
    // One trip per batch, since what's found is stored with that trip.
    const size = visible.length > 0 ? PHOTO_BATCH : BACKGROUND_PHOTO_BATCH;
    const batch = ordered.filter((job) => job.tripId === ordered[0].tripId).slice(0, size);
    for (const job of batch) photoQueue.delete(job.key);
    void sendPhotoBatch(batch);
    if (visible.length === 0) return;
  }
}

async function sendPhotoBatch(batch: PhotoJob[]): Promise<void> {
  const controller = new AbortController();
  photoBatchesInFlight.add(controller);
  try {
    const res = await request<{ photos: PlacePhoto[] }>("/locations/place-photos", {
      method: "POST",
      body: JSON.stringify({
        tripId: batch[0].tripId ?? undefined,
        places: batch.map(({ name, lat, lng, placeId }) => ({ name, lat, lng, placeId: placeId ?? undefined })),
      }),
      signal: controller.signal,
    });
    batch.forEach((job, i) => {
      const photo = res.photos[i] ?? { imageUrl: null, source: null, credit: null, creditUrl: null };
      placePhotosFound.set(job.key, photo);
      if (photo.imageUrl) warmImage(photo.imageUrl);
      job.resolve(photo);
    });
  } catch (err: unknown) {
    if (!controller.signal.aborted) console.warn("Place photo lookup failed:", err);
    for (const job of batch) {
      placePhotoRequests.delete(job.key); // forgotten, so a later card can try again
      job.resolve(null);
    }
  } finally {
    photoBatchesInFlight.delete(controller);
    schedulePhotoPump();
  }
}

/**
 * Photo for a plan card (Wikimedia Commons, else a Mapillary street-level photo). Shared by every card asking about
 * the same place; null on any failure (the card shows a map). `visible` lookups (a card on screen) go first; a
 * place already queued in the background moves up when its card appears.
 */
export function fetchPlacePhoto(
  name: string,
  lat: number,
  lng: number,
  priority: PhotoPriority = "visible",
  placeId: string | null = null
): Promise<PlacePhoto | null> {
  const key = placePhotoKey(name, lat, lng);
  const found = placePhotosFound.get(key);
  if (found) return Promise.resolve(found);
  const pending = placePhotoRequests.get(key);
  if (pending) {
    const queued = photoQueue.get(key);
    if (queued && priority === "visible" && queued.priority !== "visible") {
      queued.priority = "visible";
      schedulePhotoPump();
    }
    return pending;
  }
  const lookup = new Promise<PlacePhoto | null>((resolve) => {
    photoQueue.set(key, {
      key, name: name.trim(), lat, lng, priority, resolve,
      placeId: placeId && /^[A-Za-z0-9_-]{1,512}$/.test(placeId) ? placeId : null,
      tripId: photoTripId,
    });
  });
  placePhotoRequests.set(key, lookup);
  schedulePhotoPump();
  return lookup;
}

/**
 * Looks up, in the background, the photos of the places a page shows first (its plan's visits, the top
 * suggestions), so their cards paint at once like places that came with a Wikipedia image. Places with their own
 * image are skipped; cards for everything else look theirs up when they scroll into view.
 */
export function prefetchPlacePhotos(
  places: ReadonlyArray<{
    name: string;
    lat?: number | null;
    lng?: number | null;
    imageUrl?: string | null;
    placeId?: string | null;
    photoChecked?: boolean;
  }>
): void {
  for (const place of places) {
    // Places whose photo is stored with the trip (or known to have none) need no lookup at all.
    if (place.imageUrl || place.photoChecked || place.lat == null || place.lng == null) continue;
    if (!Number.isFinite(place.lat) || !Number.isFinite(place.lng)) continue;
    void fetchPlacePhoto(place.name, place.lat, place.lng, "background", place.placeId ?? null);
  }
}

/** Drop every photo lookup not yet answered: the page that wanted them is gone. Found photos stay cached. */
export function cancelPlacePhotoLookups(): void {
  if (photoPumpTimer != null) clearTimeout(photoPumpTimer);
  photoPumpTimer = null;
  for (const job of photoQueue.values()) {
    placePhotoRequests.delete(job.key);
    job.resolve(null);
  }
  photoQueue.clear();
  for (const controller of photoBatchesInFlight) controller.abort();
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

/** Driving route through the stops in order, computed by the backend (with client-side Mapbox Directions fallback). */
export async function computeDrivingRoute(
  stops: { latitude: number; longitude: number }[]
): Promise<DrivingRoute | null> {
  if (!stops || stops.length < 2) return null;

  try {
    const res = await request<DrivingRoute | null>("/places/route", { method: "POST", body: JSON.stringify({ stops }) });
    if (res && res.points && res.points.length > 0) {
      return res;
    }
  } catch {
    // Backend routing unavailable or returned error; fall through to browser Mapbox Directions
  }

  // Client-side fallback: Query Mapbox Directions directly with the public token so routes are always on actual driving paths
  if (typeof window !== "undefined" && stops.length >= 2 && stops.length <= 25) {
    const token = process.env.NEXT_PUBLIC_MAPBOX_TOKEN;
    if (token) {
      try {
        const coordsStr = stops.map((s) => `${s.longitude.toFixed(6)},${s.latitude.toFixed(6)}`).join(";");
        const url = `https://api.mapbox.com/directions/v5/mapbox/driving/${coordsStr}?geometries=geojson&overview=full&access_token=${token}`;
        const resp = await fetch(url);
        if (resp.ok) {
          const data = await resp.json();
          const route = data.routes?.[0];
          if (route && route.geometry?.coordinates) {
            const coordinates: [number, number][] = route.geometry.coordinates;
            const points = coordinates.map(([lng, lat]) => ({ lat, lng }));
            const distMeters = route.distance || 0;
            const durSeconds = route.duration || 0;
            const miles = distMeters * 0.000621371;
            const distText = `${Math.round(miles)} mi`;
            const hours = Math.floor(durSeconds / 3600);
            const mins = Math.round((durSeconds % 3600) / 60);
            const durText = hours > 0 ? `${hours} hr ${mins} min` : `${mins} min`;
            return {
              points,
              distanceText: distText,
              durationText: durText,
            };
          }
        }
      } catch {
        // ignore
      }
    }
  }

  return null;
}

/** A specific place the trip must include (story 19), picked from searchMustVisitPlaces. */
export interface MustVisitPlace {
  placeId: string;
  name: string;
  address?: string | null;
  location?: { lat: number; lng: number } | null;
  types?: string[];
  primaryType?: string | null;
  /** Stable id of the entry; the id of the remove call. An older entry has its place id here. */
  id?: string | null;
  /** The member who added it (the owner, for an entry from before attribution), and their current username. */
  addedBy?: string | null;
  addedByUsername?: string | null;
  addedAt?: string | null;
  /** A majority of the group voted for it (Story 41); addedBy is the member whose vote decided it. */
  addedByVote?: boolean | null;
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
  signal?: AbortSignal,
): Promise<MustVisitSearchResult> {
  return request<MustVisitSearchResult>(
    "/locations/must-visit/search",
    { method: "POST", body: JSON.stringify({ ...context, q: query.trim() }), signal },
    token,
  );
}

// Trips whose must-visit search was warmed this session (by their context), so it's asked once.
const warmedMustVisitSearch = new Set<string>();

/**
 * Get the server ready to search this trip's must-visits before the first search: it works out where the trip's
 * stops are (and its route, on a road trip) once and keeps that for a while, which the first search otherwise waits
 * on. A re-check of no places, which is just that. Once per trip per session; never throws.
 */
export function warmMustVisitSearch(context: MustVisitTripContext): void {
  const key = JSON.stringify(context);
  if (warmedMustVisitSearch.has(key)) return;
  warmedMustVisitSearch.add(key);
  try {
    void request("/locations/must-visit/validate", { method: "POST", body: JSON.stringify({ ...context, places: [] }) })
      .catch(() => warmedMustVisitSearch.delete(key));
  } catch {
    warmedMustVisitSearch.delete(key);
  }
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

/**
 * Add one place to the trip's shared must-visit list (any owner or editor). Needs no version, and does not plan again.
 * Resolves to the trip at its new version, which is remembered, so the next edit from this tab isn't refused.
 * Fails with 400 must_visit_exists ("Already added by ...") for a place that is on the list.
 */
export async function addTripMustVisit(
  tripId: string,
  place: { placeId: string; name: string },
  token?: string,
): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/must-visit`,
    { method: "POST", body: JSON.stringify({ placeId: place.placeId, name: place.name }) },
    token,
  ).then(trackTrip);
}

/**
 * Remove a must-visit place you added (by its entry id). Fails with 403 not_your_must_visit for anyone else's, the
 * trip's owner included. Like adding, it needs no version and resolves to the trip at its new one.
 */
export async function removeTripMustVisit(tripId: string, mustVisitId: string, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/must-visit/${encodeURIComponent(mustVisitId)}`,
    { method: "DELETE" },
    token,
  ).then(trackTrip);
}

export const MUST_VISIT_EXISTS_CODE = "must_visit_exists";
export const NOT_YOUR_MUST_VISIT_CODE = "not_your_must_visit";

/** What the last generation did with one must-visit place. */
export interface MustVisitResult {
  /** The id the place was picked by: the one on the trip's must-visit list. */
  placeId: string;
  name: string;
  status: "scheduled" | "unscheduled";
  /** When unscheduled: a code, and short text to show. */
  reason?: "not_found" | "is_area" | "outside_trip" | "closed_on_trip_dates" | "no_room" | null;
  reasonText?: string | null;
  /** When scheduled: the id of its stop on the itinerary (can differ from `placeId`). */
  plannedPlaceId?: string | null;
}

// The results of the last generation, per trip, from every plan this tab reads or generates. A page shows them
// without each place that reads a plan handing them on (like the trip version above).
const mustVisitResults = new Map<string, MustVisitResult[]>();
const mustVisitResultListeners = new Set<() => void>();
const NO_RESULTS: MustVisitResult[] = [];

function rememberMustVisitResults(tripId: string, plan: { mustVisitResults?: MustVisitResult[] } | null | undefined): void {
  if (!plan) return;
  mustVisitResults.set(tripId, plan.mustVisitResults ?? NO_RESULTS);
  mustVisitResultListeners.forEach((listener) => listener());
}

/** The last generation's results for the trip (none before the tab has read a plan, or for an older plan). */
export function mustVisitResultsFor(tripId: string | null | undefined): MustVisitResult[] {
  return (tripId && mustVisitResults.get(tripId)) || NO_RESULTS;
}

export function subscribeMustVisitResults(listener: () => void): () => void {
  mustVisitResultListeners.add(listener);
  return () => mustVisitResultListeners.delete(listener);
}

/** Replace a saved trip's whole must-visit list (each is re-checked by the backend). Regenerate afterwards. Only
 * the trip form's edit mode uses this; the planner adds and removes one place at a time. */
/** Finish a trip's planning (owners and editors), or take it back to planning (its owner). */
export async function setTripFinished(tripId: string, finished: boolean, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/finished?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify({ finished }) },
    token,
  ).then(trackTrip);
}

/** Start the trip (owners and editors): it goes from planning to traveling and opens on day 1 (Story 5). 409
 * TRIP_ALREADY_STARTED once it's traveling. */
export async function startTrip(tripId: string, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/start?${expectedVersion(tripId)}`,
    { method: "POST" },
    token,
  ).then(trackTrip);
}

/** Finish the trip's current day (any member): it's locked and the trip moves to the next day, or is completed
 * after its last. 409 DAY_NOT_CURRENT when someone else finished it first. */
export async function finishTravelDay(tripId: string, day: number, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/travel/days/${day}/finish?${expectedVersion(tripId)}`,
    { method: "POST" },
    token,
  ).then(trackTrip);
}

/** End a finished trip for good (its owner only): nothing on it can be changed from then on, by anyone, and it
 * can't go back to planning. 409 TRIP_ENDED once it has been. */
export async function endTrip(tripId: string, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/end?${expectedVersion(tripId)}`,
    { method: "POST" },
    token,
  ).then(trackTrip);
}

export async function updateTripMustVisit(
  tripId: string,
  mustVisit: MustVisitPlace[],
  token?: string,
): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/must-visit?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify({ mustVisit }) },
    token,
  ).then(trackTrip);
}

/**
 * Replace a saved trip's extra places, in order: a destination trip's additional stops, or a road trip's stops along
 * the way (its start and end stay). Places left out are removed, new ones added. Regenerate afterwards.
 */
export async function updateTripPlaces(
  tripId: string,
  places: { placeId: string; name: string; description?: string; types?: string[] }[],
  token?: string,
): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/places?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify({ places }) },
    token,
  ).then(trackTrip);
}

/** Replace a saved trip's excluded locations (places to not suggest). Regenerate afterwards. */
export async function updateTripExcludedLocations(
  tripId: string,
  excludedLocations: LocationOptionItem[],
  token?: string,
): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/excluded-locations?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify({ excludedLocations }) },
    token,
  ).then(trackTrip);
}

/** Change a saved trip's budget (one traveler, USD). Owners and editors only. Regenerate afterwards. */
/** Rename a saved trip (1-100 characters). Owners and editors only. */
export async function updateTripName(tripId: string, name: string, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/name?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify({ name }) },
    token,
  ).then(trackTrip);
}

// ---- Version history (restore a trip's earlier versions) ----

/** One version of a trip: the edit that made it, who and when, and what it changed. */
export type TripVersion = {
  version: number;
  by?: string | null;
  /** Their username when they made it (null for a member whose profile is gone). */
  byName?: string | null;
  at?: string | null;
  summary: string[];
  /** A restore: the version it put back. */
  restoredFrom?: number | null;
  /** Kept without the trip's flight and hotel searches (too big); restoring it keeps the trip's own. */
  partial?: boolean;
  /** The trip as it is now. */
  isCurrent?: boolean;
};

/** An earlier version as it differs from the trip now: each differing day (matched by day number; `after` is the
 * version's day, each visit marked by how it differs from the trip now), and the trip settings that differ. */
export type TripVersionPreview = {
  version: TripVersion;
  days: AssistantDayDiff[];
  fields: AssistantFieldDiff[];
  /** The version's trip settings (must-visits, excluded places, styles, dates...), null where it had none. */
  trip: Partial<TripResponse>;
};

/** Every version of the trip, newest first (the first is the trip now). Owners and editors only. */
export async function getTripVersions(tripId: string, token?: string): Promise<TripVersion[]> {
  const res = await request<{ versions: TripVersion[] }>(`/trips/${encodeURIComponent(tripId)}/versions`, {}, token);
  return res.versions;
}

/** An earlier version and how it differs from the trip now. Changes nothing. Owners and editors only. */
export function getTripVersionPreview(tripId: string, version: number, token?: string): Promise<TripVersionPreview> {
  return request<TripVersionPreview>(`/trips/${encodeURIComponent(tripId)}/versions/${version}`, {}, token);
}

/** Change the trip back to an earlier version, as a new version (restoring the one it replaced undoes it). Owners
 * and editors only; a trip changed by someone else since is a trip_conflict. Resolves to the trip's new version. */
export async function restoreTripVersion(tripId: string, version: number, token?: string): Promise<number> {
  const res = await request<{ version: number }>(
    `/trips/${encodeURIComponent(tripId)}/versions/${version}/restore?${expectedVersion(tripId)}`,
    { method: "POST" },
    token,
  );
  rememberTripVersion(tripId, res.version);
  return res.version;
}

/**
 * Let anyone with the trip's link view it (read-only), or make it private again (which also unlists it).
 * `isListed` lists or unlists it in Browse Trips; left out, the listing stays as it is. Owners only.
 */
/** Give the trip a photo of its own: one prepareTripPhoto (lib/tripPhoto.ts) already shrank and compressed. The
 * backend checks it again and refuses it (PHOTO_TOO_LARGE, PHOTO_UNSUPPORTED, PHOTO_UNREADABLE) without changing the
 * trip. Owners and editors only. */
export function setTripPhoto(tripId: string, photo: Blob, token?: string): Promise<TripResponse> {
  const body = new FormData();
  body.append("photo", photo, photo.type === "image/webp" ? "photo.webp" : "photo.jpg");
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/photo`,
    { method: "PUT", body, timeoutMs: 30_000 },
    token,
  ).then(trackTrip);
}

export interface TripCopyRequest {
  startDate: string;
  endDate: string;
  suggestHotels: boolean;
  suggestTransport: boolean;
  /** A destination trip's new departure city, from the place search; left out to keep the original's. */
  startingCity?: string;
  startingCityPlaceId?: string;
}

/**
 * Copy a trip the traveler can see (a premade or community trip, or their own) into a new private trip they own, on
 * their dates (at least as many days as the original). planCopied: the original's plan came along, moved to the new
 * dates; otherwise (a longer trip) generate one. Signed in only.
 */
export function copyTrip(
  tripId: string,
  body: TripCopyRequest,
  token?: string,
): Promise<{ trip: TripResponse; planCopied: boolean }> {
  return request<{ trip: TripResponse; planCopied: boolean }>(
    `/trips/${encodeURIComponent(tripId)}/copy`,
    { method: "POST", body: JSON.stringify(body), timeoutMs: 30_000 },
    token,
  ).then((copied) => {
    forgetBrowse(); // a copy counts toward the trip's copies on Browse Trips
    return { ...copied, trip: trackTrip(copied.trip) };
  });
}

/** What the trip is about, shown on its Browse Trips card (at most 500 characters; blank clears it). Owners only. */
export function updateTripDescription(tripId: string, description: string, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/description`,
    { method: "PUT", body: JSON.stringify({ description }) },
    token,
  ).then((trip) => {
    forgetBrowse(); // shown on its Browse Trips card
    return trackTrip(trip);
  });
}

export function updateTripVisibility(
  tripId: string,
  isPublic: boolean,
  isListed?: boolean,
  token?: string,
): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/visibility`,
    { method: "PUT", body: JSON.stringify({ isPublic, isListed }) },
    token,
  ).then((trip) => {
    forgetBrowse(); // listed or unlisted on Browse Trips
    return trip;
  });
}

export interface TripRating {
  /** The signed-in traveler's own rating, if they've rated it. */
  myRating: number | null;
  average: number | null;
  count: number;
}

/** A shared trip's ratings, and the signed-in traveler's own. */
export function getTripRating(tripId: string): Promise<TripRating> {
  return request<TripRating>(`/trips/${encodeURIComponent(tripId)}/rating`);
}

/** Rate a shared trip 1-5 stars in half stars (again replaces it); signed in, not on the trip. */
export function rateTrip(tripId: string, stars: number): Promise<TripRating> {
  return request<TripRating>(`/trips/${encodeURIComponent(tripId)}/rating`, {
    method: "PUT",
    body: JSON.stringify({ stars }),
  }).then((rating) => {
    forgetBrowse(); // Browse Trips' cards show the trip's rating
    return rating;
  });
}

/** Which listed trips: curated, travelers', all, or what collections hold (curated, and travelers' rated 4.6+). */
export type BrowseSection = "curated" | "community" | "all" | "collection";

export interface BrowsePageQuery {
  section: BrowseSection;
  q?: string;
  region?: string | null;
  styles?: string[];
  budget?: BudgetBand | null;
  /** Trip length, days, both ends included; left out for no limit on that side. */
  minDays?: number | null;
  maxDays?: number | null;
  /** Only road trips, or only destination trips (Browse Trips' collections); left out for both. */
  tripType?: TripType | null;
  /** The order; the server's default is highest rated first. */
  sort?: string | null;
  /** nextCursor of the page before; left out for the first page. */
  cursor?: string | null;
  limit?: number;
}

/** Browse Trips a page at a time: the next trips in the section that match the search and filters, newest first. */
export function browseTripsPage(query: BrowsePageQuery): Promise<{ items: BrowseTrip[]; nextCursor: string | null }> {
  const params = new URLSearchParams({ section: query.section, limit: String(query.limit ?? 12) });
  if (query.q?.trim()) params.set("q", query.q.trim());
  if (query.region) params.set("region", query.region);
  if (query.styles?.length) params.set("styles", query.styles.join(","));
  if (query.budget) params.set("budget", query.budget);
  if (query.minDays) params.set("minDays", String(query.minDays));
  if (query.maxDays) params.set("maxDays", String(query.maxDays));
  if (query.tripType) params.set("tripType", query.tripType);
  if (query.sort) params.set("sort", query.sort);
  if (query.cursor) params.set("cursor", query.cursor);
  return request<{ items: BrowseTrip[]; nextCursor: string | null }>(`/trips/browse/page?${params}`);
}

/** Browse Trips' Collections tab in one request: each collection (by id) with its best rated trips, empty ones left out. */
export function browseCollections(q = ""): Promise<{ collections: { id: string; items: BrowseTrip[]; more: boolean }[] }> {
  const params = new URLSearchParams();
  if (q.trim()) params.set("q", q.trim());
  const qs = params.toString();
  return request(`/trips/browse/collections${qs ? `?${qs}` : ""}`);
}

/** Why Suggested for You has no picks of the traveler's own (and shows a few curated trips instead). */
export type NoSuggestionsReason = "signed_out" | "no_taste" | "no_match";

/**
 * Suggested for You: the signed-in traveler's list of up to 10 listed trips, each with why. Kept for them on the
 * server and rebuilt only when what it's ranked from changes (backend/app/services/suggestions.py).
 */
export function browseSuggested(
  query: { q?: string } = {},
  token?: string,
): Promise<{ items: { trip: BrowseTrip; reason: string }[]; nextOffset: number | null; why: NoSuggestionsReason | null }> {
  const params = new URLSearchParams();
  if (query.q?.trim()) params.set("q", query.q.trim());
  const qs = params.toString();
  return request(`/trips/browse/suggested${qs ? `?${qs}` : ""}`, {}, token);
}

/** A listed trip's whole budget per traveler: under $1,000, $1,000-3,000, $3,000 and up. */
export type BudgetBand = "budget" | "moderate" | "premium";

/** A trip listed in Browse Trips: only what anyone may see (no members, and its budget only as a band). */
export interface BrowseTrip {
  id: string;
  name: string;
  tripType: TripType;
  startDate: string;
  endDate: string;
  destinationSummary: string;
  /** The owner's words about the trip (PUT /trips/{id}/description). */
  description?: string | null;
  ownerUsername?: string | null;
  pace: Pace;
  styles: string[];
  /** The owner chose no styles: `styles` are the ones the trip's plan shows (mostly museums, say). */
  stylesInferred?: boolean;
  /** The photo's page (its author and license), which the credit links to. */
  imageCreditUrl?: string | null;
  /** Travelers' ratings: their average (1-5, one decimal) and how many; null with none yet. */
  ratingAverage?: number | null;
  ratingCount?: number;
  /** Where the trip goes, its stops in order (kept on the trip for a map preview; not drawn on any card now). */
  mapPoints?: { lat: number; lng: number }[];
  imageUrl?: string | null;
  imageCredit?: string | null;
  /** The trip's whole budget per traveler, as a band (the amount isn't listed); null when it has no budget. */
  budgetBand?: BudgetBand | null;
  /** What the trip comes to for one traveler as planned (not its owner's budget); null until it's been worked out. */
  costUsd?: number | null;
  updatedAt: string;
}

/**
 * Public trips their owners listed in Browse Trips, newest first. Works signed out. `limit` is how many of the newest
 * to read: the backend reads only that many documents, so ask for what you show.
 */
export function listBrowseTrips(limit?: number): Promise<BrowseTrip[]> {
  return request<BrowseTrip[]>(limit ? `/trips/browse?limit=${limit}` : "/trips/browse");
}

/** A premade trip on the landing page: what its card shows, counted from the trip it opens. */
export interface FeaturedTrip {
  id: string;
  name: string;
  tripType: TripType;
  destinationSummary: string;
  days: number;
  /** Planned visits across the whole trip. */
  stops: number;
  /** The trip's path in order, a handful of points. */
  route: { lat: number; lng: number }[];
}

/** The premade trips, each a public trip anyone can open read-only. Works signed out; the backend caches it. */
export function listFeaturedTrips(): Promise<FeaturedTrip[]> {
  return request<FeaturedTrip[]>("/trips/featured");
}

export async function updateTripBudget(tripId: string, budget: number, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/budget?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify({ budget }) },
    token,
  ).then(trackTrip);
}

export interface TripPreferencesUpdate {
  pace?: Pace;
  /** Engine style keys ("museums", "food"...), at least one. */
  styles?: string[];
  /** How far off the trip to go, km, within the trip type's OFF_PATH_LIMITS. */
  detourKm?: number;
  accommodations?: string[];
  activities?: string[];
  /** For the optional ones, null clears them. */
  preferredAirline?: string | null;
  /** Replaces preferredAirline: the first becomes it. */
  preferredAirlines?: string[];
  activityRequests?: string | null;
  accommodationRequests?: string | null;
  /** Miles a day, road trips. */
  dailyDrivingDistance?: number | null;
  excludedLocations?: LocationOptionItem[];
  excludedStyles?: string[];
  excludedActivities?: LocationOptionItem[];
  excludedAccommodations?: string[];
  excludedAirlines?: string[];
  suggestHotels?: boolean;
  suggestTransport?: boolean;
}

/**
 * Change a saved trip's pace, styles and/or off-path distance. Owners and editors only. Regenerate afterwards: a new
 * pace or narrower styles re-plan from the stored search; a new distance or a new kind of place searches again.
 * Must-visits stay on the trip when the distance shrinks.
 */
export async function updateTripPreferences(
  tripId: string,
  changes: TripPreferencesUpdate,
  token?: string,
): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/preferences?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify(changes) },
    token,
  ).then(trackTrip);
}

/** Change a saved trip's start and end dates (YYYY-MM-DD). Owners and editors only. Regenerate afterwards. */
export async function updateTripDates(
  tripId: string,
  startDate: string,
  endDate: string,
  token?: string,
): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/dates?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify({ startDate, endDate }) },
    token,
  ).then(trackTrip);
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
  excludedLocations?: LocationOptionItem[];
  excludedStyles?: string[];

  preferences?: TripPreferencesPayload;
  imageUrl?: string | null;
  imageCredit?: string | null;
  imageCreditUrl?: string | null;
  flightRoute?: FlightRouteResponse | null;
  hotelOptions?: HotelSearchResponse | null;
}

export interface TripMember {
  userId?: string;
  username?: string;
  photoUrl?: string | null;
  role: "owner" | "editor" | string;
  joinedAt: string;
  sharingLocation: boolean;
  lastLatitude?: number | null;
  lastLongitude?: number | null;
}

export interface TripResponse {
  id: string;
  /** Bumped by every edit to the trip or its plan; edits send the one the page has (see rememberTripVersion). */
  version?: number;
  updatedBy?: string | null;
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
  /** The owner's words about the trip, for its Browse Trips card. */
  description?: string | null;
  /** Copied from another trip (Browse Trips' Copy to My Trips): that trip's id. */
  copiedFrom?: string | null;
  /** A listed trip whose planning is finished is listed as a separate published copy, the plan as it was then
   * (backend services/trip_publishing.py): on the trip, the copy's id; on the copy, the trip it came from. */
  publishedAs?: string | null;
  publishedFrom?: string | null;
  /** Sent to someone who isn't on the trip: its dates are stand-ins (lib/hiddenDates.ts) and its hotels and flights
   * are a generic "Hotel" / "Flight", priced as the real ones. */
  detailsHidden?: boolean;
  imageUrl?: string | null;
  imageCredit?: string | null;
  imageCreditUrl?: string | null;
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
  excludedLocations?: LocationOptionItem[];
  excludedStyles?: string[];
  preferences: TripPreferencesPayload;
  tripMembers: Record<string, TripMember>;
  createdAt: string;
  updatedAt: string;
  shareLink: string | null;
  /** When its planning was finished (then it opens as the trip and its photo album); null while it's planned. */
  finishedAt?: string | null;
  /** When it was ended for good (endTrip): nothing on it can be changed from then on, and it goes on to its review. */
  endedAt?: string | null;
  endedBy?: string | null;
  /** Where the trip is (Story 5): being planned, traveling (started: finishedAt set), or completed (endedAt set). */
  status?: TripStatus;
  /** The day the travelers are on while traveling, from 1; null while it's planned. */
  currentDay?: number | null;
  /** The days finished, by day number ("1", "2", ...): locked from then on. */
  completedDays?: Record<string, DayCompletion>;
  packingList: string[];
  flightRoute?: FlightRouteResponse | null;
  hotelOptions?: HotelSearchResponse | null;
  /** The hotels found for each place the plan sleeps, with the traveler's picks (GET .../hotels/stays saves them). */
  stayHotels?: StayHotels[];
  /** How a destination trip's extra destinations are reached, as last found (GET .../flights/side-trips). */
  sideTripFlights?: SideTripFlights | null;
  /** Things at a fixed time on a trip day, like an event's tickets (Story 10). Each has a stop in its day. */
  pinnedItems?: PinnedItem[];
}
export type TripStatus = "planning" | "traveling" | "completed";

/** A trip day the travelers finished: when, and by whom (their uid). */
export interface DayCompletion {
  at: string;
  by: string;
}

export interface PlanHourlyForecastPoint {
  time: string;
  temperature?: number | null;
  precipitationLikelihood?: number | null;
  condition?: string | null;
}

export interface PlanActivityWeather {
  temperature?: number | null;
  precipitationLikelihood?: number | null;
  condition?: string | null;
  time?: string | null;
  temperatureUnit?: string;
  isHistoricalAverage?: boolean;
  hourlyForecast?: PlanHourlyForecastPoint[];
}

export interface PlanDayWeather {
  maxTemperature?: number | null;
  minTemperature?: number | null;
  precipitationLikelihood?: number | null;
  sunrise?: string | null;
  sunset?: string | null;
  condition?: string | null;
  temperatureUnit?: string;
  isHistoricalAverage?: boolean;
  hourlyForecast?: PlanHourlyForecastPoint[];
  /** "typical": what the date is usually like (past years); isHistoricalAverage is true exactly then. */
  source?: "forecast" | "typical" | "override";
  precipitationMm?: number | null;
  /** Local hours (0-23) the forecast expects rain in; empty for typical days. */
  rainyHours?: number[];
  maxPrecipitationChance?: number | null;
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

/** Who put a stop in the plan: the planner, a traveler (by hand, a swap, the assistant), or a pinned item. */
export type StopSource = "planner" | "user" | "pinned";

export interface PlanActivity {
  placeId?: string | null;
  /** Missing on plans saved before stops had a source: the planner's. */
  source?: StopSource;
  /** A pinned stop's item (trip.pinnedItems[].id). It has no placeId and can't be moved or retimed. */
  pinnedId?: string | null;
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
  /** "tomtom" when the hours came from TomTom (the card credits it); otherwise they are OpenStreetMap's. */
  hoursSource?: string | null;
  /** One line on what it is ("Basilica under construction since 1882"). */
  summary?: string | null;
  /** A paragraph on what it is: Wikipedia's lead, or one built from its OpenStreetMap data. */
  about?: string | null;
  wikipediaUrl?: string | null;
  /** One traveler's estimated cost (USD) and why: "Free entry", "Typical museum entry, at local prices". */
  estimatedCostUsd?: number | null;
  costNote?: string | null;
  /** A photo found for the card earlier, stored with the trip, and whether one was looked for (none: show a map). */
  imageCredit?: string | null;
  imageCreditUrl?: string | null;
  photoChecked?: boolean;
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
  /** Driving days: the stretch of the route covered, in km from the trip's start. */
  routeFromKm?: number | null;
  routeToKm?: number | null;
  /** The town a driving day ends in when it ends out on the road, and where its hotels are. */
  overnight?: string | null;
  overnightLocation?: { lat: number; lng: number } | null;
  weather?: PlanDayWeather | null;
  transitWeather?: PlanTransitWeather | null;
  imageUrl?: string | null;
  /** Why the planner planned the day this way (lib/dayReasons.ts words them). Absent on older plans. */
  reasons?: PlanDayReason[];
}

/** The codes the backend uses (recommendation_system/schemas/day_reasons.py). */
export type DayReasonCode =
  | "rain_moved"
  | "rain_indoor_hours"
  | "must_visit_in_rain"
  | "sunset"
  | "typical_weather"
  | "regenerated";

export interface PlanDayReason {
  code: DayReasonCode;
  /** Dates are YYYY-MM-DD, times HH:MM. */
  params?: Record<string, string | number | boolean>;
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
  /** "tomtom" when the hours came from TomTom (the card credits it); otherwise they are OpenStreetMap's. */
  hoursSource?: string | null;
  summary?: string | null;
  about?: string | null;
  wikipediaUrl?: string | null;
  town?: string | null;
  stopIndex?: number | null;
  distanceFromCenterKm?: number | null;
  detourKm?: number | null;
  estimatedCostUsd?: number | null;
  costNote?: string | null;
  /** A photo found for the card earlier, stored with the trip, and whether one was looked for (none: show a map). */
  imageCredit?: string | null;
  imageCreditUrl?: string | null;
  photoChecked?: boolean;
}

/** Getting to the trip and back: a round-trip flight (or train/bus when close), or a road trip's fuel. */
export interface TransportCost {
  kind: "flight" | "ground" | "fuel" | "none";
  usd: number;
  distanceKm?: number | null;
  origin?: string | null;
  destination?: string | null;
  note: string;
  /** Of usd, the share for reaching a destination trip's extra destinations (absent on older plans). */
  sideTripsUsd?: number;
  /** The side trips' distance estimate, when real fares replaced some of it. */
  sideTripsEstimateUsd?: number | null;
}

export interface DayCost {
  date: string;
  activitiesUsd: number;
  mealsUsd: number;
  localTransitUsd: number;
  totalUsd: number;
}

/** What the trip costs one traveler (USD), against their budget. Estimates; hotels aren't included yet. */
/** Every figure is per traveler, their share of a room included: the budget is per traveler. */
export interface BudgetSummary {
  budgetUsd?: number | null;
  status: "within" | "over" | "no_budget";
  totalUsd: number;
  transport: TransportCost;
  activitiesUsd: number;
  mealsUsd: number;
  localTransitUsd: number;
  remainingUsd?: number | null;
  /** The cheapest version of this plan the planner could make: what the budget needs to be when it's over. */
  cheapestPlanUsd?: number | null;
  /** The plan was changed (cheaper places preferred) to fit the budget. */
  fitted: boolean;
  days: DayCost[];
  /** Each traveler's share of the places to stay, in totalUsd (absent on plans priced before lodging counted). */
  lodgingUsd?: number | null;
  /** Every room for the whole trip, and one room for it. */
  lodgingGroupUsd?: number | null;
  lodgingRoomUsd?: number | null;
  /** lodgingUsd is the trip's own hotel prices, not the estimate. */
  lodgingIncluded: boolean;
  /** Who's going and how many rooms they share (a hotel's price is for one room). */
  travelers?: number;
  rooms?: number;
  message: string;
  /** Getting there priced as if the trip suggested travel, for one that doesn't (absent when it does). */
  transportEstimate?: TransportCost | null;
  /** A night in a mid-range room where the trip goes, and each traveler's share of it over the plan's nights. */
  lodgingPerNightUsd?: number | null;
  lodgingEstimateUsd?: number | null;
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
  /** What the last generation did with each must-visit place (missing in a plan from before they were kept). */
  mustVisitResults?: MustVisitResult[];
  budget?: BudgetSummary | null;
  /** The trip's version when this was read (after a generate: the version it will have once saved). */
  version?: number;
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
  mustVisitResults?: MustVisitResult[];
  budget?: BudgetSummary | null;
  /** With includePlan: the plan exactly as GET /plan returns it. Status "enriching" while weather, photos or
   * place details are still coming in (GET /plan, or the trip's workspace, has them a few seconds later). */
  plan?: TripPlanResponse | null;
}

export function createTrip(payload: TripCreatePayload, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    "/trips",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    token,
  ).then(trackTrip);
}

export function listTrips(token?: string): Promise<TripResponse[]> {
  return request<TripResponse[]>("/trips", { method: "GET" }, token).then((trips) => trips.map(trackTrip));
}

export function getTrip(id: string, token?: string): Promise<TripResponse> {
  return request<TripResponse>(`/trips/${encodeURIComponent(id)}`, { method: "GET" }, token).then(trackTrip);
}

export function deleteTrip(id: string, token?: string): Promise<void> {
  return request<void>(`/trips/${encodeURIComponent(id)}`, { method: "DELETE" }, token).then(() => forgetBrowse());
}

export type InviteStatus = "pending" | "accepted" | "declined" | "stale";

export interface Invite {
  id: string;
  tripId: string;
  tripName: string;
  fromUid: string;
  fromUsername: string;
  toUid: string;
  toUsername: string;
  status: InviteStatus;
  createdAt: string;
  respondedAt: string | null;
}

export interface TripMemberListing {
  uid: string;
  /** Null when the member's profile no longer exists. */
  username: string | null;
  role: "owner" | "editor" | string;
  joinedAt: string;
}

export interface PendingInvite {
  uid: string;
  username: string | null;
}

export interface TripMembersResponse {
  members: TripMemberListing[];
  pendingInvites: PendingInvite[];
}

/** Members (owner first) and pending invites of a trip. Members only. */
export function getTripMembers(tripId: string, token?: string): Promise<TripMembersResponse> {
  return request<TripMembersResponse>(`/trips/${encodeURIComponent(tripId)}/members`, { method: "GET" }, token);
}

/** Invite a user to join as an editor. Owner only. */
export function inviteUser(tripId: string, uid: string, token?: string): Promise<Invite> {
  return request<Invite>(
    `/trips/${encodeURIComponent(tripId)}/invites`,
    { method: "POST", body: JSON.stringify({ uid }) },
    token,
  );
}

/** Remove a member (owner), leave the trip (yourself), or cancel a pending invite (a user who isn't a member). */
export function removeMember(tripId: string, uid: string, token?: string): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/members/${encodeURIComponent(uid)}`,
    { method: "DELETE" },
    token,
  ).then(trackTrip);
}

/** The caller's pending invites, newest first. */
export function getMyInvites(token?: string): Promise<Invite[]> {
  return request<Invite[]>("/invites/me", { method: "GET" }, token);
}

export function acceptInvite(inviteId: string, token?: string): Promise<Invite> {
  return request<Invite>(`/invites/${encodeURIComponent(inviteId)}/accept`, { method: "POST" }, token);
}

export function declineInvite(inviteId: string, token?: string): Promise<Invite> {
  return request<Invite>(`/invites/${encodeURIComponent(inviteId)}/decline`, { method: "POST" }, token);
}

export interface MemberLocation {
  userId: string;
  username?: string | null;
  latitude: number;
  longitude: number;
  accuracy: number | null;
  updatedAt: string;
}

/** Share the signed-in member's current position with the trip (turns sharing on). */
export function shareTripLocation(
  tripId: string,
  position: { latitude: number; longitude: number; accuracy?: number | null },
): Promise<MemberLocation> {
  return request<MemberLocation>(`/trips/${encodeURIComponent(tripId)}/location`, {
    method: "PUT",
    body: JSON.stringify(position),
  });
}

/** Last shared position of every member sharing their location (the caller included). Members only. */
export function getTripLocations(tripId: string): Promise<MemberLocation[]> {
  return request<MemberLocation[]>(`/trips/${encodeURIComponent(tripId)}/locations`);
}

/** Stop sharing the signed-in member's location with the trip and delete their last position. */
export function stopSharingTripLocation(tripId: string): Promise<void> {
  return request<void>(`/trips/${encodeURIComponent(tripId)}/location`, { method: "DELETE" });
}

export type SuggestionVote = "up"; // votes for only: there is no vote against

/** Every member's vote on the trip's suggested activities (Story 41), keyed by place id, then by member uid. */
export interface SuggestionVotes {
  votes: Record<string, Record<string, SuggestionVote>>;
  /** Suggestions a majority voted for, and the must-visit place id each became. */
  picked?: Record<string, string>;
  /** Suggestions whose must-visit the trip's owner removed (a veto): votes don't add them again. */
  vetoed?: string[];
  /** After a vote that gave the place a majority: the must-visit place it became, or why it couldn't. */
  mustVisitAdded?: MustVisitPlace | null;
  mustVisitError?: string | null;
  /** After a vote that left a group pick below a majority: the name of the place taken off the must-visit list. */
  mustVisitRemoved?: string | null;
}

/** The suggestion voted on. Its name and position are used only if the vote gives it a majority: it then goes on
 * the trip's must-visit list, found again by name near where it is when its id can't be looked up. */
export interface SuggestionVoteTarget {
  placeId: string;
  name?: string | null;
  latitude?: number | null;
  longitude?: number | null;
}

/** Vote for a suggested activity, or take the vote back (null). Members only. A vote doesn't change the trip's
 * version, but one that gives the place a majority of the trip's members adds it to the must-visit list, which does. */
export function voteOnSuggestion(
  tripId: string,
  place: SuggestionVoteTarget,
  vote: SuggestionVote | null,
): Promise<SuggestionVotes> {
  return request<SuggestionVotes>(`/trips/${encodeURIComponent(tripId)}/suggestion-votes`, {
    method: "PUT",
    body: JSON.stringify({
      placeId: place.placeId,
      vote,
      name: place.name ?? null,
      latitude: place.latitude ?? null,
      longitude: place.longitude ?? null,
    }),
  });
}

export async function generateTripPlan(
  tripId: string,
  payload?: Record<string, unknown>,
  token?: string,
  options: { includePlan?: boolean } = {}
): Promise<GenerateResponse> {
  const query = `?${expectedVersion(tripId)}${options.includePlan ? "&includePlan=true" : ""}`;
  return request<GenerateResponse>(
    `/trips/${encodeURIComponent(tripId)}/generate${query}`,
    {
      method: "POST",
      body: payload ? JSON.stringify(payload) : undefined,
      timeoutMs: GENERATE_TIMEOUT_MS,
    },
    token,
  ).then((generated) => {
    rememberTripVersion(tripId, generated.plan?.version);
    rememberMustVisitResults(tripId, generated.plan ?? generated);
    return generated;
  });
}

/**
 * Generate the trip's plan and return it as GET /plan would, in one round trip (the backend answers generate
 * before the plan is saved, so reading it back would only wait for the save). Also returns the generate
 * response for its warnings.
 */
export async function generateAndGetPlan(
  tripId: string,
  token?: string
): Promise<{ plan: TripPlanResponse; generated: GenerateResponse }> {
  const generated = await generateTripPlan(tripId, undefined, token, { includePlan: true });
  const plan = generated.plan ?? (await getTripPlan(tripId, token));
  rememberTripVersion(tripId, plan.version);
  return { plan, generated };
}

/** One visit as the traveler arranged it: which place, and when. The server fills in everything else. */
export interface PlannedVisitEdit {
  placeId?: string | null;
  /** Names a pinned stop; sent back with the times it has. */
  pinnedId?: string | null;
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
export async function savePlanDays(tripId: string, days: PlanDayEdit[], token?: string): Promise<PlanDay[]> {
  const saved = await request<{ days: PlanDay[]; version: number }>(
    `/trips/${encodeURIComponent(tripId)}/plan/days?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify({ days }) },
    token
  );
  rememberTripVersion(tripId, saved.version);
  return saved.days;
}

export function getTripPlan(tripId: string, token?: string): Promise<TripPlanResponse> {
  return request<TripPlanResponse>(
    `/trips/${encodeURIComponent(tripId)}/plan`,
    { method: "GET" },
    token,
  ).then((plan) => {
    rememberTripVersion(tripId, plan.version);
    rememberMustVisitResults(tripId, plan);
    return plan;
  });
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

/** Everything the planning page shows for a trip, in one request. */
export interface TripWorkspace {
  trip: TripResponse;
  plan: TripPlanResponse;
  /** Road trips with 2+ stops; null for destination trips or when the route can't be drawn right now. */
  route?: TripRouteResult | null;
}

// A workspace read costs hundreds of Firestore reads on the backend (the plan's days and every suggested place), so
// callers that ask at the same moment, e.g. React StrictMode's double-mounted load in development, or a live update
// landing during the first load, share one request. Keyed by the version the tab knew when it asked: once an edit
// of ours or a conflict moves that, the next read is a fresh request.
const workspaceRequests = new Map<string, Promise<TripWorkspace>>();

/** A trip as Browse Trips and the homepage show it: as a visitor sees it, with its ratings and whether it's the
 * caller's. One read on the server (its stored preview). */
export interface TripPreview extends TripWorkspace {
  rating: { average: number | null; count: number };
  mine: boolean;
}

// --- A trip's shared photo album (its members only; backend/app/services/trip_album.py) ---

export interface AlbumLocation {
  name: string;
  placeId?: string | null;
  lat?: number | null;
  lng?: number | null;
}

export interface AlbumPhoto {
  id: string;
  /** The day of the trip it's from (1 = the first); null when not said. */
  day: number | null;
  /** When it was taken, as the camera's clock read it. */
  takenAt: string | null;
  location: AlbumLocation | null;
  caption: string | null;
  width: number;
  height: number;
  uploadedBy: string;
  uploadedByUsername: string | null;
  createdAt: string;
}

/** An entry in a trip's shared journal (beside its photo album). */
export interface JournalEntry {
  id: string;
  text: string;
  day: number | null;
  location: AlbumLocation | null;
  isShared?: boolean;
  /** A member's final entry about the whole trip, written as they wrap it up (one each; no day or place). */
  isFinal?: boolean;
  createdBy: string;
  createdByUsername: string | null;
  createdAt: string;
  updatedAt?: string | null;
}

export function getTripJournal(tripId: string): Promise<{ entries: JournalEntry[] }> {
  return request(`/trips/${encodeURIComponent(tripId)}/journal`);
}

export function addJournalEntry(
  tripId: string,
  entry: { text: string; day: number | null; location: AlbumLocation | null; isShared?: boolean },
): Promise<JournalEntry> {
  return request(`/trips/${encodeURIComponent(tripId)}/journal`, { method: "POST", body: JSON.stringify(entry) });
}

/** Write or rewrite the member's final journal entry about the trip (one each). Refused once the trip has ended. */
export function saveFinalJournalEntry(tripId: string, text: string, isShared = true): Promise<JournalEntry> {
  return request(`/trips/${encodeURIComponent(tripId)}/journal/final`, {
    method: "PUT", body: JSON.stringify({ text, isShared }),
  });
}

export function deleteJournalEntry(tripId: string, entryId: string): Promise<void> {
  return request(`/trips/${encodeURIComponent(tripId)}/journal/${encodeURIComponent(entryId)}`, { method: "DELETE" });
}

export function getTripAlbum(tripId: string): Promise<{ photos: AlbumPhoto[]; remaining: number }> {
  return request(`/trips/${encodeURIComponent(tripId)}/album`);
}

export function addAlbumPhoto(
  tripId: string,
  photo: Blob,
  details: { day: number | null; takenAt: string | null; location: AlbumLocation | null; caption: string },
): Promise<AlbumPhoto> {
  const form = new FormData();
  form.append("photo", photo, "photo.jpg");
  if (details.day != null) form.append("day", String(details.day));
  if (details.takenAt) form.append("takenAt", details.takenAt);
  if (details.location) form.append("location", JSON.stringify(details.location));
  if (details.caption.trim()) form.append("caption", details.caption.trim());
  return request(`/trips/${encodeURIComponent(tripId)}/album`, { method: "POST", body: form, timeoutMs: 60_000 });
}

export function deleteAlbumPhoto(tripId: string, photoId: string): Promise<void> {
  return request(`/trips/${encodeURIComponent(tripId)}/album/${encodeURIComponent(photoId)}`, { method: "DELETE" });
}

/** An album photo (or its thumbnail) as a blob: fetched with the member's token (an <img> can't send one). */
export async function fetchAlbumImage(tripId: string, photoId: string, size: "thumb" | "full"): Promise<Blob> {
  const res = await fetch(
    apiUrl(`/trips/${encodeURIComponent(tripId)}/album/${encodeURIComponent(photoId)}/image?size=${size}`),
    { headers: await authHeaders() },
  );
  if (!res.ok) throw await errorFromResponse(res);
  return res.blob();
}

/** The file name a download's Content-Disposition gives, else `fallback`. */
function attachmentName(res: Response, fallback: string): string {
  const match = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "");
  return match?.[1] ?? fallback;
}

/**
 * Download one of the trip's memories as a zip, with the member's token (a plain link can't send one): "album", every
 * photo at full size; "journal", a .docx per entry (the shared ones and the member's own); "memories", both, in a
 * folder named after the trip.
 */
export async function downloadTripMemories(tripId: string, what: "album" | "journal" | "memories"): Promise<void> {
  const res = await fetch(apiUrl(`/trips/${encodeURIComponent(tripId)}/${what}/download`), { headers: await authHeaders() });
  if (!res.ok) throw await errorFromResponse(res);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = attachmentName(res, what === "album" ? "Trip photos.zip" : what === "journal" ? "Trip journal.zip" : "Trip.zip");
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function getTripPreview(tripId: string, signedIn = false): Promise<TripPreview> {
  // Signed out, the CDN may answer it (the same for everyone). Signed in, the answer says whether the trip is ours:
  // a URL of its own, so no shared cache can hand a member the signed-out copy (whatever it makes of Vary).
  return request<TripPreview>(`/trips/${encodeURIComponent(tripId)}/preview${signedIn ? "?viewer=signed-in" : ""}`);
}

export function getTripWorkspace(tripId: string, token?: string): Promise<TripWorkspace> {
  const key = `${tripId}@${tripVersions.get(tripId) ?? "unknown"}`;
  const inFlight = workspaceRequests.get(key);
  if (inFlight) return inFlight;
  const read: Promise<TripWorkspace> = request<TripWorkspace>(
    `/trips/${encodeURIComponent(tripId)}/workspace`,
    { method: "GET" },
    token,
  )
    .then((workspace) => {
      trackTrip(workspace.trip);
      rememberMustVisitResults(tripId, workspace.plan);
      return workspace;
    })
    .finally(() => {
      if (workspaceRequests.get(key) === read) workspaceRequests.delete(key);
    });
  workspaceRequests.set(key, read);
  return read;
}

export function getTripRoute(tripId: string, token?: string): Promise<TripRouteResult> {
  return request<TripRouteResult>(
    `/trips/${encodeURIComponent(tripId)}/route`,
    { method: "GET" },
    token,
  );
}

export interface BenchmarkPercentile {
  metric: string;
  value: number;
  platformAverage: number;
  percentile: number;
  rankMessage: string;
}

export interface TripWrappedBenchmark {
  tripId: string;
  benchmarks: Record<string, BenchmarkPercentile>;
  superlatives: string[];
}

export function getTripBenchmark(tripId: string, token?: string): Promise<TripWrappedBenchmark> {
  return request<TripWrappedBenchmark>(
    `/trips/${encodeURIComponent(tripId)}/benchmark`,
    { method: "GET" },
    token,
  );
}

/** A traveler's kept Trip Wrapped (backend services/trip_wrapped.py): what it was made from, saved the first time
 * it's opened after the trip; `snapshot` is null until then. The page owns the snapshot's shape. */
export interface KeptWrapped<T> {
  snapshot: T | null;
  generatedAt: string | null;
}

export function getTripWrapped<T>(tripId: string): Promise<KeptWrapped<T>> {
  return request<KeptWrapped<T>>(`/trips/${encodeURIComponent(tripId)}/wrapped`, { method: "GET" });
}

/** Keep this Wrapped; if one was kept already (another tab, another device), that one is returned instead. */
export function saveTripWrapped<T>(tripId: string, snapshot: T): Promise<KeptWrapped<T>> {
  return request<KeptWrapped<T>>(`/trips/${encodeURIComponent(tripId)}/wrapped`, {
    method: "PUT",
    body: JSON.stringify({ snapshot }),
  });
}

export interface RoadTripRouteValidationPayload {
  tripType?: "road_trip" | "destination";
  startingCity?: string;
  startingCityPlaceId?: string;
  endingCity?: string;
  endingCityPlaceId?: string;
  stopsAlongWay?: string[];
  stopsAlongWayPlaceIds?: string[];
  isRoundTrip?: boolean;
  stops?: Array<{ name: string; placeId: string; description?: string }>;
}

export interface RouteValidationResult {
  valid: boolean;
  error?: string;
}

export async function validateRoadTripRoute(
  payload: RoadTripRouteValidationPayload,
  token?: string,
): Promise<RouteValidationResult> {
  try {
    await request<{ valid: boolean }>(
      "/trips/validate-route",
      {
        method: "POST",
        body: JSON.stringify(payload),
        timeoutMs: 30_000, // looks up every stop and routes between them
      },
      token,
    );
    return { valid: true };
  } catch (err: unknown) {
    if (err instanceof ApiError && err.code === "ROUTE_NOT_DRIVABLE") {
      return { valid: false, error: err.message };
    }
    if (err instanceof Error) {
      return { valid: false, error: err.message };
    }
    return {
      valid: false,
      error: "This trip has no available routes between the selected destinations.",
    };
  }
}

export interface AirportLocation {
  iata: string;
  name: string;
  latitude: number;
  longitude: number;
  cityName?: string | null;
}

export interface FlightSegment {
  origin: AirportLocation;
  destination: AirportLocation;
  airline: string;
  airlineCode?: string | null;
  flightNumber: string;
  departingAt: string;
  arrivingAt: string;
  duration: string;
}

export interface FlightRouteResult {
  id?: string | null;
  originAirport: AirportLocation;
  destinationAirport: AirportLocation;
  airline: string;
  flightNumber: string;
  priceUsd?: number | null;
  priceFormatted?: string | null;
  durationText: string;
  stops: number;
  segments: FlightSegment[];
  /** The flight home, when it was searched as a round trip: its own segments and times (empty when not kept). */
  returnSegments?: FlightSegment[];
  waypoints: Array<{ lat: number; lng: number }>;
  bookingUrl?: string | null;
  isLive: boolean;
  /** Whether it's on one of the traveler's preferred airlines (unset when they prefer none). */
  preferred?: boolean | null;
  /** "booking": a flight the traveler booked themselves (an imported confirmation), not a suggestion. "estimate": one
   * Waypoint estimated (see `estimated`). */
  provider?: "ignav" | "duffel" | "scheduled" | "booking" | "estimate" | null;
  nearbyOriginUsed?: string | null;
  nearbyDestinationUsed?: string | null;
  /** Waypoint's own estimate, not a provider's fare: some leg had no flight found, so its price and times are guesses. */
  estimated?: boolean;
}

export interface FlightRouteResponse {
  hasFlight: boolean;
  flight?: FlightRouteResult | null;
  options?: FlightRouteResult[];
  additionalSuggestions?: FlightRouteResult[];
  provider?: "ignav" | "duffel" | "scheduled" | "booking" | "estimate" | null;
  fallbackReason?: string | null;
  nearbyOriginUsed?: string | null;
  nearbyDestinationUsed?: string | null;
  /** Set when the call changed the trip (select, refresh): its new version. */
  tripVersion?: number | null;
  /** With preferred airlines: the chosen flight is on one, another option is, or none found is. */
  preferredMatch?: PreferredAirlineMatch | null;
}

export type PreferredAirlineMatch = "chosen" | "available" | "none";

/** Get live flight route, airport locations and waypoints for a saved destination trip */
export async function getTripFlightRoute(
  tripId: string,
  refresh: boolean = false,
  token?: string,
): Promise<FlightRouteResponse> {
  const qs = refresh ? "?refresh=true" : "";
  const route = await request<FlightRouteResponse>(
    `/trips/${encodeURIComponent(tripId)}/flight-route${qs}`,
    { method: "GET" },
    token,
  );
  rememberTripVersion(tripId, route.tripVersion);
  return route;
}

/** Select and persist an active flight option on the trip plan */
export async function selectTripFlightOption(
  tripId: string,
  optionIndex: number,
  token?: string,
): Promise<FlightRouteResponse> {
  const route = await request<FlightRouteResponse>(
    `/trips/${encodeURIComponent(tripId)}/flight-route/select?${expectedVersion(tripId)}`,
    {
      method: "PUT",
      body: JSON.stringify({ optionIndex }),
    },
    token,
  );
  rememberTripVersion(tripId, route.tripVersion);
  return route;
}

/** Where to book one of a trip's flights (POST /trips/{tripId}/flights/{flightId}/booking-link). */
export interface FlightBookingLink {
  url: string;
  /** Who sells it ("Frontier", "Expedia"); "Google Flights" for the fallback search. */
  provider?: string | null;
  /** A Google Flights search for the route and date: no direct link was found for this flight. */
  fallback: boolean;
  /** The link books only the flight out of a round trip. */
  partial: boolean;
}

/** Look up where to book a trip's flight (its main flight, an option for it, or a side trip's). The backend asks
 * Ignav for a direct airline or agency link, which can take two lookups, hence the longer timeout. */
export function getFlightBookingLink(tripId: string, flightId: string, token?: string): Promise<FlightBookingLink> {
  return request<FlightBookingLink>(
    `/trips/${encodeURIComponent(tripId)}/flights/${encodeURIComponent(flightId)}/booking-link`,
    { method: "POST", timeoutMs: BOOKING_LINK_TIMEOUT_MS },
    token,
  );
}

/** Preview live flight route between departure city and destination using Duffel Air */
export function getFlightRoutePreview(
  origin: string,
  destination: string,
  departureDate: string,
  returnDate?: string,
  airline?: string,
  token?: string,
  excludedAirlines: readonly string[] = [],
): Promise<FlightRouteResponse> {
  const params = new URLSearchParams({
    origin,
    destination,
    departure_date: departureDate,
  });
  if (returnDate) params.set("return_date", returnDate);
  if (airline) params.set("airline", airline);
  for (const a of excludedAirlines) params.append("excludedAirlines", a);
  return request<FlightRouteResponse>(`/trips/flight-route?${params.toString()}`, { method: "GET" }, token);
}

export interface HotelLocation {
  latitude: number;
  longitude: number;
  address?: string | null;
  city?: string | null;
  country?: string | null;
  distanceToCenterKm?: number | null;
}

export interface HotelOption {
  id: string;
  name: string;
  propertyType?: string;
  starRating?: number | null;
  reviewScore?: number | null;
  reviewCount?: number | null;
  pricePerNightUsd: number;
  totalPriceUsd: number;
  currency?: string;
  priceFormatted?: string | null;
  isBenchmarkPrice?: boolean;
  photoUrl?: string | null;
  bookingUrl?: string | null;
  tier: "budget" | "recommended" | "luxury" | string;
  provider: "booking.com" | "osm_benchmark" | string;
  amenities?: string[];
  location?: HotelLocation | null;
  description?: string | null;
}

export interface HotelSearchResponse {
  hasHotels: boolean;
  destination: string;
  checkInDate?: string | null;
  checkOutDate?: string | null;
  nights: number;
  adults?: number;
  hotel?: HotelOption | null;
  options: HotelOption[];
  budgetOptions: HotelOption[];
  recommendedOptions: HotelOption[];
  luxuryOptions: HotelOption[];
  provider: "booking.com" | "osm_benchmark" | string;
  isFallback: boolean;
  fallbackReason?: string | null;
  /** Set when the call changed the trip (select, refresh): its new version. */
  tripVersion?: number | null;
}

/** Preview hotel options for a destination */
export function getHotelsPreview(
  destination: string,
  checkInDate?: string | null,
  checkOutDate?: string | null,
  adults: number = 1,
  lat?: number | null,
  lng?: number | null,
  token?: string,
): Promise<HotelSearchResponse> {
  const params = new URLSearchParams({ destination });
  if (checkInDate) params.set("check_in_date", checkInDate);
  if (checkOutDate) params.set("check_out_date", checkOutDate);
  if (adults > 1) params.set("adults", String(adults));
  if (lat != null) params.set("lat", String(lat));
  if (lng != null) params.set("lng", String(lng));
  return request<HotelSearchResponse>(`/trips/hotels?${params.toString()}`, { method: "GET" }, token);
}

/** Get hotel options for a saved trip */
export async function getTripHotels(
  tripId: string,
  refresh: boolean = false,
  token?: string,
): Promise<HotelSearchResponse> {
  const query = refresh ? "?refresh=true" : "";
  const hotels = await request<HotelSearchResponse>(
    `/trips/${encodeURIComponent(tripId)}/hotels${query}`,
    { method: "GET", timeoutMs: HOTEL_TIMEOUT_MS },
    token,
  );
  rememberTripVersion(tripId, hotels.tripVersion);
  return hotels;
}

/** One flight of a destination trip's side trips (see backend services/flights/side_trips.py). */
export interface SideTripLeg {
  index: number;
  kind: "round_trip" | "one_way" | string;
  origin: string;
  destination: string;
  departDate: string;
  returnDate?: string | null;
  hasFlight: boolean;
  flight?: FlightRouteResult | null;
  options?: FlightRouteResult[];
  provider?: string | null;
  fallbackReason?: string | null;
  preferredMatch?: PreferredAirlineMatch | null;
}

/** How a destination trip's extra destinations are reached: flown (every leg has a flight) or driven (one doesn't,
 * with `note` saying why). Empty `legs` when the trip has none or flights can't be searched. */
export interface SideTripFlights {
  mode: "flight" | "road" | string;
  note?: string | null;
  legs: SideTripLeg[];
  /** Set when the call changed the trip (a flight picked): its new version. */
  tripVersion?: number | null;
}

/** A city or national park worth adding to the trip as a stop of its own (backend search/suggested_places.py). */
export interface SuggestedPlace {
  placeId: string;
  name: string;
  latitude: number;
  longitude: number;
  kind: "city" | "park";
  /** What draws people there, in a few words ("Historic center", "National park"). */
  reason: string;
  summary?: string | null;
  population?: number | null;
  /** Destination trips: km from the main destination. Road trips: km off the road. */
  distanceKm: number;
  /** Road trips: how far along the drive it lies. */
  alongKm?: number | null;
  /** How it rated as a place worth a trip of its own, 0-100 (backend places/destination_rules.py). */
  score?: number | null;
  /** Cities by size ("major", "medium", "small"), a smaller place known for tourism ("town"), or a park or sight. */
  tier?: "major" | "medium" | "small" | "town" | "sight" | null;
  /** Its photo, found once and kept with the plan, or that none was (photoChecked: the card shows a map). */
  imageUrl?: string | null;
  imageCredit?: string | null;
  imageCreditUrl?: string | null;
  photoChecked?: boolean;
}

export interface TripSuggestedPlaces {
  places: SuggestedPlace[];
  /** Why there are none, when that isn't just "none found" (no list of places near the trip, no plan yet). */
  note?: string | null;
}

/** Cities and parks worth adding to the trip: near its main destination, or just off the road it drives. */
export async function getTripSuggestedPlaces(tripId: string, token?: string): Promise<TripSuggestedPlaces> {
  return request<TripSuggestedPlaces>(`/trips/${encodeURIComponent(tripId)}/suggested-places`, { method: "GET" }, token);
}

/**
 * Add a suggested city or park to the trip: an additional destination on a destination trip, a stop along the way
 * on a road trip (where it adds the least driving). Generate the trip again afterwards to plan it in.
 */
export async function addTripAdditionalLocation(
  tripId: string,
  place: Pick<SuggestedPlace, "name" | "latitude" | "longitude">,
  token?: string,
): Promise<TripResponse> {
  return request<TripResponse>(
    `/trips/${encodeURIComponent(tripId)}/additional-locations?${expectedVersion(tripId)}`,
    {
      method: "POST",
      body: JSON.stringify({ name: place.name, latitude: place.latitude, longitude: place.longitude }),
      timeoutMs: 20_000, // finds the place with the location search first
    },
    token,
  ).then(trackTrip);
}

/** The flights to a destination trip's extra destinations, or why they are driven. */
export async function getTripSideTripFlights(tripId: string, token?: string): Promise<SideTripFlights> {
  return request<SideTripFlights>(`/trips/${encodeURIComponent(tripId)}/flights/side-trips`, { method: "GET" }, token);
}

/** Keep the flight picked for one side-trip leg with the trip; optionIndex counts the leg's options as shown. */
export async function selectSideTripFlight(
  tripId: string,
  legIndex: number,
  optionIndex: number,
  token?: string,
): Promise<SideTripFlights> {
  const flights = await request<SideTripFlights>(
    `/trips/${encodeURIComponent(tripId)}/flights/side-trips/select?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify({ legIndex, optionIndex }) },
    token,
  );
  rememberTripVersion(tripId, flights.tripVersion);
  return flights;
}

/** Hotel suggestions for one place a road trip sleeps: a stop it stays at, or a night on the road. */
export interface StayHotels {
  kind: "stop" | "road" | string;
  stopIndex?: number | null;
  placeId?: string | null;
  name: string;
  latitude: number;
  longitude: number;
  checkInDate: string;
  checkOutDate: string;
  nights: number;
  /** The days (YYYY-MM-DD) whose night is spent here. */
  dates: string[];
  hotels: HotelSearchResponse;
}

export interface TripStayHotels {
  stays: StayHotels[];
}

/** Hotel options for every place a road trip sleeps, with coordinates and the nights each covers. */
export async function getTripStayHotels(tripId: string, token?: string): Promise<TripStayHotels> {
  return request<TripStayHotels>(
    `/trips/${encodeURIComponent(tripId)}/hotels/stays`,
    // Every night's stay is looked up in this one request: a long road trip's take longer than an ordinary
    // request, and one given up early shows "Hotels cannot be located" though the hotels were being found.
    { method: "GET", timeoutMs: HOTEL_TIMEOUT_MS },
    token,
  );
}

/** Save the hotel picked for the stay (a stop's, or a night on the road) that starts on checkInDate. */
export async function selectStayHotel(
  tripId: string,
  payload: { checkInDate: string; kind: string; hotelId: string },
  token?: string,
): Promise<StayHotels> {
  const stay = await request<StayHotels>(
    `/trips/${encodeURIComponent(tripId)}/hotels/stays/select?${expectedVersion(tripId)}`,
    { method: "PUT", body: JSON.stringify(payload) },
    token,
  );
  rememberTripVersion(tripId, stay.hotels.tripVersion);
  return stay;
}

/** Select active hotel option for a saved trip */
export async function selectTripHotel(
  tripId: string,
  payload: { optionIndex?: number; hotelId?: string },
  token?: string,
): Promise<HotelSearchResponse> {
  const hotels = await request<HotelSearchResponse>(
    `/trips/${encodeURIComponent(tripId)}/hotels/select?${expectedVersion(tripId)}`,
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
    token,
  );
  rememberTripVersion(tripId, hotels.tripVersion);
  return hotels;
}

// ─── Events and pinned items (Story 10) ──────────────────────────────────────

export type EventKind = "music" | "sports" | "arts" | "film" | "family" | "other";

export interface TripEvent {
  id: string;
  name: string;
  url?: string | null;
  image?: string | null;
  venue: { name: string; lat: number; lng: number; placeId?: string | null };
  localDate: string; // YYYY-MM-DD
  /** "HH:MM", or null when the time isn't announced yet (timeTBA). */
  localTime?: string | null;
  timeTBA: boolean;
  timezone?: string | null;
  classification: EventKind;
  priceRange?: { min?: number | null; max?: number | null; currency?: string | null } | null;
}

export interface TripEventsResponse {
  date: string;
  events: TripEvent[];
  /** False when events can't be had right now (no key, the provider failed): say so instead of "none found". */
  available: boolean;
  reason?: "not_configured" | "provider_error" | "no_location" | null;
  /** "sample": a deployment without Ticketmaster shows sample events, labeled "Sample events". */
  source: "ticketmaster" | "fixture" | "cache" | "sample";
}

export interface PinnedItem {
  id: string;
  title: string;
  date: string;
  startTime: string;
  endTime: string;
  timezone?: string | null;
  venue: { name: string; lat: number; lng: number; placeId?: string | null };
  kind: "event" | "booking";
  sourceRef?: { provider: string; id: string; url?: string | null } | null;
  /** On a "booking" (imported from a confirmation): the booking as made, for its card. */
  booking?: PinnedBooking | null;
  /** A flight booking that's the trip's flight in place of the one suggested (it comes back when this is removed). */
  replacesFlight?: boolean;
  addedBy: string;
  addedAt: string;
  /** Outside the trip's dates since they changed: kept, with no stop, for the traveler to decide. */
  flagged: boolean;
}

/** An imported booking's details. The item's own date and times are its slot in the plan (a hotel's is check-in);
 * `endDate`/`endTime` are when it ends as booked, `endDate` only when that's another day. */
export interface PinnedBooking {
  type: BookingType;
  confirmationNumber?: string | null;
  address?: string | null;
  notes?: string | null;
  endDate?: string | null;
  endTime?: string | null;
  flight?: BookedFlight | null;
}

/** A flight booking's own details, as the confirmation printed them. A flight landing on the trip's first day becomes
 * the trip's flight. */
export interface BookedFlight {
  /** IATA codes ("JFK"). */
  fromAirport?: string | null;
  toAirport?: string | null;
  airline?: string | null;
  /** "AF 7" */
  flightNumber?: string | null;
}

export interface PinnedItemCreate {
  title: string;
  date: string;
  startTime: string;
  endTime: string;
  timezone?: string | null;
  venue: { name: string; lat: number; lng: number; placeId?: string | null };
  kind?: "event";
  sourceRef?: { provider: string; id: string; url?: string | null } | null;
}

/** A stop that made way for a pinned item: back in the suggestions, a meal moved (new times) or dropped. */
export interface DisplacedStop {
  placeId?: string | null;
  name: string;
  startTime: string;
  endTime: string;
  reason: "suggested" | "meal_moved" | "meal_dropped";
  newStartTime?: string | null;
  newEndTime?: string | null;
}

export interface PinnedItemAdded {
  item: PinnedItem;
  version: number;
  day?: PlanDay | null;
  displaced: DisplacedStop[];
  warnings: string[];
  /** A flight booking that became the trip's flight in place of the one suggested. */
  replacedFlight?: boolean;
}

/** Events near the trip on one of its days. Any member. */
export function getDayEvents(tripId: string, date: string, token?: string): Promise<TripEventsResponse> {
  return request<TripEventsResponse>(
    `/trips/${encodeURIComponent(tripId)}/events?date=${encodeURIComponent(date)}`,
    {},
    token,
  );
}

/** Pin an item (an event) to a day at its time; its stop goes into that day. Owners and editors. */
export async function addPinnedItem(tripId: string, item: PinnedItemCreate, token?: string): Promise<PinnedItemAdded> {
  const added = await request<PinnedItemAdded>(
    `/trips/${encodeURIComponent(tripId)}/pinned-items?${expectedVersion(tripId)}`,
    { method: "POST", body: JSON.stringify(item) },
    token,
  );
  rememberTripVersion(tripId, added.version);
  return added;
}

/** Remove a pinned item and its stop. Owners and editors. */
export async function removePinnedItem(tripId: string, itemId: string, token?: string): Promise<void> {
  const removed = await request<{ version: number }>(
    `/trips/${encodeURIComponent(tripId)}/pinned-items/${encodeURIComponent(itemId)}?${expectedVersion(tripId)}`,
    { method: "DELETE" },
    token,
  );
  rememberTripVersion(tripId, removed.version);
}

// ---- Imported bookings (Sprint 3 Story 8) ----
// A confirmation (PDF, screenshot or pasted email) is read into bookings for the traveler to check and correct, then
// each one saved is pinned at its time like an event (kind "booking"), with the day planned around it.

export type BookingType = "flight" | "hotel" | "restaurant" | "tour";

/** Where a booking is. Coordinates are set once the place is matched to a real one (needed to save it). */
export interface BookingVenue {
  name: string;
  address?: string | null;
  lat?: number | null;
  lng?: number | null;
  placeId?: string | null;
}

/** A booking as read from a confirmation: only what it showed, anything else left empty for the traveler to fill. */
export interface FoundBooking {
  type?: BookingType | null;
  title: string;
  /** YYYY-MM-DD: the day it starts (departure, check-in, the reservation). */
  date?: string | null;
  startTime?: string | null;
  /** YYYY-MM-DD, when it ends on another day (an overnight flight's arrival, a hotel's check-out). */
  endDate?: string | null;
  endTime?: string | null;
  confirmationNumber?: string | null;
  venue?: BookingVenue | null;
  notes?: string | null;
  flight?: BookedFlight | null;
}

export interface BookingsRead {
  bookings: FoundBooking[];
  /** Why less could be read than expected ("The PDF has no text to read"). */
  note?: string | null;
}

export interface BookingCreate {
  type: BookingType;
  title: string;
  date: string;
  startTime: string;
  endDate?: string | null;
  endTime: string;
  confirmationNumber?: string | null;
  venue: { name: string; address?: string | null; lat: number; lng: number; placeId?: string | null };
  notes?: string | null;
  flight?: BookedFlight | null;
}

// Reading a confirmation is one vision-model call; a scanned PDF or a busy model takes longer than an ordinary request.
const READ_BOOKING_TIMEOUT_MS = 45_000;

/** Read the bookings in a confirmation file (PDF, PNG, JPEG or WebP). Nothing is saved. Owners and editors. Rejects
 * with an ApiError for a file of the wrong type (415), over 10 MB (413) or that can't be read (422). */
export function readBookingFile(tripId: string, file: File, token?: string): Promise<BookingsRead> {
  const form = new FormData();
  form.append("file", file, file.name);
  return request<BookingsRead>(
    `/trips/${encodeURIComponent(tripId)}/bookings/read`,
    { method: "POST", body: form, timeoutMs: READ_BOOKING_TIMEOUT_MS },
    token,
  );
}

/** Read the bookings in a confirmation email's pasted text. Nothing is saved. Owners and editors. */
export function readBookingText(tripId: string, text: string, token?: string): Promise<BookingsRead> {
  return request<BookingsRead>(
    `/trips/${encodeURIComponent(tripId)}/bookings/read`,
    { method: "POST", body: JSON.stringify({ text }), timeoutMs: READ_BOOKING_TIMEOUT_MS },
    token,
  );
}

/** Save a checked booking: it's pinned at its time and the day's other stops move around it (listed in
 * `displaced`). Owners and editors. Refused with 400 already_pinned for one saved before, or a 422 that says why
 * (outside_trip_dates, invalid_time, pinned_overlap, must_visit_overlap, venue_unreachable). */
export async function addBooking(tripId: string, booking: BookingCreate, token?: string): Promise<PinnedItemAdded> {
  const added = await request<PinnedItemAdded>(
    `/trips/${encodeURIComponent(tripId)}/bookings?${expectedVersion(tripId)}`,
    { method: "POST", body: JSON.stringify(booking) },
    token,
  );
  rememberTripVersion(tripId, added.version);
  return added;
}

/** A stop or meal a removed booking had made way for: put back at its time, or why it wasn't. */
export interface RestoredStop {
  placeId?: string | null;
  name: string;
  date: string;
  startTime: string;
  endTime: string;
  restored: boolean;
  /** "Its time (14:00) is taken now.", "It's already in the plan.", "The plan was made again since…" */
  whyNot?: string | null;
}

export interface BookingRemoved {
  /** Each stop it had made way for, with whether it went back. */
  restored: RestoredStop[];
  /** A booked flight that was the trip's flight: the suggested one is back. */
  flightRestored: boolean;
}

/** Remove an imported booking and its stop, putting back what it made way for where that still fits (and the
 * suggested flight, for a booked flight that replaced it). Owners and editors. */
export async function removeBooking(tripId: string, itemId: string, token?: string): Promise<BookingRemoved> {
  const removed = await request<{ version: number; restored?: RestoredStop[]; flightRestored?: boolean }>(
    `/trips/${encodeURIComponent(tripId)}/bookings/${encodeURIComponent(itemId)}?${expectedVersion(tripId)}`,
    { method: "DELETE" },
    token,
  );
  rememberTripVersion(tripId, removed.version);
  return { restored: removed.restored ?? [], flightRestored: Boolean(removed.flightRestored) };
}

// ---- Regenerating one day (Story 11) ------------------------------------------------------------------------------

/** How the traveler wants one day planned again. "default" pace is the trip's own. */
export interface DayConstraints {
  pace: "default" | "relaxed";
  indoorOnly: boolean;
  avoid: { placeIds: string[]; categories: string[] };
}

/** A regenerated day before it's saved: the day, its hash (Apply sends it back) and the before/after diff the trip page
 * previews like an assistant change. */
export interface RegeneratedDay {
  day: PlanDay;
  hash: string;
  preview: { days: import("@/lib/assistant").AssistantDayDiff[] };
}

export interface RegeneratedDayApplied {
  /** The change set it was saved as: Undo is POST /trips/{tripId}/assistant/changes/{changeId}/undo. */
  changeId: string;
  day: PlanDay;
  version: number;
}

export const REGENERATE_PREVIEW_CHANGED_CODE = "REGENERATE_PREVIEW_CHANGED";

const regenerateUrl = (tripId: string, date: string, step: "preview" | "apply") =>
  `/trips/${encodeURIComponent(tripId)}/plan/days/${encodeURIComponent(date)}/regenerate/${step}`;

/** Plan one day again with these settings. Nothing is saved. 400 (with the reason) for a day that can't be. */
export function previewDayRegeneration(
  tripId: string,
  date: string,
  constraints: DayConstraints,
  excludeIds: string[] = [],
): Promise<RegeneratedDay> {
  return request<RegeneratedDay>(regenerateUrl(tripId, date, "preview"), {
    method: "POST",
    body: JSON.stringify({ constraints, excludeIds }),
  });
}

/** Save the previewed day. 409 when it would come out differently now (REGENERATE_PREVIEW_CHANGED) or the trip changed
 * (trip_conflict): preview it again. */
export async function applyDayRegeneration(
  tripId: string,
  date: string,
  constraints: DayConstraints,
  excludeIds: string[],
  hash: string,
): Promise<RegeneratedDayApplied> {
  const applied = await request<RegeneratedDayApplied>(
    `${regenerateUrl(tripId, date, "apply")}?${expectedVersion(tripId)}`,
    { method: "POST", body: JSON.stringify({ constraints, excludeIds, hash }) },
  );
  rememberTripVersion(tripId, applied.version);
  return applied;
}

/** True when a regenerated day can't be applied because the trip changed since its preview. */
export function isStaleRegeneration(err: unknown): boolean {
  return (
    isTripConflict(err) || (err instanceof ApiError && err.status === 409 && err.code === REGENERATE_PREVIEW_CHANGED_CODE)
  );
}

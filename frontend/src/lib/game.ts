// The photo guessing game (backend app/routers/game.py): a round shows a place's photo, the traveler drops a pin where
// they think it is (and may name the city for a bonus), the place is revealed, and they keep it in their suitcase or
// toss it. Later rounds lean toward what they keep, and the suitcase becomes a trip: the most-kept city is the
// destination and its kept places are must-visits.

import { ApiError, apiRequest, apiUrl, authHeaders, type TripResponse } from "@/lib/api";

export interface GameRound {
  roundId: string;
  /** The photo, served by the API (its own address would name the place): fetch it with the auth header. */
  photoPath: string;
  streetViewImageId: string | null;
}

export interface LatLng {
  lat: number;
  lng: number;
}

export interface GamePlace {
  placeId: string;
  name: string;
  summary: string;
  /** What kind of place it is, for its card: "Church", "Opera house". */
  type: string;
  city: string;
  country: string;
  location: LatLng;
  photoCredit: string | null;
  photoCreditUrl: string | null;
}

export interface GuessResult {
  distanceKm: number;
  distancePoints: number;
  cityNamed: boolean;
  cityCorrect: boolean;
  cityBonus: number;
  points: number;
  maxPoints: number;
  place: GamePlace;
}

export interface GameTripSkip {
  placeId: string;
  name: string;
  reason: string;
}

export interface GameTripResult {
  trip: TripResponse;
  destination: string;
  mustVisit: string[];
  styles: string[];
  skipped: GameTripSkip[];
}

export interface GameTripRequest {
  startDate: string; // YYYY-MM-DD
  endDate: string;
  budget: number;
  pace: "relaxed" | "moderate" | "packed";
}

/** Mapillary's client token, for the street view: the browser loads the 360° images itself. Without it, photos only. */
export const MAPILLARY_TOKEN = process.env.NEXT_PUBLIC_MAPILLARY_TOKEN || "";

/** The page of a Mapillary image, for its credit (only after the reveal: the page shows where it is). */
export function streetViewUrl(imageId: string): string {
  return `https://www.mapillary.com/app/?pKey=${encodeURIComponent(imageId)}`;
}

/** Rounds in one game. The suitcase carries over from game to game. */
export const ROUNDS_PER_GAME = 5;

export function startRound(): Promise<GameRound> {
  return apiRequest<GameRound>("/game/rounds", { method: "POST" });
}

export function submitGuess(roundId: string, guess: LatLng, city: string): Promise<GuessResult> {
  const named = city.trim();
  return apiRequest<GuessResult>(`/game/rounds/${encodeURIComponent(roundId)}/guess`, {
    method: "POST",
    body: JSON.stringify({ lat: guess.lat, lng: guess.lng, ...(named ? { city: named } : {}) }),
  });
}

export function setVerdict(roundId: string, keep: boolean): Promise<{ kept: boolean; suitcaseSize: number }> {
  return apiRequest(`/game/rounds/${encodeURIComponent(roundId)}/verdict`, {
    method: "PUT",
    body: JSON.stringify({ keep }),
  });
}

export async function getSuitcase(): Promise<GamePlace[]> {
  return (await apiRequest<{ places: GamePlace[] }>("/game/suitcase")).places;
}

/** Takes a kept place out of the suitcase. Taking out one that's already gone is fine. */
export function removeFromSuitcase(placeId: string): Promise<void> {
  return apiRequest<void>(`/game/suitcase/${encodeURIComponent(placeId)}`, { method: "DELETE" });
}

/** Takes every place out of the suitcase. */
export function emptySuitcase(): Promise<void> {
  return apiRequest<void>("/game/suitcase", { method: "DELETE" });
}

export function buildTripFromSuitcase(body: GameTripRequest): Promise<GameTripResult> {
  // It finds each kept place on the map before creating the trip: longer than an ordinary request.
  return apiRequest<GameTripResult>("/game/trip", { method: "POST", body: JSON.stringify(body), timeoutMs: 30_000 });
}

/** The round's photo as an object URL (revoke it when done). The API serves it only with the player's token. */
export async function fetchRoundPhoto(photoPath: string, signal?: AbortSignal): Promise<string> {
  const res = await fetch(apiUrl(photoPath), { headers: await authHeaders(), signal });
  if (!res.ok) throw new ApiError(res.status, "GAME_PHOTO_UNAVAILABLE", "We couldn't load this round's photo.");
  return URL.createObjectURL(await res.blob());
}

/** "38 km", "1,204 km", "under 1 km". */
export function formatDistance(km: number): string {
  if (km < 1) return "under 1 km";
  return `${Math.round(km).toLocaleString("en-US")} km`;
}

export function formatPoints(points: number): string {
  return points.toLocaleString("en-US");
}

/** A word on how close the guess was, from its distance points (out of 5,000). */
export function closenessWord(distancePoints: number): string {
  if (distancePoints >= 4900) return "Spot on!";
  if (distancePoints >= 3500) return "So close.";
  if (distancePoints >= 1800) return "Right part of the world.";
  if (distancePoints >= 500) return "A fair way off.";
  return "Other side of the world.";
}

export interface CountryGroup {
  country: string;
  places: GamePlace[];
}

/** The suitcase by country, the country with the most kept places first (ties: the one kept most recently). */
export function groupByCountry(places: GamePlace[]): CountryGroup[] {
  const groups = new Map<string, GamePlace[]>();
  for (const place of places) {
    const list = groups.get(place.country) ?? [];
    list.push(place);
    groups.set(place.country, list);
  }
  // `places` is newest first, so a Map keeps countries in the order of their latest keep.
  return [...groups].map(([country, list]) => ({ country, places: list }))
    .sort((a, b) => b.places.length - a.places.length);
}

/** The city a trip from this suitcase would go to: the one with the most kept places, as the backend picks it. */
export function likelyDestination(places: GamePlace[]): string | null {
  const counts = new Map<string, { label: string; count: number; latest: number }>();
  places.forEach((p, i) => {
    const key = `${p.city.toLowerCase()}|${p.country.toLowerCase()}`;
    const entry = counts.get(key) ?? { label: `${p.city}, ${p.country}`, count: 0, latest: Infinity };
    entry.count += 1;
    entry.latest = Math.min(entry.latest, i); // newest first: a lower index is more recent
    counts.set(key, entry);
  });
  let best: { label: string; count: number; latest: number } | null = null;
  for (const entry of counts.values()) {
    if (!best || entry.count > best.count || (entry.count === best.count && entry.latest < best.latest)) best = entry;
  }
  return best?.label ?? null;
}

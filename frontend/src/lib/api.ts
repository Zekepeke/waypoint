const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export type AuthProvider = "password" | "google.com";

export interface UserProfile {
  uid: string;
  username: string;
  email: string;
  authProvider: AuthProvider;
  photoUrl: string | null;
  createdAt: string;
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

async function request<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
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
  throw new ApiError(
    res.status,
    body.error?.code ?? "INTERNAL_ERROR",
    body.error?.message ?? "Something went wrong. Please try again.",
    body.error?.field ?? null,
  );
}

export function createProfile(username: string, idToken: string): Promise<UserProfile> {
  return request<UserProfile>("/user", { method: "POST", body: JSON.stringify({ username }) }, idToken);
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

export interface TripPreferencesPayload {
  budget?: number;
  pace?: Pace;
  tripStyles?: string[];
  maxOffPathMiles?: number;
  preferredAirline?: string | null;
  preferredHotel?: string | null;
  suggestHotels?: boolean;
  suggestTransport?: boolean;
  maxDriveHoursPerDay?: number;
  stopFrequency?: "few" | "some" | "many";
  detourKm?: number;
  routeStyle?: "fastest" | "scenic";
}

export interface TripCreatePayload {
  name: string;
  tripType: TripType;
  startDate: string;
  endDate: string;
  isRoundTrip?: boolean;
  visibility?: Visibility;
  primaryDestination?: string;
  additionalStops?: string[];
  startingCity?: string;
  endingCity?: string;
  stopsAlongWay?: string[];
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
  visibility: Visibility;
  destinationSummary: string;
  primaryDestination?: string | null;
  additionalStops: string[];
  startingCity?: string | null;
  endingCity?: string | null;
  stopsAlongWay: string[];
  preferences: TripPreferencesPayload;
  tripMembers: Record<string, TripMember>;
  createdAt: string;
  updatedAt: string;
  shareLink: string | null;
  packingList: string[];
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



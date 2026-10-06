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

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  const token = await currentToken();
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

export function createTrip(payload: TripCreatePayload): Promise<TripResponse> {
  return request<TripResponse>("/trips", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listTrips(): Promise<TripResponse[]> {
  return request<TripResponse[]>("/trips", { method: "GET" });
}

export function getTrip(id: string): Promise<TripResponse> {
  return request<TripResponse>(`/trips/${encodeURIComponent(id)}`, { method: "GET" });
}

export function deleteTrip(id: string): Promise<void> {
  return request<void>(`/trips/${encodeURIComponent(id)}`, { method: "DELETE" });
}



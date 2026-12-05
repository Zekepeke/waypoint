/** Central place for flow-chart destinations so pages can be retargeted in one edit. */
export const routes = {
  landing: "/",
  createAccount: "/register",
  login: "/login",
  forgotPassword: "/forgot-password",
  resetPassword: "/reset-password",
  myTrips: "/trips",
  createTrip: "/trips/create",
  browseTrips: "/browse",
  /** The photo guessing game (app/game): guess where places are, keep the ones you'd visit, plan a trip from them. */
  game: "/game",
  profile: "/profile",
  preferences: "/profile?tab=preferences",
  account: "/profile?tab=username",
  completeProfile: "/complete-profile",
  calendar: "/calendar",
  tripCalendar: (id: string) => `/calendar?id=${encodeURIComponent(id)}`,
  /** The trip's group packing list (app/packing). Members only. */
  tripPacking: (id: string) => `/packing?id=${encodeURIComponent(id)}`,
  /** The trip's group budget: estimate, expenses, balances and paying back (app/budget). Members only. */
  tripBudget: (id: string) => `/budget?id=${encodeURIComponent(id)}`,
  /** A trip as Browse Trips and the homepage show it: a showcase to look through and copy (app/trip-preview). Open to
   * anyone for a public trip. A share link opens the planner's read-only view instead (/trip-planning?id=...). */
  tripPreview: (id: string) => `/trip-preview?id=${encodeURIComponent(id)}`,
  /** The landing page's example trip ("See an example trip"): a public plan anyone can open read-only, signed in or
   * not. Seeded by scripts/seed_demo_trip.py (backend/app/premade/demo.py: DEMO_TRIP_ID). */
  exampleTrip: "/trip-planning?id=example-trip",
} as const;

/** Returns `next` only if it is a same-origin relative path ("/x", never "//host" or "/\host"). */
export function safeNextPath(next: string | null | undefined): string | null {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return null;
  // Reject control characters that browsers strip, which could turn "/\t/host" into "//host".
  if (/[\u0000-\u001f]/.test(next)) return null;
  return next;
}

/** Where to send the user after signing in: the `next` query param when safe, else My Trips. Client-only. */
export function postAuthDestination(): string {
  return safeNextPath(new URLSearchParams(window.location.search).get("next")) ?? routes.myTrips;
}

/**
 * The username screen, carrying a safe `next` through so the original destination survives.
 * Defaults to the current URL's `?next=`; route guards pass the page being protected. Client-only.
 */
export function completeProfileDestination(target?: string): string {
  const next = safeNextPath(target ?? new URLSearchParams(window.location.search).get("next"));
  return next ? `${routes.completeProfile}?next=${encodeURIComponent(next)}` : routes.completeProfile;
}

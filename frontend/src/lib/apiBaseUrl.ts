/** Local backend used by `next dev` (and the unit tests) when NEXT_PUBLIC_API_BASE_URL isn't set. */
const DEV_FALLBACK = "http://localhost:8000";

/**
 * Where the FastAPI backend lives, from NEXT_PUBLIC_API_BASE_URL (inlined at build time, so changing it needs a
 * rebuild). Only `next dev` and vitest fall back to localhost: a production build without it logs an error and calls
 * nothing on a visitor's machine, instead of quietly asking their localhost.
 */
function resolveApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  if (configured) return configured.replace(/\/+$/, "");
  if (process.env.NODE_ENV === "development" || process.env.NODE_ENV === "test") return DEV_FALLBACK;
  console.error(
    "Waypoint: NEXT_PUBLIC_API_BASE_URL is not set, so the app can't reach its backend. " +
      "Set it to the backend's URL (see DEPLOY.md) and rebuild.",
  );
  return "";
}

export const API_BASE_URL = resolveApiBaseUrl();

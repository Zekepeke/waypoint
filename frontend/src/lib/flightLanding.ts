import type { FlightRouteResult } from "@/lib/api";

/** When a flight lands at its destination, as the airline gives it (local time there): its last segment's arrival. */
export function landingOf(flight: FlightRouteResult | null | undefined): string | null {
  const segments = flight?.segments ?? [];
  return segments.length > 0 ? segments[segments.length - 1].arrivingAt || null : null;
}

/** "Tue, Jun 2 at 8:30 PM": a landing time as the traveler reads it, in the clock time it lands at. */
export function landingText(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso);
  if (!m) return iso;
  const [, y, mo, d, h, mi] = m.map(Number);
  const day = new Date(Date.UTC(y, mo - 1, d));
  const date = day.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
  return `${date} at ${((h + 11) % 12) + 1}:${String(mi).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`;
}

import type { LogisticsKind } from "@/lib/calendarLogistics";

export type TravelIconKind = LogisticsKind | "walk";

// Simple line icons (no emoji): a figure walking, a car, a plane, a bed, a key to check in, a suitcase to check out.
const PATHS: Record<TravelIconKind, string> = {
  walk: "M13 4.5a1.5 1.5 0 1 0 0-.01M10 21l2-6 3 3v3M9 12l2-4 3 1 2 3M11 8l-2 5",
  drive: "M5 16V11l2-5h10l2 5v5M3 16h18M7 19a1 1 0 1 0 0-.01M17 19a1 1 0 1 0 0-.01M5 11h14",
  flight: "M10.5 13.5L3 11l1.5-1.5 8 1L17 6c1-1 3-1.5 3.5-1S20 7.5 19 8.5L14.5 13l1 8L14 22.5l-2.5-7.5-3.5 3.5V21L6.5 22 5 18l-3-1.5L3.5 15h2.5z",
  checkin: "M8 14a4 4 0 1 1 3.5-6M11 10h10M18 10v3M21 10v3",
  night: "M3 18V8M3 14h18v4M21 14v-2a3 3 0 0 0-3-3h-7v5M7 12a1.5 1.5 0 1 0 0-.01",
  checkout: "M6 8h12v12H6zM9 8V5h6v3M10 12v4M14 12v4",
};

/** A day's travel and stays, as a small icon beside its line in the schedule. */
export default function TravelIcon({ kind }: { kind: TravelIconKind }) {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[kind]} />
    </svg>
  );
}

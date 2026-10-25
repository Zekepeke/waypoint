// How trip members' shared locations look, the same on their map pins and in the locations panel.

// A color per member (stable across polls), none of them amber (the itinerary) or sky (you).
const MEMBER_COLORS = ["#8b5cf6", "#ec4899", "#10b981", "#ef4444", "#6366f1", "#14b8a6", "#f97316", "#84cc16"];

/** Your own position's color: the "you are here" dot, its accuracy circle and your row in the panel. */
export const SELF_COLOR = "#0ea5e9"; // sky-500

/** Older than this, a member's position is shown faded: it's where they were, not where they are. */
export const MEMBER_STALE_MS = 15 * 60_000;

export function memberColor(userId: string): string {
  let hash = 0;
  for (const ch of userId) hash = (hash * 31 + ch.charCodeAt(0)) | 0;
  return MEMBER_COLORS[Math.abs(hash) % MEMBER_COLORS.length];
}

export function memberInitial(name: string): string {
  return name.charAt(0).toUpperCase();
}

export function isStale(iso: string, now: number): boolean {
  return now - new Date(iso).getTime() > MEMBER_STALE_MS;
}

export function formatAgo(iso: string, now: number): string {
  const minutes = Math.floor((now - new Date(iso).getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

/** "±12 m" / "±1.4 km": how far off a position may be. */
export function formatAccuracy(meters: number): string {
  return meters < 1000 ? `±${Math.round(meters)} m` : `±${(meters / 1000).toFixed(1)} km`;
}

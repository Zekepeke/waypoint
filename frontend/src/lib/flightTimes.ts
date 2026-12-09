/** Formats an ISO datetime string (e.g. "2026-06-15T18:00:00") into a readable time "6:00 PM". */
export function formatFlightTime(isoString?: string | null): string {
  if (!isoString) return "";
  try {
    const d = new Date(isoString);
    if (isNaN(d.getTime())) {
      if (/^\d{2}:\d{2}/.test(isoString)) return isoString.slice(0, 5);
      return isoString;
    }
    return d.toLocaleTimeString("en-US", {
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
    });
  } catch {
    return isoString ?? "";
  }
}

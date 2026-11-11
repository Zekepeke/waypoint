/**
 * A trip opened by someone who isn't on it comes without its dates (backend/app/services/shared_view.py): every date
 * is moved so the trip starts on HIDDEN_TRIP_START, a day no real trip can be planned for. Date labels go through
 * hiddenDayLabel first, so those days show as "Day 1", "Day 2"... and never as the stand-in date.
 */
export const HIDDEN_TRIP_START = "2000-01-03"; // shared_view.ANCHOR

const DAY_MS = 86_400_000;
const START_MS = Date.UTC(2000, 0, 3);
/** Any date before this is a stand-in: a hidden trip runs at most a year. */
const END_MS = Date.UTC(2001, 0, 3);

function utcDay(iso: string): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso.trim());
  if (!match) return null;
  const ms = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return Number.isNaN(ms) ? null : ms;
}

/** Whether a date (YYYY-MM-DD, or a timestamp starting with one) is a hidden trip's stand-in. */
export function isHiddenDate(iso?: string | null): boolean {
  if (!iso) return false;
  const ms = utcDay(iso);
  return ms !== null && ms >= START_MS && ms < END_MS;
}

/** "Day 3" for a hidden trip's stand-in date, else null (show the date as usual). */
export function hiddenDayLabel(iso?: string | null): string | null {
  if (!iso || !isHiddenDate(iso)) return null;
  const ms = utcDay(iso) as number;
  return `Day ${Math.round((ms - START_MS) / DAY_MS) + 1}`;
}

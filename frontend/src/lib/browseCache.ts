/**
 * Browse Trips' first pages (each tab's, and the collections' rows), kept in memory for this tab, so the page shows at
 * once when it's come back to (e.g. Back from a trip) and a tab whose trips were loaded ahead switches without a wait.
 *
 * Shown from here, a list is asked for again unless it's a few seconds old (just loaded ahead, or a moment ago): the
 * page then has what it always had, only sooner. Anything that changes what Browse lists (a rating, a trip listed or
 * unlisted, a copy) drops every entry. No imports, so `@/lib/api` can drop them without a cycle.
 */

/** A list this new is used as is, not asked for again. */
const FRESH_MS = 30_000;
/** A list older than this isn't shown at all: the page waits for the new one, as it always did. */
const KEEP_MS = 10 * 60_000;

type Entry = { at: number; value?: unknown; pending?: Promise<unknown> };

const entries = new Map<string, Entry>();

/** What's kept for `key`, to draw on the first paint (it's refreshed after), or undefined. */
export function peekBrowse<T>(key: string): T | undefined {
  const entry = entries.get(key);
  if (!entry || entry.value === undefined || Date.now() - entry.at > KEEP_MS) return undefined;
  return entry.value as T;
}

/** The list for `key`: the one asked for already, one just loaded, or asked for now (and kept). */
export function loadBrowse<T>(key: string, load: () => Promise<T>): Promise<T> {
  const entry = entries.get(key);
  if (entry?.pending) return entry.pending as Promise<T>;
  if (entry && entry.value !== undefined && Date.now() - entry.at < FRESH_MS) return Promise.resolve(entry.value as T);
  const pending = load();
  const kept: Entry = { at: entry?.at ?? 0, value: entry?.value, pending };
  entries.set(key, kept);
  pending.then(
    (value) => {
      if (entries.get(key) === kept) entries.set(key, { at: Date.now(), value });
    },
    () => {
      if (entries.get(key) === kept) entries.set(key, { at: kept.at, value: kept.value });
    },
  );
  return pending;
}

/** Load `key` ahead of it being shown; never throws. */
export function warmBrowse<T>(key: string, load: () => Promise<T>): void {
  try {
    loadBrowse(key, load).catch(() => {});
  } catch {
    // The page loads it itself
  }
}

/** Something Browse lists changed: every list is asked for again when next shown. */
export function forgetBrowse(): void {
  entries.clear();
}

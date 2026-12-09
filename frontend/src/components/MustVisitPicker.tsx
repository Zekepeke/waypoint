"use client";

import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import {
  ApiError,
  MAX_MUST_VISIT,
  searchMustVisitPlaces,
  type MustVisitOption,
  type MustVisitPlace,
  type MustVisitSearchResult,
  type MustVisitTripContext,
} from "@/lib/api";

export interface MustVisitPickerProps {
  /** The trip the places must be on. Null until the destination / route is picked. */
  context: MustVisitTripContext | null;
  value: MustVisitPlace[];
  onChange: (places: MustVisitPlace[]) => void;
  disabled?: boolean;
  /** Shown instead of the search box while `context` is null. */
  missingContextText?: string;
  id?: string;
  /** Search for this as soon as the picker opens (e.g. a place the suggestions didn't have). */
  initialQuery?: string;
  /** Show the list but no search box and no Remove buttons (a read-only view of the trip). */
  readOnly?: boolean;
  /** Whether the user may remove this row. Rows they can't remove show no button. Default: all of them. */
  canRemove?: (place: MustVisitPlace) => boolean;
  /** One place at a time instead of the whole list: when given, picking a place calls this and `onChange` is not used. */
  onAdd?: (place: MustVisitPlace) => void;
  /** Likewise for Remove. */
  onRemove?: (place: MustVisitPlace) => void;
  /** Shown under the search box while the list is empty. */
  emptyText?: string;
}

function toMustVisit(option: MustVisitOption): MustVisitPlace {
  return {
    placeId: option.placeId,
    name: option.name,
    address: option.address ?? null,
    location: option.location,
    types: option.types,
    primaryType: option.primaryType ?? null,
    hint: option.hint,
  };
}

/** OSM's tag value as a label ("tapas_restaurant" -> "Tapas restaurant"); bare "yes" says nothing. */
function formatType(type?: string | null): string | null {
  if (!type || type === "yes") return null;
  const words = type.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Wait after the last keystroke before searching (each search looks the name up twice: on the trip and anywhere). */
const SEARCH_DELAY_MS = 300;
/** Searching starts by itself from this many characters (Enter searches from 2). */
const AUTO_SEARCH_MIN = 3;

// Searches made this session, by trip and normalized query: going back to a query shows its results at once.
const searchedMustVisits = new Map<string, MustVisitSearchResult>();

function normalizeQuery(text: string): string {
  return text.trim().toLowerCase().replace(/\s+/g, " ");
}

function cacheKey(context: MustVisitTripContext, key: string): string {
  return `${JSON.stringify(context)}|${key}`;
}

/** Whether every word typed starts a word of the option's name ("reunion t" -> Reunion Tower). */
function stillMatches(option: MustVisitOption, key: string): boolean {
  const words = option.name.toLowerCase().split(/[\s,'-]+/);
  return key.split(" ").every((typed) => words.some((word) => word.startsWith(typed)));
}

/** While a search runs: the last search for the start of the text, narrowed to what still matches. */
function earlierResult(context: MustVisitTripContext, key: string): MustVisitSearchResult | null {
  for (let length = key.length - 1; length >= 2; length--) {
    const earlier = searchedMustVisits.get(cacheKey(context, key.slice(0, length)));
    if (earlier) {
      const items = earlier.items.filter((option) => stillMatches(option, key));
      return items.length > 0 ? { ...earlier, items, outside: [] } : null;
    }
  }
  return null;
}

/**
 * A search's answer, keeping the places found a moment ago for the start of the text that still match all of it:
 * places services answer a half-typed word unevenly ("sydney opera" finds Sydney Opera House, "sydney opera h" may
 * not), and a place shouldn't vanish from the list as the traveler types more of its name. What matches everything
 * typed comes first, then the rest of the answer.
 */
function withEarlierMatches(context: MustVisitTripContext, key: string, found: MustVisitSearchResult): MustVisitSearchResult {
  const earlier = earlierResult(context, key);
  const known = new Set(found.items.map((option) => option.placeId));
  const kept = (earlier?.items ?? []).filter((option) => !known.has(option.placeId));
  const matching = found.items.filter((option) => stillMatches(option, key));
  if (kept.length === 0 && matching.length === found.items.length) return found;
  const rest = found.items.filter((option) => !stillMatches(option, key));
  return { ...found, items: [...matching, ...kept, ...rest] };
}

/**
 * Search for specific places (sights, restaurants, parks...) the trip must include. Only places on the
 * trip can be picked; matches elsewhere are listed with the reason they don't fit. Searches as the traveler
 * types (shortly after they pause); Enter picks the top match for exactly what was typed.
 */
export function MustVisitPicker({
  context,
  value,
  onChange,
  disabled = false,
  missingContextText = "Pick your destination or route first, then add the places you already know you want to visit.",
  id,
  initialQuery,
  readOnly = false,
  canRemove,
  onAdd,
  onRemove,
  emptyText = "These are always kept in your itinerary, and we plan the rest of each day around them.",
}: MustVisitPickerProps) {
  const [query, setQuery] = useState<string>(initialQuery ?? "");
  const [result, setResult] = useState<MustVisitSearchResult | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isOpen, setIsOpen] = useState<boolean>(false);
  const [activeIndex, setActiveIndex] = useState<number>(-1);
  const [error, setError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const requestRef = useRef<AbortController | null>(null);
  const currentKeyRef = useRef<string>("");
  // Enter was pressed while the search for the current text was still running: pick its top match.
  const pickWhenReadyRef = useRef<boolean>(false);

  const isFull = value.length >= MAX_MUST_VISIT;
  const items = result?.items ?? [];
  const outside = result?.outside ?? [];

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  // Run the handed-over search once, on open. Remount the picker (a new `key`) to search for something else.
  const searchedInitial = useRef(false);
  useEffect(() => {
    if (searchedInitial.current || !initialQuery?.trim()) return;
    searchedInitial.current = true;
    handleSearch();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, for the query it was opened with
  }, []);

  // Drop a pending search when the picker goes away.
  useEffect(
    () => () => {
      if (timerRef.current) clearTimeout(timerRef.current);
      requestRef.current?.abort();
    },
    []
  );

  function cancelSearch() {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = null;
    requestRef.current?.abort();
    requestRef.current = null;
  }

  function closeResults() {
    cancelSearch();
    currentKeyRef.current = "";
    pickWhenReadyRef.current = false;
    setIsLoading(false);
    setIsOpen(false);
    setResult(null);
    setActiveIndex(-1);
  }

  async function runSearch(key: string) {
    if (!context) return;
    timerRef.current = null;
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    try {
      const found = withEarlierMatches(context, key, await searchMustVisitPlaces(context, key, undefined, controller.signal));
      searchedMustVisits.set(cacheKey(context, key), found);
      if (controller.signal.aborted || currentKeyRef.current !== key) return;
      requestRef.current = null;
      if (pickWhenReadyRef.current && found.items.length > 0) {
        pickWhenReadyRef.current = false;
        handleSelect(found.items[0]);
        return;
      }
      pickWhenReadyRef.current = false;
      setResult(found);
      setError(null);
      setIsOpen(true);
      setActiveIndex(found.items.length > 0 ? 0 : -1);
      setIsLoading(false);
    } catch (err) {
      if (controller.signal.aborted || currentKeyRef.current !== key) return;
      requestRef.current = null;
      pickWhenReadyRef.current = false;
      setError(err instanceof ApiError ? err.message : "Search failed. Please try again.");
      setIsLoading(false);
    }
  }

  /** React to the text changing: show what's already known for it at once, and search shortly after. */
  function searchFor(text: string, delayMs: number, minLength = AUTO_SEARCH_MIN) {
    cancelSearch();
    const key = normalizeQuery(text);
    currentKeyRef.current = key;
    pickWhenReadyRef.current = false;
    if (!context || key.length < minLength) {
      setIsLoading(false);
      setIsOpen(false);
      setResult(null);
      setActiveIndex(-1);
      return;
    }
    setError(null);
    const known = searchedMustVisits.get(cacheKey(context, key));
    if (known) {
      setResult(known);
      setIsOpen(true);
      setActiveIndex(known.items.length > 0 ? 0 : -1);
      setIsLoading(false);
      return;
    }
    const earlier = earlierResult(context, key);
    setResult(earlier);
    setIsOpen(true);
    setActiveIndex(earlier ? 0 : -1);
    setIsLoading(true);
    if (delayMs > 0) {
      timerRef.current = setTimeout(() => void runSearch(key), delayMs);
    } else {
      void runSearch(key);
    }
  }

  /** Search now (Enter or the Search button); with `pickTop`, pick the top match as soon as it's in. */
  function handleSearch(pickTop = false) {
    const key = normalizeQuery(query);
    if (!context || key.length < 2) return;
    if (!(requestRef.current && currentKeyRef.current === key)) {
      searchFor(query, 0, 2); // unless it's already on its way
    }
    pickWhenReadyRef.current = pickTop;
    setIsOpen(true);
  }

  function handleSelect(option: MustVisitOption) {
    if (!value.some((p) => p.placeId === option.placeId) && !isFull) {
      if (onAdd) onAdd(toMustVisit(option));
      else onChange([...value, toMustVisit(option)]);
    }
    setQuery("");
    closeResults();
  }

  function handleRemove(place: MustVisitPlace) {
    if (onRemove) onRemove(place);
    else onChange(value.filter((p) => p.placeId !== place.placeId));
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      const stillSearching = isLoading || timerRef.current != null;
      // Arrowed to a match: that one, even while the search for the full text is still coming in.
      if (isOpen && items.length > 0 && (!stillSearching || activeIndex > 0)) {
        handleSelect(items[activeIndex >= 0 && activeIndex < items.length ? activeIndex : 0]);
      } else {
        handleSearch(true);
      }
    } else if (e.key === "ArrowDown" && isOpen && items.length > 0) {
      e.preventDefault();
      setActiveIndex((prev) => (prev < items.length - 1 ? prev + 1 : 0));
    } else if (e.key === "ArrowUp" && isOpen && items.length > 0) {
      e.preventDefault();
      setActiveIndex((prev) => (prev > 0 ? prev - 1 : items.length - 1));
    } else if (e.key === "Escape") {
      setIsOpen(false);
    }
  }

  const inputDisabled = disabled || !context || isFull;

  return (
    <div ref={containerRef} className="relative w-full">
      <div className="flex items-center justify-between mb-2">
        <label
          htmlFor={id}
          className="block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider"
        >
          Must-Visit Places
        </label>
        <span className="text-[11px] font-medium text-(color:--color-text-secondary)">
          {value.length} / {MAX_MUST_VISIT}
        </span>
      </div>

      {readOnly ? null : !context ? (
        <p className="text-xs text-(color:--color-text-secondary) bg-(color:--color-background) border border-dashed border-(color:--color-border) rounded-lg px-3.5 py-3">
          {missingContextText}
        </p>
      ) : (
        <div className="relative">
          <div className="relative flex items-center">
            <span className="absolute left-3.5 text-(color:--color-text-secondary) pointer-events-none">
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
              </svg>
            </span>
            <input
              id={id}
              type="text"
              disabled={inputDisabled}
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                searchFor(e.target.value, SEARCH_DELAY_MS);
              }}
              onKeyDown={handleKeyDown}
              placeholder={isFull ? "Must-visit list is full" : "Search a sight, restaurant or park..."}
              className="w-full rounded-lg border border-(color:--color-border) bg-(color:--color-surface) pl-10 pr-24 py-2.5 text-sm text-(color:--color-text-primary) placeholder:text-(color:--color-text-secondary) focus:outline-none focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20 transition-all disabled:bg-(color:--color-background)"
              autoComplete="off"
            />
            <div className="absolute right-2 flex items-center gap-1">
              <button
                type="button"
                onClick={() => handleSearch()}
                disabled={query.trim().length < 2 || inputDisabled}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium bg-(color:--color-surface-muted) hover:bg-(color:--color-accent) text-(color:--color-text-primary) hover:text-(color:--color-on-accent) disabled:opacity-40 disabled:pointer-events-none transition-all cursor-pointer shadow-2xs"
                title="Press Enter to search"
              >
                <span>{isLoading ? "Searching…" : "Search"}</span>
                <span className="text-[10px] font-mono opacity-60">↵</span>
              </button>
            </div>
          </div>

          {isOpen && (
            <div className="absolute z-50 left-0 right-0 mt-1.5 bg-(color:--color-surface) border border-(color:--color-border) rounded-xl shadow-xl overflow-hidden max-h-80 overflow-y-auto">
              {isLoading && items.length === 0 ? (
                <div className="p-4 text-center text-xs text-(color:--color-text-secondary)">Searching places on your trip...</div>
              ) : error ? (
                <div className="p-4 text-center text-xs text-(color:--color-error)">{error}</div>
              ) : (
                <>
                  {items.length > 0 ? (
                    <div className="divide-y divide-(color:--color-border)">
                      {items.map((item, index) => {
                        const alreadyBy = value.find((p) => p.placeId === item.placeId);
                        const already = Boolean(alreadyBy);
                        return (
                          <button
                            key={item.placeId}
                            type="button"
                            disabled={already}
                            onClick={() => handleSelect(item)}
                            onMouseEnter={() => setActiveIndex(index)}
                            className={`w-full text-left px-3.5 py-2.5 flex items-start gap-3 transition-colors cursor-pointer disabled:cursor-default disabled:opacity-50 ${
                              index === activeIndex ? "bg-(color:--color-surface)" : "hover:bg-(color:--color-background)"
                            }`}
                          >
                            <span className="w-5 h-5 rounded-full bg-(color:--color-accent)/15 text-(color:--color-accent) flex items-center justify-center shrink-0 mt-0.5 text-[11px]">
                              ★
                            </span>
                            <span className="min-w-0 flex-1">
                              <span className="flex items-center justify-between gap-2">
                                <span className="text-sm font-semibold text-(color:--color-text-primary) truncate">{item.name}</span>
                                {already && (
                                  <span className="text-[10px] text-(color:--color-text-secondary) shrink-0">
                                    {alreadyBy?.addedByUsername ? `Already added by ${alreadyBy.addedByUsername}` : "Added"}
                                  </span>
                                )}
                              </span>
                              <span className="block text-xs text-(color:--color-text-secondary) truncate mt-0.5">
                                {[formatType(item.primaryType), item.address].filter(Boolean).join(" · ")}
                              </span>
                              <span className="block text-[11px] text-(color:--color-success) mt-0.5">{item.hint}</span>
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="p-4 text-center text-xs text-(color:--color-text-secondary)">
                      No places matching &ldquo;{query}&rdquo; on this trip.
                    </div>
                  )}

                  {outside.length > 0 && (
                    <div className="border-t border-(color:--color-border) bg-(color:--color-background)/80">
                      <p className="px-3.5 pt-2.5 pb-1 text-[10px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider">
                        Outside your trip
                      </p>
                      {outside.map((item) => (
                        <div key={item.placeId} className="px-3.5 py-2 flex items-start gap-3 opacity-70" aria-disabled="true">
                          <span className="w-5 h-5 rounded-full bg-(color:--color-surface-muted) text-(color:--color-text-secondary) flex items-center justify-center shrink-0 mt-0.5 text-[11px]">
                            ×
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="block text-sm text-(color:--color-text-primary) truncate">{item.name}</span>
                            <span className="block text-[11px] text-(color:--color-text-secondary)">{item.reason}</span>
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      )}

      {value.length > 0 ? (
        <ul className="mt-3 space-y-2">
          {value.map((place) => (
            <li
              key={place.placeId}
              className="flex items-center justify-between gap-3 px-3 py-2 rounded-lg border border-(color:--color-accent)/30 bg-(color:--color-surface)"
            >
              <span className="min-w-0">
                <span className="block text-sm font-semibold text-(color:--color-text-primary) truncate">
                  <span className="text-(color:--color-accent) mr-1.5">★</span>
                  {place.name}
                </span>
                {(place.hint || place.address) && (
                  <span className="block text-xs text-(color:--color-text-secondary) truncate mt-0.5">{place.hint || place.address}</span>
                )}
                {place.addedByVote ? (
                  <span className="block text-xs text-(color:--color-text-secondary) truncate mt-0.5">
                    Picked by group vote{place.addedByUsername ? ` (deciding vote: ${place.addedByUsername})` : ""}
                  </span>
                ) : (
                  place.addedByUsername && (
                    <span className="block text-xs text-(color:--color-text-secondary) truncate mt-0.5">
                      Added by {place.addedByUsername}
                    </span>
                  )
                )}
              </span>
              {!disabled && !readOnly && (canRemove?.(place) ?? true) && (
                <button
                  type="button"
                  onClick={() => handleRemove(place)}
                  className="text-xs font-medium text-(color:--color-text-secondary) hover:text-(color:--color-error) bg-(color:--color-surface) hover:bg-(color:--color-error-subtle) border border-(color:--color-border) px-2 py-1 rounded-md transition-colors shrink-0 cursor-pointer"
                  aria-label={`Remove ${place.name}`}
                >
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : context || readOnly ? (
        <p className="text-[11px] text-(color:--color-text-secondary) mt-1.5">{emptyText}</p>
      ) : null}
    </div>
  );
}

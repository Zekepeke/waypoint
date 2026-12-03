"use client";

import Icon from "@/components/Icon";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import {
  fetchLocationAutocomplete,
  isInstantSuggestion,
  resolveLocation,
  type LocationOptionItem,
} from "@/lib/api";

export interface VerifiedPlace {
  name: string;
  placeId: string;
  description: string;
  types?: string[];
}

/** Wait after the last keystroke before searching: long enough to skip the letters of a word typed quickly. */
const SEARCH_DELAY_MS = 200;

// What each search found this session, by normalized query (shared by every picker on the page): retyping or
// backspacing to a query searched before shows its results at once, with no request.
const searchedPlaces = new Map<string, LocationOptionItem[]>();

function normalizeQuery(text: string): string {
  return text.trim().toLowerCase().replace(/\s+/g, " ");
}

/** Whether every word typed starts a word of the place's name or description ("barce" -> Barcelona, Spain). */
function stillMatches(item: LocationOptionItem, key: string): boolean {
  const words = `${item.name} ${item.description}`.toLowerCase().split(/[\s,]+/);
  return key.split(" ").every((typed) => words.some((word) => word.startsWith(typed)));
}

function plain(text: string): string {
  return text.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").trim().toLowerCase();
}

/** The verified place a full search already offered for an instant suggestion (same name, same country), so
 * picking the suggestion needs no lookup. */
function verifiedTwin(item: LocationOptionItem): LocationOptionItem | null {
  const name = plain(item.name);
  const country = plain(item.description.split(",").pop() ?? "");
  for (const items of searchedPlaces.values()) {
    for (const option of items) {
      if (isInstantSuggestion(option.placeId) || plain(option.name) !== name) continue;
      const theirs = plain(option.description.split(",").pop() ?? "");
      if (theirs.startsWith(country) || country.startsWith(theirs)) return option;
    }
  }
  return null;
}

/** Results to show while the search for `key` runs: the last search of a shorter prefix, narrowed to what still
 * matches ("barc" -> "barce" keeps Barcelona). Null when nothing earlier applies. */
function earlierResults(key: string): LocationOptionItem[] | null {
  for (let length = key.length - 1; length >= 2; length--) {
    const earlier = searchedPlaces.get(key.slice(0, length));
    if (earlier) {
      const narrowed = earlier.filter((item) => stillMatches(item, key));
      return narrowed.length > 0 ? narrowed : null;
    }
  }
  return null;
}

export interface LocationPickerProps {
  label: string;
  /** The label is for screen readers only (a heading over the field already says what it's for). */
  hideLabel?: boolean;
  required?: boolean;
  value: VerifiedPlace | null;
  onChange: (place: VerifiedPlace | null) => void;
  onQueryChange?: (query: string) => void;
  placeholder?: string;
  error?: string;
  disabled?: boolean;
  helperText?: string;
  id?: string;
}

/**
 * Pick a verified city, region or park. Searches as the traveler types (shortly after they pause), showing what
 * an earlier search already found for the start of the word while the new one runs; Enter picks the top result
 * for exactly what was typed (waiting for it if it's still coming).
 */
export function LocationPicker({
  label,
  hideLabel = false,
  required = false,
  value,
  onChange,
  onQueryChange,
  placeholder = "Search for a city or destination...",
  error,
  disabled = false,
  helperText,
  id,
}: LocationPickerProps) {
  const [query, setQuery] = useState<string>("");
  const [suggestions, setSuggestions] = useState<LocationOptionItem[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isOpen, setIsOpen] = useState<boolean>(false);
  // A search for what's typed now has finished (an empty list then means nothing matches).
  const [hasSearched, setHasSearched] = useState<boolean>(false);
  const [searchFailed, setSearchFailed] = useState<boolean>(false);
  const [activeIndex, setActiveIndex] = useState<number>(-1);
  // An instant suggestion picked and being verified (not picked until it is), or why it couldn't be.
  const [resolving, setResolving] = useState<LocationOptionItem | null>(null);
  const [resolveError, setResolveError] = useState<string | null>(null);
  const resolvingRef = useRef<string | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const requestRef = useRef<AbortController | null>(null);
  const currentKeyRef = useRef<string>("");
  // Enter was pressed while the search for the current text was still running: pick its top result.
  const pickWhenReadyRef = useRef<boolean>(false);

  // Click outside to close dropdown
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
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

  function showFinal(items: LocationOptionItem[]) {
    setSuggestions(items);
    setIsLoading(false);
    setHasSearched(true);
    setSearchFailed(false);
    setIsOpen(true);
    setActiveIndex(items.length > 0 ? 0 : -1);
  }

  async function runSearch(key: string) {
    timerRef.current = null;
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    const stale = () => controller.signal.aborted || currentKeyRef.current !== key;
    try {
      // Instant suggestions first (~0.2 s), then, if they weren't the full search's, the full list.
      const quick = await fetchLocationAutocomplete(key, undefined, controller.signal, { fast: true });
      if (quick.complete) searchedPlaces.set(key, quick.items);
      if (stale()) return;
      if (pickWhenReadyRef.current && quick.items.length > 0) {
        pickWhenReadyRef.current = false;
        requestRef.current = null;
        handleSelect(quick.items[0]);
        return;
      }
      if (quick.complete || quick.items.length === 0) {
        requestRef.current = quick.complete ? null : requestRef.current;
        if (quick.complete) {
          pickWhenReadyRef.current = false;
          showFinal(quick.items);
          return;
        }
      } else {
        setSuggestions(quick.items);
        setIsOpen(true);
        setSearchFailed(false);
        setActiveIndex((index) => (index >= 0 && index < quick.items.length ? index : 0));
      }
      const full = await fetchLocationAutocomplete(key, undefined, controller.signal);
      searchedPlaces.set(key, full.items.length > 0 ? full.items : quick.items);
      if (stale()) return;
      requestRef.current = null;
      const items = full.items.length > 0 ? full.items : quick.items;
      if (pickWhenReadyRef.current && items.length > 0) {
        pickWhenReadyRef.current = false;
        handleSelect(items[0]);
        return;
      }
      pickWhenReadyRef.current = false;
      showFinal(items);
    } catch (err) {
      if (stale()) return;
      console.warn("Location search error:", err);
      requestRef.current = null;
      pickWhenReadyRef.current = false;
      // Keep whatever is showing; the traveler can press Enter to try again.
      setIsLoading(false);
      setSearchFailed(true);
    }
  }

  /** React to the text changing: show what's already known for it at once, and search shortly after. */
  function searchFor(text: string, delayMs: number) {
    cancelSearch();
    const key = normalizeQuery(text);
    currentKeyRef.current = key;
    pickWhenReadyRef.current = false;
    if (key.length < 2) {
      setSuggestions([]);
      setIsOpen(false);
      setHasSearched(false);
      setSearchFailed(false);
      setIsLoading(false);
      return;
    }
    const known = searchedPlaces.get(key);
    if (known) {
      showFinal(known);
      return;
    }
    const earlier = earlierResults(key);
    setSuggestions(earlier ?? []);
    setActiveIndex(earlier ? 0 : -1);
    setIsOpen(Boolean(earlier));
    setHasSearched(false);
    setSearchFailed(false);
    setIsLoading(true);
    if (delayMs > 0) {
      timerRef.current = setTimeout(() => void runSearch(key), delayMs);
    } else {
      void runSearch(key);
    }
  }

  /** Search now (Enter or the Search button), without waiting for the typing pause; with `pickTop`, pick the top
   * result as soon as it's in. */
  function handleSearch(pickTop = false) {
    const key = normalizeQuery(query);
    if (key.length < 2) return;
    if (!(requestRef.current && currentKeyRef.current === key)) {
      searchFor(query, 0); // unless it's already on its way
    }
    pickWhenReadyRef.current = pickTop;
    setIsOpen(true);
  }

  function handleSelect(item: LocationOptionItem) {
    cancelSearch();
    currentKeyRef.current = "";
    pickWhenReadyRef.current = false;
    setIsLoading(false);
    setSearchFailed(false);
    setResolveError(null);
    const verified = isInstantSuggestion(item.placeId) ? verifiedTwin(item) : item;
    if (verified) {
      resolvingRef.current = null;
      setResolving(null);
      onChange({
        name: verified.name,
        placeId: verified.placeId,
        description: verified.description,
        types: verified.types,
      });
    } else {
      // Not picked until it's verified: the input keeps its name, with a spinner, until the backend confirms the
      // real place (then it's picked) or can't (then it says so and nothing is picked).
      resolvingRef.current = item.placeId;
      setResolving(item);
      setQuery(item.name);
      onQueryChange?.(item.name);
      resolveLocation(item.placeId)
        .then((place) => {
          if (resolvingRef.current !== item.placeId) return; // changed or cleared meanwhile
          resolvingRef.current = null;
          setResolving(null);
          setQuery("");
          onQueryChange?.("");
          onChange({ name: place.name, placeId: place.placeId, description: place.description, types: place.types });
        })
        .catch(() => {
          if (resolvingRef.current !== item.placeId) return;
          resolvingRef.current = null;
          setResolving(null);
          setResolveError(`Couldn't verify “${item.name}”. Please search for it again.`);
        });
      setSuggestions([]);
      setIsOpen(false);
      setHasSearched(false);
      setActiveIndex(-1);
      return;
    }
    setQuery("");
    onQueryChange?.("");
    setSuggestions([]);
    setIsOpen(false);
    setHasSearched(false);
    setActiveIndex(-1);
  }

  function handleClear() {
    resolvingRef.current = null;
    setResolving(null);
    setResolveError(null);
    cancelSearch();
    currentKeyRef.current = "";
    setIsLoading(false);
    setSearchFailed(false);
    onChange(null);
    setQuery("");
    onQueryChange?.("");
    setSuggestions([]);
    setIsOpen(false);
    setHasSearched(false);
    setActiveIndex(-1);
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      const stillSearching = isLoading || timerRef.current != null;
      // Arrowed to a result: that one, even while the search for the full text is still coming in.
      if (isOpen && suggestions.length > 0 && (!stillSearching || activeIndex > 0)) {
        const targetIndex = activeIndex >= 0 && activeIndex < suggestions.length ? activeIndex : 0;
        handleSelect(suggestions[targetIndex]);
      } else if (normalizeQuery(query).length >= 2) {
        // The top result for exactly what was typed, as soon as it's in.
        handleSearch(true);
      }
      return;
    }

    if (e.key === "ArrowDown") {
      if (isOpen && suggestions.length > 0) {
        e.preventDefault();
        setActiveIndex((prev) => (prev < suggestions.length - 1 ? prev + 1 : 0));
      }
      return;
    }

    if (e.key === "ArrowUp") {
      if (isOpen && suggestions.length > 0) {
        e.preventDefault();
        setActiveIndex((prev) => (prev > 0 ? prev - 1 : suggestions.length - 1));
      }
      return;
    }

    if (e.key === "Escape") {
      setIsOpen(false);
      return;
    }
  }


  return (
    <div ref={containerRef} className="relative w-full">
      <div className={`flex items-center justify-between ${hideLabel && !value ? "" : "mb-2"}`}>
        <label
          htmlFor={id}
          className={hideLabel ? "sr-only" : "block text-[11px] font-semibold text-(color:--color-text-secondary) uppercase tracking-wider"}
        >
          {label} {required && <span className="text-(color:--color-error)">*</span>}
        </label>
        {value && (
          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-(color:--color-success) bg-(color:--color-success-subtle) px-2 py-0.5 rounded-md border border-(color:--color-success)/60">
            <svg className="w-3 h-3 text-(color:--color-success)" fill="currentColor" viewBox="0 0 20 20">
              <path
                fillRule="evenodd"
                d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z"
                clipRule="evenodd"
              />
            </svg>
          </span>
        )}
      </div>

      {value ? (
        // Selected Verified Location Card
        <div className="flex items-center justify-between gap-3 p-3 rounded-lg border border-(color:--color-accent)/60 bg-(color:--color-surface) shadow-xs">
          <div className="flex items-start gap-2.5 min-w-0">
            <div className="w-7 h-7 rounded-md bg-(color:--color-accent)/15 text-(color:--color-accent) flex items-center justify-center shrink-0 mt-0.5">
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z"
                />
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 11a3 3 0 11-6 0 3 3 0 016 0z" />
              </svg>
            </div>
            <div className="min-w-0">
              <p className="text-sm font-semibold text-(color:--color-text-primary) leading-snug truncate">
                {value.name}
              </p>
              <p className="text-xs text-(color:--color-text-secondary) truncate mt-0.5">
                {value.description}
              </p>
            </div>
          </div>

          {!disabled && (
            <button
              type="button"
              onClick={handleClear}
              className="text-xs font-medium text-(color:--color-text-secondary) hover:text-(color:--color-error) bg-(color:--color-surface) hover:bg-(color:--color-error-subtle) border border-(color:--color-border) px-2.5 py-1.5 rounded-md transition-colors shrink-0 shadow-xs flex items-center gap-1 cursor-pointer"
              aria-label={`Change ${label}`}
            >
              <span>Change</span>
              <span className="text-(color:--color-text-secondary)">×</span>
            </button>
          )}
        </div>
      ) : (
        // Search Input with Autocomplete
        <div className="relative">
          <div className="relative flex items-center">
            <span className="absolute left-3.5 text-(color:--color-text-secondary) pointer-events-none">
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"
                />
              </svg>
            </span>
            <input
              id={id}
              type="text"
              disabled={disabled || resolving != null}
              value={query}
              onChange={(e) => {
                const val = e.target.value;
                setQuery(val);
                onQueryChange?.(val);
                setResolveError(null);
                searchFor(val, SEARCH_DELAY_MS);
              }}
              onFocus={() => {
                if (suggestions.length > 0 || hasSearched) setIsOpen(true);
              }}
              onKeyDown={handleKeyDown}
              placeholder={placeholder}
              className={`w-full rounded-lg border bg-(color:--color-surface) pl-10 pr-24 py-2.5 text-sm text-(color:--color-text-primary) placeholder:text-(color:--color-text-secondary) focus:outline-none transition-all ${
                error || (!value && hasSearched && !isLoading && !searchFailed && suggestions.length === 0 && query.trim().length >= 2)
                  ? "border-(color:--color-error) ring-2 ring-(color:--color-error)/20"
                  : "border-(color:--color-border) focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20"
              }`}
              autoComplete="off"
            />

            <div className="absolute right-2 flex items-center gap-1">
              {isLoading || resolving ? (
                <span className="p-1 text-(color:--color-text-secondary) flex items-center justify-center">
                  <svg className="animate-spin h-4 w-4 text-(color:--color-accent)" viewBox="0 0 24 24" fill="none">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                    <path
                      className="opacity-75"
                      fill="currentColor"
                      d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                    />
                  </svg>
                </span>
              ) : query ? (
                <button
                  type="button"
                  onClick={() => {
                    setQuery("");
                    onQueryChange?.("");
                    searchFor("", 0);
                  }}
                  className="text-(color:--color-text-secondary) hover:text-(color:--color-text-secondary) p-1 text-xs cursor-pointer rounded hover:bg-(color:--color-surface-muted)"
                  aria-label="Clear input"
                >
                  ✕
                </button>
              ) : null}

              <button
                type="button"
                onClick={() => handleSearch()}
                disabled={query.trim().length < 2 || disabled || resolving != null}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium bg-(color:--color-surface-muted) hover:bg-(color:--color-accent) text-(color:--color-text-primary) hover:text-(color:--color-on-accent) disabled:opacity-40 disabled:pointer-events-none transition-all cursor-pointer shadow-2xs"
                title="Press Enter to search"
              >
                <span>Search</span>
                <span className="text-[10px] font-mono opacity-60">↵</span>
              </button>
            </div>
          </div>

          {/* Autocomplete Dropdown List */}
          {isOpen && (hasSearched || suggestions.length > 0 || isLoading) && (
            <div className="absolute z-50 left-0 right-0 mt-1.5 bg-(color:--color-surface) border border-(color:--color-border) rounded-xl shadow-xl overflow-hidden divide-y divide-(color:--color-border) max-h-64 overflow-y-auto animate-in fade-in slide-in-from-top-1 duration-150">
              {isLoading && suggestions.length === 0 ? (
                <div className="p-4 text-center text-xs text-(color:--color-text-secondary) flex items-center justify-center gap-2">
                  <svg className="animate-spin h-4 w-4 text-(color:--color-accent)" viewBox="0 0 24 24" fill="none">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                    <path
                      className="opacity-75"
                      fill="currentColor"
                      d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                    />
                  </svg>
                  <span>Searching...</span>
                </div>
              ) : suggestions.length > 0 ? (
                suggestions.map((item, index) => {
                  const isHighlighted = index === activeIndex;
                  return (
                    <button
                      key={item.placeId}
                      type="button"
                      onClick={() => handleSelect(item)}
                      onMouseEnter={() => setActiveIndex(index)}
                      className={`w-full text-left px-3.5 py-2.5 flex items-start gap-3 transition-colors cursor-pointer ${
                        isHighlighted ? "bg-(color:--color-surface) text-(color:--color-text-primary)" : "hover:bg-(color:--color-background) text-(color:--color-text-primary)"
                      }`}
                    >
                      <div className="w-5 h-5 rounded-full bg-(color:--color-surface-muted) flex items-center justify-center shrink-0 mt-0.5 text-(color:--color-text-secondary)">
                        <svg className="w-3 h-3 text-(color:--color-accent)" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            strokeWidth={2}
                            d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z"
                          />
                        </svg>
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="text-sm font-semibold text-(color:--color-text-primary) truncate">
                          {item.name}
                        </p>
                        <p className="text-xs text-(color:--color-text-secondary) truncate mt-0.5">
                          {item.description}
                        </p>
                      </div>
                    </button>
                  );
                })
              ) : searchFailed ? (
                <div className="p-4 text-center text-xs text-(color:--color-text-secondary)">
                  <p>Couldn&rsquo;t search right now. Press Enter to try again.</p>
                </div>
              ) : (
                <div className="p-4 text-center text-xs text-(color:--color-text-secondary)">
                  <p>No verified locations found matching &ldquo;{query}&rdquo;.</p>
                  <p className="text-[11px] text-(color:--color-text-secondary) mt-1">
                    Try searching for a city, region, or park name.
                  </p>
                </div>
              )}

              <div className="px-3 py-1.5 bg-(color:--color-background)/80 text-[10px] text-(color:--color-text-secondary) flex items-center justify-between">
                <span>{isLoading ? "Updating results…" : "Press Enter or click to select"}</span>
              </div>
            </div>
          )}
        </div>
      )}

      {error || resolveError ? (
        <p className="text-xs text-(color:--color-error) mt-1.5 flex items-center gap-1 font-medium">
          <Icon name="triangle-alert" size={14} />
          <span>{error || resolveError}</span>
        </p>
      ) : !value && hasSearched && !isLoading && !searchFailed && suggestions.length === 0 && query.trim().length >= 2 ? (
        <p className="text-xs text-(color:--color-error) mt-1.5 flex items-center gap-1 font-medium">
          <Icon name="triangle-alert" size={14} />
          <span>
            Invalid location &ldquo;{query.trim()}&rdquo;. Please enter a valid city or destination and select from the search results.
          </span>
        </p>
      ) : helperText && !value ? (
        <p className="text-xs text-(color:--color-text-secondary) mt-1">{helperText}</p>
      ) : null}
    </div>
  );
}

export interface LocationMultiPickerProps {
  label: string;
  /** The label is for screen readers only (a heading over the field already says what it's for). */
  hideLabel?: boolean;
  placeholder?: string;
  places: VerifiedPlace[];
  onAddPlace: (place: VerifiedPlace) => void | Promise<void>;
  onRemovePlace: (placeId: string) => void | Promise<void>;
  disabled?: boolean;
  error?: string;
  isLoading?: boolean;
  onCandidateChange?: (place: VerifiedPlace | null) => void;
  candidateError?: string | null;
  hideAddButton?: boolean;
}

export function LocationMultiPicker({
  label,
  hideLabel = false,
  placeholder = "Add a stop...",
  places,
  onAddPlace,
  onRemovePlace,
  disabled = false,
  error,
  isLoading = false,
  onCandidateChange,
  candidateError,
  hideAddButton = false,
}: LocationMultiPickerProps) {
  const [selectedCandidate, setSelectedCandidate] = useState<VerifiedPlace | null>(null);
  const [isAdding, setIsAdding] = useState(false);

  async function handleAdd(candidate?: VerifiedPlace | null) {
    const target = candidate ?? selectedCandidate;
    if (!target || candidateError || isAdding) return;
    if (!places.some((p) => p.placeId === target.placeId)) {
      setIsAdding(true);
      try {
        await onAddPlace(target);
      } finally {
        setIsAdding(false);
      }
    }
    setSelectedCandidate(null);
    onCandidateChange?.(null);
  }

  return (
    <div className="space-y-2">
      <div className="flex gap-2 items-start">
        <div className="flex-1">
          <LocationPicker
            label={label}
            hideLabel={hideLabel}
            placeholder={placeholder}
            value={selectedCandidate}
            onChange={(place) => {
              if (hideAddButton && place) {
                void handleAdd(place);
              } else {
                setSelectedCandidate(place);
                onCandidateChange?.(place);
              }
            }}
            disabled={disabled || isLoading || isAdding}
            error={candidateError ?? undefined}
          />
        </div>
        {!hideAddButton && (
          <div className="pt-7">
            <button
              type="button"
              disabled={!selectedCandidate || !!candidateError || disabled || isLoading || isAdding}
              onClick={() => handleAdd()}
              aria-label="Add stop"
              className="w-10 h-10 rounded-lg bg-(color:--color-accent) hover:bg-(color:--color-accent-hover) disabled:opacity-40 disabled:pointer-events-none text-(color:--color-on-accent) flex items-center justify-center font-bold text-lg transition-colors shrink-0 shadow-xs cursor-pointer"
            >
              {isLoading || isAdding ? (
                <span className="w-4 h-4 border-2 border-(color:--color-surface) border-t-transparent rounded-full animate-spin" />
              ) : (
                "+"
              )}
            </button>
          </div>
        )}
      </div>

      {error && (
        <p className="text-xs text-(color:--color-error) flex items-center gap-1 mt-1">
          <svg width="12" height="12" viewBox="0 0 16 16" fill="currentColor">
            <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm0 10.5a.75.75 0 1 1 0-1.5.75.75 0 0 1 0 1.5zM8.75 4.5v4a.75.75 0 0 1-1.5 0v-4a.75.75 0 0 1 1.5 0z" />
          </svg>
          {error}
        </p>
      )}

      {places.length > 0 && (
        <div className="flex flex-wrap gap-2 pt-1">
          {places.map((place) => (
            <span
              key={place.placeId}
              className="inline-flex items-center gap-2 pl-3 pr-2 py-1 rounded-full text-xs font-medium bg-(color:--color-surface) text-(color:--color-accent) border border-(color:--color-accent)/30 shadow-2xs"
            >
              <span className="truncate max-w-[200px]" title={place.description}>
                <Icon name="map-pin" size={13} className="mr-1" />{place.name}
              </span>
              <button
                type="button"
                onClick={() => onRemovePlace(place.placeId)}
                className="hover:text-(color:--color-text-primary) text-(color:--color-accent)/60 hover:bg-(color:--color-accent)/10 rounded-full w-4 h-4 flex items-center justify-center ml-0.5 cursor-pointer"
                aria-label={`Remove ${place.name}`}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

"use client";

import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { fetchLocationAutocomplete, type LocationOptionItem } from "@/lib/api";
import { auth } from "@/lib/firebase";

export interface VerifiedPlace {
  name: string;
  placeId: string;
  description: string;
  types?: string[];
}

export interface LocationPickerProps {
  label: string;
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

export function LocationPicker({
  label,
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
  const [hasSearched, setHasSearched] = useState<boolean>(false);
  const [activeIndex, setActiveIndex] = useState<number>(-1);
  const containerRef = useRef<HTMLDivElement | null>(null);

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

  async function handleSearch() {
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setSuggestions([]);
      setIsOpen(false);
      setHasSearched(false);
      return;
    }

    setIsLoading(true);
    setIsOpen(true);
    setHasSearched(true);
    setActiveIndex(0);

    let token: string | undefined = undefined;
    try {
      if (auth.currentUser) {
        token = await auth.currentUser.getIdToken();
      }
    } catch {
      // Continue as guest
    }

    try {
      const results = await fetchLocationAutocomplete(trimmed, token);
      setSuggestions(results);
    } catch (err) {
      console.warn("Location search error:", err);
      setSuggestions([]);
    } finally {
      setIsLoading(false);
    }
  }

  function handleSelect(item: LocationOptionItem) {
    onChange({
      name: item.name,
      placeId: item.placeId,
      description: item.description,
      types: item.types,
    });
    setQuery("");
    onQueryChange?.("");
    setSuggestions([]);
    setIsOpen(false);
    setHasSearched(false);
    setActiveIndex(-1);
  }

  function handleClear() {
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
      // If dropdown is open and results exist, select highlighted item or top result
      if (isOpen && suggestions.length > 0) {
        const targetIndex = activeIndex >= 0 && activeIndex < suggestions.length ? activeIndex : 0;
        handleSelect(suggestions[targetIndex]);
      } else {
        // Query the API when user finishes typing and presses Enter
        handleSearch();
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
      <div className="flex items-center justify-between mb-2">
        <label
          htmlFor={id}
          className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider"
        >
          {label} {required && <span className="text-red-500">*</span>}
        </label>
        {value && (
          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-md border border-emerald-200/60">
            <svg className="w-3 h-3 text-emerald-600" fill="currentColor" viewBox="0 0 20 20">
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
        <div className="flex items-center justify-between gap-3 p-3 rounded-lg border border-[#C6923B]/60 bg-[#FDF9F2] shadow-xs">
          <div className="flex items-start gap-2.5 min-w-0">
            <div className="w-7 h-7 rounded-md bg-[#C6923B]/15 text-[#A27228] flex items-center justify-center shrink-0 mt-0.5">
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
              <p className="text-sm font-semibold text-stone-900 leading-snug truncate">
                {value.name}
              </p>
              <p className="text-xs text-stone-600 truncate mt-0.5">
                {value.description}
              </p>
            </div>
          </div>

          {!disabled && (
            <button
              type="button"
              onClick={handleClear}
              className="text-xs font-medium text-stone-500 hover:text-red-600 bg-white hover:bg-red-50 border border-stone-200 px-2.5 py-1.5 rounded-md transition-colors shrink-0 shadow-xs flex items-center gap-1 cursor-pointer"
              aria-label={`Change ${label}`}
            >
              <span>Change</span>
              <span className="text-stone-400">×</span>
            </button>
          )}
        </div>
      ) : (
        // Search Input with Autocomplete
        <div className="relative">
          <div className="relative flex items-center">
            <span className="absolute left-3.5 text-stone-400 pointer-events-none">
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
              disabled={disabled}
              value={query}
              onChange={(e) => {
                const val = e.target.value;
                setQuery(val);
                onQueryChange?.(val);
                // User is actively editing text; close old results until they press Enter
                if (isOpen || hasSearched) {
                  setIsOpen(false);
                  setSuggestions([]);
                  setHasSearched(false);
                }
              }}
              onKeyDown={handleKeyDown}
              placeholder={placeholder}
              className={`w-full rounded-lg border bg-white pl-10 pr-24 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none transition-all ${
                error || (!value && hasSearched && !isLoading && suggestions.length === 0 && query.trim().length >= 2)
                  ? "border-red-500 ring-2 ring-red-500/20"
                  : "border-stone-300 focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20"
              }`}
              autoComplete="off"
            />

            <div className="absolute right-2 flex items-center gap-1">
              {isLoading ? (
                <span className="p-1 text-stone-400 flex items-center justify-center">
                  <svg className="animate-spin h-4 w-4 text-[#C6923B]" viewBox="0 0 24 24" fill="none">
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
                    setIsOpen(false);
                    setSuggestions([]);
                    setHasSearched(false);
                  }}
                  className="text-stone-400 hover:text-stone-600 p-1 text-xs cursor-pointer rounded hover:bg-stone-100"
                  aria-label="Clear input"
                >
                  ✕
                </button>
              ) : null}

              <button
                type="button"
                onClick={() => handleSearch()}
                disabled={isLoading || query.trim().length < 2 || disabled}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium bg-stone-100 hover:bg-[#C6923B] text-stone-700 hover:text-white disabled:opacity-40 disabled:pointer-events-none transition-all cursor-pointer shadow-2xs"
                title="Press Enter to search"
              >
                <span>Search</span>
                <span className="text-[10px] font-mono opacity-60">↵</span>
              </button>
            </div>
          </div>

          {/* Autocomplete Dropdown List */}
          {isOpen && hasSearched && (
            <div className="absolute z-50 left-0 right-0 mt-1.5 bg-white border border-stone-200 rounded-xl shadow-xl overflow-hidden divide-y divide-stone-100 max-h-64 overflow-y-auto animate-in fade-in slide-in-from-top-1 duration-150">
              {isLoading ? (
                <div className="p-4 text-center text-xs text-stone-500 flex items-center justify-center gap-2">
                  <svg className="animate-spin h-4 w-4 text-[#C6923B]" viewBox="0 0 24 24" fill="none">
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
                        isHighlighted ? "bg-[#FDF9F2] text-stone-900" : "hover:bg-stone-50 text-stone-700"
                      }`}
                    >
                      <div className="w-5 h-5 rounded-full bg-stone-100 flex items-center justify-center shrink-0 mt-0.5 text-stone-500">
                        <svg className="w-3 h-3 text-[#A27228]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            strokeWidth={2}
                            d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z"
                          />
                        </svg>
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="text-sm font-semibold text-stone-900 truncate">
                          {item.name}
                        </p>
                        <p className="text-xs text-stone-500 truncate mt-0.5">
                          {item.description}
                        </p>
                      </div>
                    </button>
                  );
                })
              ) : (
                <div className="p-4 text-center text-xs text-stone-500">
                  <p>No verified locations found matching &ldquo;{query}&rdquo;.</p>
                  <p className="text-[11px] text-stone-400 mt-1">
                    Try searching for a city, region, or park name.
                  </p>
                </div>
              )}

              <div className="px-3 py-1.5 bg-stone-50/80 text-[10px] text-stone-400 flex items-center justify-between">
                <span>Press Enter or click to select</span>
              </div>
            </div>
          )}
        </div>
      )}

      {error ? (
        <p className="text-xs text-red-600 mt-1.5 flex items-center gap-1 font-medium">
          <span>⚠️</span>
          <span>{error}</span>
        </p>
      ) : !value && hasSearched && !isLoading && suggestions.length === 0 && query.trim().length >= 2 ? (
        <p className="text-xs text-red-600 mt-1.5 flex items-center gap-1 font-medium">
          <span>⚠️</span>
          <span>
            Invalid location &ldquo;{query.trim()}&rdquo;. Please enter a valid city or destination and select from the search results.
          </span>
        </p>
      ) : helperText && !value ? (
        <p className="text-xs text-stone-400 mt-1">{helperText}</p>
      ) : null}
    </div>
  );
}

export interface LocationMultiPickerProps {
  label: string;
  placeholder?: string;
  places: VerifiedPlace[];
  onAddPlace: (place: VerifiedPlace) => void | Promise<void>;
  onRemovePlace: (placeId: string) => void | Promise<void>;
  disabled?: boolean;
  error?: string;
  isLoading?: boolean;
  onCandidateChange?: (place: VerifiedPlace | null) => void;
  candidateError?: string | null;
}

export function LocationMultiPicker({
  label,
  placeholder = "Add a stop...",
  places,
  onAddPlace,
  onRemovePlace,
  disabled = false,
  error,
  isLoading = false,
  onCandidateChange,
  candidateError,
}: LocationMultiPickerProps) {
  const [selectedCandidate, setSelectedCandidate] = useState<VerifiedPlace | null>(null);
  const [isAdding, setIsAdding] = useState(false);

  async function handleAdd() {
    if (!selectedCandidate || candidateError || isAdding) return;
    if (!places.some((p) => p.placeId === selectedCandidate.placeId)) {
      setIsAdding(true);
      try {
        await onAddPlace(selectedCandidate);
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
            placeholder={placeholder}
            value={selectedCandidate}
            onChange={(place) => {
              setSelectedCandidate(place);
              onCandidateChange?.(place);
            }}
            disabled={disabled || isLoading || isAdding}
            error={candidateError ?? undefined}
          />
        </div>
        <div className="pt-7">
          <button
            type="button"
            disabled={!selectedCandidate || !!candidateError || disabled || isLoading || isAdding}
            onClick={handleAdd}
            aria-label="Add stop"
            className="w-10 h-10 rounded-lg bg-[#C6923B] hover:bg-[#B3802F] disabled:opacity-40 disabled:pointer-events-none text-white flex items-center justify-center font-bold text-lg transition-colors shrink-0 shadow-xs cursor-pointer"
          >
            {isLoading || isAdding ? (
              <span className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
            ) : (
              "+"
            )}
          </button>
        </div>
      </div>

      {error && (
        <p className="text-xs text-red-600 flex items-center gap-1 mt-1">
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
              className="inline-flex items-center gap-2 pl-3 pr-2 py-1 rounded-full text-xs font-medium bg-[#FDF9F2] text-[#A27228] border border-[#C6923B]/30 shadow-2xs"
            >
              <span className="truncate max-w-[200px]" title={place.description}>
                📍 {place.name}
              </span>
              <button
                type="button"
                onClick={() => onRemovePlace(place.placeId)}
                className="hover:text-stone-900 text-[#A27228]/60 hover:bg-[#C6923B]/10 rounded-full w-4 h-4 flex items-center justify-center ml-0.5 cursor-pointer"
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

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

/**
 * Search for specific places (sights, restaurants, parks...) the trip must include. Only places on the
 * trip can be picked; matches elsewhere are listed with the reason they don't fit.
 */
export function MustVisitPicker({
  context,
  value,
  onChange,
  disabled = false,
  missingContextText = "Pick your destination or route first, then add the places you already know you want to visit.",
  id,
  initialQuery,
}: MustVisitPickerProps) {
  const [query, setQuery] = useState<string>(initialQuery ?? "");
  const [result, setResult] = useState<MustVisitSearchResult | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isOpen, setIsOpen] = useState<boolean>(false);
  const [activeIndex, setActiveIndex] = useState<number>(-1);
  const [error, setError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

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
    void handleSearch();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, for the query it was opened with
  }, []);

  function closeResults() {
    setIsOpen(false);
    setResult(null);
    setActiveIndex(-1);
  }

  async function handleSearch() {
    const trimmed = query.trim();
    if (!context || trimmed.length < 2) return;
    setIsLoading(true);
    setIsOpen(true);
    setError(null);
    setActiveIndex(0);
    try {
      setResult(await searchMustVisitPlaces(context, trimmed));
    } catch (err) {
      setResult(null);
      setError(err instanceof ApiError ? err.message : "Search failed. Please try again.");
    } finally {
      setIsLoading(false);
    }
  }

  function handleSelect(option: MustVisitOption) {
    if (!value.some((p) => p.placeId === option.placeId) && !isFull) {
      onChange([...value, toMustVisit(option)]);
    }
    setQuery("");
    closeResults();
  }

  function handleRemove(placeId: string) {
    onChange(value.filter((p) => p.placeId !== placeId));
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      if (isOpen && items.length > 0) {
        handleSelect(items[activeIndex >= 0 && activeIndex < items.length ? activeIndex : 0]);
      } else {
        void handleSearch();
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
          className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider"
        >
          Must-Visit Places
        </label>
        <span className="text-[11px] font-medium text-stone-400">
          {value.length} / {MAX_MUST_VISIT}
        </span>
      </div>

      {!context ? (
        <p className="text-xs text-stone-500 bg-stone-50 border border-dashed border-stone-300 rounded-lg px-3.5 py-3">
          {missingContextText}
        </p>
      ) : (
        <div className="relative">
          <div className="relative flex items-center">
            <span className="absolute left-3.5 text-stone-400 pointer-events-none">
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
                if (isOpen) closeResults();
              }}
              onKeyDown={handleKeyDown}
              placeholder={isFull ? "Must-visit list is full" : "Search a sight, restaurant or park (press Enter)..."}
              className="w-full rounded-lg border border-stone-300 bg-white pl-10 pr-24 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20 transition-all disabled:bg-stone-50"
              autoComplete="off"
            />
            <div className="absolute right-2 flex items-center gap-1">
              <button
                type="button"
                onClick={() => void handleSearch()}
                disabled={isLoading || query.trim().length < 2 || inputDisabled}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium bg-stone-100 hover:bg-[#C6923B] text-stone-700 hover:text-white disabled:opacity-40 disabled:pointer-events-none transition-all cursor-pointer shadow-2xs"
                title="Press Enter to search"
              >
                <span>{isLoading ? "Searching…" : "Search"}</span>
                <span className="text-[10px] font-mono opacity-60">↵</span>
              </button>
            </div>
          </div>

          {isOpen && (
            <div className="absolute z-50 left-0 right-0 mt-1.5 bg-white border border-stone-200 rounded-xl shadow-xl overflow-hidden max-h-80 overflow-y-auto">
              {isLoading ? (
                <div className="p-4 text-center text-xs text-stone-500">Searching places on your trip...</div>
              ) : error ? (
                <div className="p-4 text-center text-xs text-red-600">{error}</div>
              ) : (
                <>
                  {items.length > 0 ? (
                    <div className="divide-y divide-stone-100">
                      {items.map((item, index) => {
                        const already = value.some((p) => p.placeId === item.placeId);
                        return (
                          <button
                            key={item.placeId}
                            type="button"
                            disabled={already}
                            onClick={() => handleSelect(item)}
                            onMouseEnter={() => setActiveIndex(index)}
                            className={`w-full text-left px-3.5 py-2.5 flex items-start gap-3 transition-colors cursor-pointer disabled:cursor-default disabled:opacity-50 ${
                              index === activeIndex ? "bg-[#FDF9F2]" : "hover:bg-stone-50"
                            }`}
                          >
                            <span className="w-5 h-5 rounded-full bg-[#C6923B]/15 text-[#A27228] flex items-center justify-center shrink-0 mt-0.5 text-[11px]">
                              ★
                            </span>
                            <span className="min-w-0 flex-1">
                              <span className="flex items-center justify-between gap-2">
                                <span className="text-sm font-semibold text-stone-900 truncate">{item.name}</span>
                                {already && <span className="text-[10px] text-stone-400 shrink-0">Added</span>}
                              </span>
                              <span className="block text-xs text-stone-500 truncate mt-0.5">
                                {[formatType(item.primaryType), item.address].filter(Boolean).join(" · ")}
                              </span>
                              <span className="block text-[11px] text-emerald-700 mt-0.5">{item.hint}</span>
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="p-4 text-center text-xs text-stone-500">
                      No places matching &ldquo;{query}&rdquo; on this trip.
                    </div>
                  )}

                  {outside.length > 0 && (
                    <div className="border-t border-stone-200 bg-stone-50/80">
                      <p className="px-3.5 pt-2.5 pb-1 text-[10px] font-semibold text-stone-500 uppercase tracking-wider">
                        Outside your trip
                      </p>
                      {outside.map((item) => (
                        <div key={item.placeId} className="px-3.5 py-2 flex items-start gap-3 opacity-70" aria-disabled="true">
                          <span className="w-5 h-5 rounded-full bg-stone-200 text-stone-500 flex items-center justify-center shrink-0 mt-0.5 text-[11px]">
                            ×
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="block text-sm text-stone-700 truncate">{item.name}</span>
                            <span className="block text-[11px] text-stone-500">{item.reason}</span>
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
              className="flex items-center justify-between gap-3 px-3 py-2 rounded-lg border border-[#C6923B]/30 bg-[#FDF9F2]"
            >
              <span className="min-w-0">
                <span className="block text-sm font-semibold text-stone-900 truncate">
                  <span className="text-[#A27228] mr-1.5">★</span>
                  {place.name}
                </span>
                {(place.hint || place.address) && (
                  <span className="block text-xs text-stone-500 truncate mt-0.5">{place.hint || place.address}</span>
                )}
              </span>
              {!disabled && (
                <button
                  type="button"
                  onClick={() => handleRemove(place.placeId)}
                  className="text-xs font-medium text-stone-500 hover:text-red-600 bg-white hover:bg-red-50 border border-stone-200 px-2 py-1 rounded-md transition-colors shrink-0 cursor-pointer"
                  aria-label={`Remove ${place.name}`}
                >
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : context ? (
        <p className="text-[11px] text-stone-400 mt-1.5">
          These are always kept in your itinerary, and we plan the rest of each day around them.
        </p>
      ) : null}
    </div>
  );
}

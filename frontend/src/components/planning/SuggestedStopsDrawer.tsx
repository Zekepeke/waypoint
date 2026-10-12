"use client";
/* eslint-disable @next/next/no-img-element */

import React from "react";
import type { SwapSuggestion, TripLocation } from "./types";

export interface SuggestedStopsDrawerProps {
  suggestions: SwapSuggestion[];
  locations: TripLocation[];
  isOpen: boolean;
  onToggleOpen: (open: boolean) => void;
  onAddSuggestedStop: (suggestion: SwapSuggestion) => void;
}

export default function SuggestedStopsDrawer({
  suggestions,
  locations,
  isOpen,
  onToggleOpen,
  onAddSuggestedStop,
}: SuggestedStopsDrawerProps) {
  if (!suggestions.length) return null;

  return (
    <div className="absolute top-4 right-4 z-20 flex flex-col items-end">
      {isOpen ? (
        <div className="w-80 sm:w-96 rounded-2xl border border-border bg-panel/95 backdrop-blur-md shadow-xl overflow-hidden flex flex-col max-h-[calc(100vh-170px)] transition-all animate-in fade-in zoom-in-95 duration-150">
          {/* Tile Header */}
          <div className="p-3.5 border-b border-border flex items-center justify-between bg-surface/50">
            <div className="min-w-0 pr-2">
              <div className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-amber animate-pulse" />
                <h3 className="font-display text-sm font-bold text-ink truncate">
                  Suggested Stops
                </h3>
                <span className="rounded-full bg-amber/15 text-amber px-1.5 py-0.2 text-[10px] font-bold">
                  {suggestions.length}
                </span>
              </div>
              <p className="text-[11px] text-muted truncate mt-0.5">
                Extra locations to add to your route
              </p>
            </div>

            <button
              onClick={() => onToggleOpen(false)}
              className="text-muted hover:text-ink p-1.5 rounded-lg hover:bg-surface transition-colors cursor-pointer shrink-0"
              aria-label="Collapse suggested stops menu"
              title="Collapse menu"
            >
              <svg
                width="15"
                height="15"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
              >
                <path d="M4 6l4 4 4-4" />
              </svg>
            </button>
          </div>

          {/* Suggested Stops List */}
          <div className="p-3 overflow-y-auto space-y-2.5 max-h-[486px] min-h-0">
            {suggestions.map((suggestion) => {
              const isAdded = locations.some(
                (loc) =>
                  (loc.placeId && loc.placeId === suggestion.placeId) ||
                  loc.name.toLowerCase() === suggestion.name.toLowerCase()
              );

              return (
                <article
                  key={suggestion.id}
                  className="group flex h-[108px] shrink-0 rounded-xl border border-border overflow-hidden bg-panel hover:border-amber/70 transition-colors shadow-sm"
                >
                  {suggestion.imageUrl && (
                    <div className="relative w-24 h-full shrink-0 bg-surface overflow-hidden">
                      <img
                        src={suggestion.imageUrl}
                        alt={suggestion.name}
                        className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
                      />
                    </div>
                  )}

                  <div className="min-w-0 flex-1 p-2.5 flex flex-col justify-between overflow-hidden">
                    <div>
                      <div className="flex items-center justify-between gap-1.5">
                        <h4 className="font-display text-xs font-semibold leading-tight truncate">
                          {suggestion.name}
                        </h4>

                        <button
                          disabled={isAdded}
                          onClick={() => onAddSuggestedStop(suggestion)}
                          className={`rounded-lg px-2.5 py-0.5 text-[11px] font-semibold transition-colors shrink-0 ${
                            isAdded
                              ? "bg-emerald-500/10 text-emerald-600 border border-emerald-500/30 cursor-default"
                              : "bg-amber/10 text-amber hover:bg-amber hover:text-white border-0 cursor-pointer"
                          }`}
                        >
                          {isAdded ? "✓ Added" : "+ Add"}
                        </button>
                      </div>

                      <div className="flex items-center gap-1.5 mt-0.5 text-[10px] overflow-hidden whitespace-nowrap">
                        {suggestion.matchLabel && (
                          <span className="font-semibold text-amber shrink-0">
                            {suggestion.matchLabel}
                          </span>
                        )}
                        {suggestion.travelTime && (
                          <span className="text-muted truncate">
                            {suggestion.travelTime}
                          </span>
                        )}
                        {suggestion.rating != null && (
                          <span className="text-amber font-semibold flex items-center gap-0.5 shrink-0 ml-auto">
                            ★ {suggestion.rating.toFixed(1)}
                          </span>
                        )}
                      </div>

                      {suggestion.formattedAddress && (
                        <p className="text-[10px] text-muted truncate mt-0.5">
                          {suggestion.formattedAddress}
                        </p>
                      )}
                    </div>

                    {suggestion.description && (
                      <p className="text-[10px] text-muted mt-1 leading-tight line-clamp-2">
                        {suggestion.description}
                      </p>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        </div>
      ) : (
        /* Collapsed Pill Button */
        <button
          onClick={() => onToggleOpen(true)}
          className="flex items-center gap-2 rounded-xl border border-border bg-panel/95 backdrop-blur px-3.5 py-2 text-xs font-semibold text-ink shadow-md hover:border-amber/70 hover:bg-panel transition-all cursor-pointer group"
          aria-label="Expand suggested stops menu"
        >
          <span className="w-2 h-2 rounded-full bg-amber group-hover:scale-125 transition-transform" />
          <span>Suggested Stops</span>
          <span className="rounded-full bg-amber/15 text-amber px-1.5 py-0.2 text-[10px] font-bold">
            {suggestions.length}
          </span>
          <svg
            width="14"
            height="14"
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
          >
            <path d="M6 4l4 4-4 4" />
          </svg>
        </button>
      )}
    </div>
  );
}


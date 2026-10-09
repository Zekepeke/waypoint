"use client";
/* eslint-disable @next/next/no-img-element */

import React from "react";
import type { SwapSuggestion } from "./types";

export interface SuggestedSwapsListProps {
  suggestions: SwapSuggestion[];
  loading?: boolean;
  error?: string | null;
  swappingId?: string | null;
  onSwap: (suggestion: SwapSuggestion) => void;
}

export default function SuggestedSwapsList({
  suggestions,
  loading = false,
  error = null,
  swappingId = null,
  onSwap,
}: SuggestedSwapsListProps) {
  return (
    <div className="space-y-4">
      {/* Suggestions Header */}
      <div className="flex items-end justify-between gap-3 pt-1">
        <div>
          <h2 className="font-display text-base font-bold">Suggested Swaps</h2>
          <p className="text-xs text-muted">
            Alternative stops returned by Places & Recommendation API.
          </p>
        </div>
        {!loading && (
          <span className="text-xs text-muted shrink-0 font-medium">
            {suggestions.length} available
          </span>
        )}
      </div>

      {loading ? (
        <div className="space-y-2" aria-label="Loading suggested swaps">
          {[0, 1, 2].map((item) => (
            <div key={item} className="h-24 rounded-md bg-surface animate-pulse" />
          ))}
        </div>
      ) : error ? (
        <div className="rounded-lg border border-border bg-surface p-3 text-xs text-muted">
          {error}
        </div>
      ) : suggestions.length ? (
        suggestions.map((suggestion) => (
          <article
            key={suggestion.id}
            className="group flex rounded-xl border border-border overflow-hidden bg-panel hover:border-amber/70 transition-colors shadow-sm"
          >
            {suggestion.imageUrl && (
              <div className="relative w-24 shrink-0 bg-surface overflow-hidden">
                <img
                  src={suggestion.imageUrl}
                  alt={suggestion.name}
                  className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
                />
              </div>
            )}

            <div className="min-w-0 flex-1 p-3">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <h3 className="font-display text-sm font-semibold leading-tight truncate">
                    {suggestion.name}
                  </h3>
                  <div className="flex items-center gap-2 mt-1">
                    {suggestion.matchLabel && (
                      <span className="text-xs font-semibold text-amber">
                        {suggestion.matchLabel}
                      </span>
                    )}
                    {suggestion.travelTime && (
                      <span className="text-xs text-muted">
                        {suggestion.travelTime}
                      </span>
                    )}
                    {suggestion.rating != null && (
                      <span className="text-xs text-amber font-semibold flex items-center gap-0.5">
                        ★ {suggestion.rating.toFixed(1)}
                      </span>
                    )}
                  </div>
                  {suggestion.formattedAddress && (
                    <p className="text-[11px] text-muted truncate mt-0.5">
                      {suggestion.formattedAddress}
                    </p>
                  )}
                </div>

                <button
                  disabled={swappingId != null}
                  onClick={() => onSwap(suggestion)}
                  className="rounded-lg bg-amber/10 px-2.5 py-1 text-xs font-semibold text-amber border-0 cursor-pointer hover:bg-amber hover:text-white transition-colors shrink-0 disabled:opacity-50"
                >
                  {swappingId === suggestion.id ? "Swapping…" : "Swap"}
                </button>
              </div>

              {suggestion.description && (
                <p className="text-xs text-muted mt-2 leading-relaxed line-clamp-2">
                  {suggestion.description}
                </p>
              )}
            </div>
          </article>
        ))
      ) : (
        <div className="rounded-xl border border-border bg-surface p-4 text-center">
          <p className="text-xs text-muted">
            No swap suggestions are available for this stop.
          </p>
        </div>
      )}
    </div>
  );
}


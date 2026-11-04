"use client";

import { useMemo, useState } from "react";
import type { SwapSuggestion } from "@/app/trip-planning/page";
import PlaceImage from "@/components/PlaceImage";
import { Button } from "@/components/ui";
import { getNormalizedCoords } from "@/lib/mapCache";

type Option = SwapSuggestion & { distanceKm: number | null };
type Kind = "all" | "visits" | "meals";

const SHOWN = 8;

function distanceLabel(km: number | null): string | null {
  if (km == null) return null;
  const miles = km * 0.621371;
  return miles < 0.1 ? "Right next to it" : `${miles < 10 ? miles.toFixed(1) : Math.round(miles)} mi away`;
}

export interface InsertStopPickerProps {
  /** Where the place will go, e.g. "Between Sagrada Família and lunch". */
  label: string;
  /** The trip's suggested places, nearest the slot first (suggestionsForSlot). */
  options: Option[];
  onPick: (option: SwapSuggestion) => void;
  onClose: () => void;
  /** Search every place on the trip, not only the suggestions, for what was typed, to add it as a must-visit.
   * Omitted for anyone who can't change the trip's must-visits. */
  onAddAsMustVisit?: (query: string) => void;
}

/** Pick one of the trip's suggested places to add at a spot in the itinerary. */
export default function InsertStopPicker({ label, options, onPick, onClose, onAddAsMustVisit }: InsertStopPickerProps) {
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<Kind>("all");

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    return options.filter((o) => {
      if (kind === "meals" && !o.isMeal) return false;
      if (kind === "visits" && o.isMeal) return false;
      if (!q) return true;
      return [o.name, o.category, o.summary].some((text) => text?.toLowerCase().includes(q));
    });
  }, [options, query, kind]);

  return (
    <div
      className="rounded-xl border border-amber/50 bg-panel shadow-md p-3 space-y-2.5"
      onClick={(event) => event.stopPropagation()}
      role="dialog"
      aria-label={`Add a place: ${label}`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-display text-sm font-bold text-ink">Add a place</p>
          <p className="text-[11px] text-muted truncate">{label}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="text-xs font-semibold text-muted hover:text-ink bg-transparent border-0 p-1 cursor-pointer"
        >
          Cancel
        </button>
      </div>

      <input
        type="search"
        autoFocus
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && onClose()}
        placeholder="Filter suggestions (museum, tapas, park…)"
        className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-ink focus:outline-none focus:border-amber"
      />
      <div className="flex gap-1.5" role="radiogroup" aria-label="Kind of place">
        {(
          [
            ["all", "All"],
            ["visits", "Things to do"],
            ["meals", "Food"],
          ] as const
        ).map(([value, text]) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={kind === value}
            onClick={() => setKind(value)}
            className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold border cursor-pointer transition-colors ${
              kind === value ? "bg-amber text-white border-amber" : "bg-transparent text-muted border-border hover:text-ink"
            }`}
          >
            {text}
          </button>
        ))}
      </div>

      {matches.length === 0 ? (
        <div className="py-2 text-center space-y-2">
          <p className="text-xs text-muted">
            {options.length === 0 ? "Every suggested place is already in your plan." : "No suggestions match."} This only
            searches the places suggested for this trip.
          </p>
          {onAddAsMustVisit && query.trim() && (
            <Button
              variant="secondary"
              size="sm"
              title={`Search every place on your trip for "${query.trim()}"`}
              onClick={() => onAddAsMustVisit(query.trim())}
            >
              Add as a must-visit
            </Button>
          )}
        </div>
      ) : (
        <ul className="space-y-1.5 max-h-72 overflow-y-auto list-none p-0 m-0">
          {matches.slice(0, SHOWN).map((option) => {
            const coords = getNormalizedCoords(option);
            const distance = distanceLabel(option.distanceKm);
            return (
              <li key={option.id}>
                <button
                  type="button"
                  onClick={() => onPick(option)}
                  className="group w-full flex items-center gap-2.5 rounded-lg border border-border bg-panel p-1.5 text-left cursor-pointer hover:border-amber/70 transition-colors"
                >
                  <PlaceImage
                    name={option.name}
                    lat={coords?.lat}
                    lng={coords?.lng}
                    imageUrl={option.imageUrl}
                    stored={option}
                    className="w-12 h-12 shrink-0 rounded-md"
                    showCredit={false}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block text-xs font-semibold text-ink truncate group-hover:text-amber">{option.name}</span>
                    <span className="block text-[11px] text-muted truncate">
                      {[option.category?.replace(/_/g, " "), distance].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                  <span className="text-[11px] font-semibold text-amber shrink-0 pr-1">+ Add</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

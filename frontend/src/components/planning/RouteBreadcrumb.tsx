"use client";

import React from "react";
import type { TripLocation } from "./types";

export interface RouteBreadcrumbProps {
  locations: TripLocation[];
  selectedId: string | null;
  onSelectLocation: (location: TripLocation) => void;
  onDeselect: () => void;
}

export default function RouteBreadcrumb({
  locations,
  selectedId,
  onSelectLocation,
  onDeselect,
}: RouteBreadcrumbProps) {
  if (!locations.length) return null;

  return (
    <div className="absolute bottom-4 left-4 right-4 flex justify-center pointer-events-none">
      <div className="max-w-full overflow-x-auto rounded-xl border border-border bg-panel/95 shadow-md backdrop-blur px-3 py-1.5 pointer-events-auto">
        <div className="flex items-center min-w-max gap-1">
          {locations.map((location, index) => (
            <React.Fragment key={location.id}>
              {index > 0 && <div className="w-4 md:w-6 h-px bg-amber/50" />}
              <button
                onClick={() => {
                  if (selectedId === location.id) {
                    onDeselect();
                  } else {
                    onSelectLocation(location);
                  }
                }}
                className="flex items-center gap-1.5 bg-transparent border-0 px-2 py-1 cursor-pointer group rounded-lg hover:bg-surface transition-colors"
              >
                <span
                  className={`w-5 h-5 rounded-full flex items-center justify-center text-[11px] font-semibold transition-colors ${
                    selectedId === location.id
                      ? "bg-amber text-white shadow-sm ring-2 ring-amber/30 scale-110"
                      : selectedId
                      ? "bg-surface text-muted/50 opacity-60"
                      : "bg-surface text-muted group-hover:bg-amber/20"
                  }`}
                >
                  {index + 1}
                </span>
                <span
                  className={`text-xs max-w-20 truncate ${
                    selectedId === location.id
                      ? "text-ink font-bold"
                      : selectedId
                      ? "text-muted/50"
                      : "text-muted"
                  }`}
                >
                  {location.name.split(",")[0]}
                </span>
              </button>
            </React.Fragment>
          ))}
        </div>
      </div>
    </div>
  );
}


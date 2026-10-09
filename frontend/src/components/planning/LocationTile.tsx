"use client";
/* eslint-disable @next/next/no-img-element */

import React from "react";
import type { TripLocation } from "./types";
import { formatTimeWindow, formatShortAddress } from "./types";
import { ActivityWeatherTile, WeatherConditionIcon, formatTemp } from "@/components/WeatherTile";

export interface LocationTileProps {
  location: TripLocation;
  stopIndex: number;
  onSelect: (location: TripLocation) => void;
  onEdit: (location: TripLocation) => void;
  tempUnit?: "F" | "C";
}

export default function LocationTile({
  location,
  stopIndex,
  onSelect,
  onEdit,
  tempUnit = "F",
}: LocationTileProps) {
  const displayTimeWindow =
    location.timeWindow ||
    formatTimeWindow(location.startTime, location.endTime) ||
    (location.status && location.status.includes(":") ? location.status : null);
  const displayAddress = formatShortAddress(
    location.formattedAddress || location.formatted_address,
    location.name
  );

  return (
    <article
      onClick={() => onSelect(location)}
      className="group rounded-xl border border-border bg-panel hover:border-amber/60 overflow-hidden cursor-pointer transition-all shadow-sm p-3.5 flex flex-col gap-2.5"
    >
      {/* Header with stop number badge, compact title, weather badge, and edit button */}
      <div className="flex items-start justify-between gap-2.5 pb-2 border-b border-border/50">
        <div className="flex items-center gap-2 min-w-0 flex-1">
          <span className="w-6 h-6 rounded-full bg-surface text-ink flex items-center justify-center text-xs font-bold shrink-0 border border-border/80 shadow-xs">
            {stopIndex + 1}
          </span>
          <h3 className="font-display font-semibold text-sm text-ink leading-snug truncate group-hover:text-amber transition-colors">
            {location.name}
          </h3>
          {location.weather && (
            <ActivityWeatherTile weather={location.weather} variant="pill" unit={tempUnit} />
          )}
        </div>

        <button
          onClick={(event) => {
            event.stopPropagation();
            onEdit(location);
          }}
          className="text-muted hover:text-ink bg-transparent border-0 p-1 cursor-pointer shrink-0 rounded hover:bg-surface transition-colors"
          aria-label={`Edit ${location.name}`}
        >
          <svg
            width="15"
            height="15"
            viewBox="0 0 20 20"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
          >
            <path d="m13.5 3.5 3 3L7 16H4v-3L13.5 3.5Z" />
          </svg>
        </button>
      </div>

      {/* Picture on the bottom left, details on the right */}
      <div className="flex items-stretch gap-3 min-h-[92px]">
        <div className="relative w-28 h-24 shrink-0 rounded-lg bg-surface overflow-hidden flex items-center justify-center border border-border/50">
          {location.imageUrl ? (
            <img
              src={location.imageUrl}
              alt={location.name}
              className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
            />
          ) : (
            <svg
              width="24"
              height="24"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              className="text-muted"
            >
              <path d="M4 20V8l8-4 8 4v12M9 20v-6h6v6" />
            </svg>
          )}
        </div>

        <div className="min-w-0 flex-1 flex flex-col justify-between py-0.5">
          <div>
            <div className="flex items-center gap-2 flex-wrap text-xs text-muted">
              {location.nights != null && location.nights > 0 && (
                <span>
                  {location.nights} {location.nights === 1 ? "night" : "nights"} stay
                </span>
              )}
              {location.rating != null && (
                <span className="flex items-center gap-0.5 text-xs text-amber font-semibold">
                  ★ {location.rating.toFixed(1)}
                  {location.userRatingsTotal ? (
                    <span className="text-muted font-normal text-[11px]">
                      ({location.userRatingsTotal > 1000
                        ? `${(location.userRatingsTotal / 1000).toFixed(1)}k`
                        : location.userRatingsTotal})
                    </span>
                  ) : null}
                </span>
              )}
            </div>

            {displayAddress && (
              <p className="text-[11px] text-muted truncate mt-1">
                {displayAddress}
              </p>
            )}
          </div>

          <div className="mt-auto pt-2 flex items-center gap-2 flex-wrap">
            {displayTimeWindow && (
              <span className="inline-flex items-center gap-1 rounded-md bg-amber/10 px-2 py-0.5 text-[11px] font-semibold text-amber border border-amber/20">
                <svg
                  width="11"
                  height="11"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                >
                  <circle cx="8" cy="8" r="7" />
                  <path d="M8 4v4l2.5 2.5" />
                </svg>
                <span>{displayTimeWindow}</span>
              </span>
            )}
            {location.weather && (
              <span className="inline-flex items-center gap-1.5 rounded-md bg-surface px-2 py-0.5 text-[11px] font-medium text-ink border border-border/60">
                <WeatherConditionIcon condition={location.weather.condition} size={12} className="text-amber shrink-0" />
                <span>
                  {formatTemp(location.weather.temperature, tempUnit)}
                  {location.weather.condition ? ` · ${location.weather.condition}` : ""}
                </span>
                {location.weather.precipitationLikelihood != null && location.weather.precipitationLikelihood > 15 && (
                  <span className="text-blue-600 font-normal">
                    ({Math.round(location.weather.precipitationLikelihood)}%)
                  </span>
                )}
              </span>
            )}
            {location.type && (
              <span className="rounded bg-surface px-2 py-0.5 text-[11px] text-muted font-medium border border-border/40">
                {location.type}
              </span>
            )}
          </div>
        </div>
      </div>
    </article>
  );
}


"use client";
/* eslint-disable @next/next/no-img-element */

import React from "react";
import type { TripLocation } from "./types";
import { formatTimeWindow } from "./types";
import { ActivityWeatherTile } from "@/components/WeatherTile";

export interface SelectedStopCardProps {
  location: TripLocation;
  stopIndex: number;
  onEdit: (location: TripLocation) => void;
  tempUnit?: "F" | "C";
}

export default function SelectedStopCard({
  location,
  stopIndex,
  onEdit,
  tempUnit = "F",
}: SelectedStopCardProps) {
  return (
    <section className="rounded-xl border border-border overflow-hidden bg-panel shadow-sm">
      {location.imageUrl && (
        <div className="relative h-32 bg-surface overflow-hidden">
          <img
            src={location.imageUrl}
            alt={location.name}
            className="w-full h-full object-cover"
          />
          <span className="absolute top-2 left-2 rounded bg-panel/95 px-2 py-1 text-xs font-semibold text-amber shadow-sm">
            Stop {stopIndex + 1}
          </span>
        </div>
      )}

      <div className="p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 className="font-display text-lg font-bold leading-tight">
              {location.name}
            </h2>
            {location.description && (
              <p className="text-xs text-muted mt-1.5 leading-relaxed">
                {location.description}
              </p>
            )}
          </div>

          <button
            onClick={() => onEdit(location)}
            className="text-muted hover:text-ink bg-transparent border-0 p-0 cursor-pointer shrink-0"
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

        {(location.nights != null ||
          location.type ||
          location.status ||
          location.timeWindow ||
          location.startTime ||
          location.dayNumber != null) && (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-4 pt-3 border-t border-border">
            {location.dayNumber != null && (
              <div>
                <p className="text-xs text-muted">Day</p>
                <p className="text-xs font-semibold mt-0.5">
                  Day {location.dayNumber}
                </p>
              </div>
            )}
            {(location.timeWindow || location.startTime) && (
              <div>
                <p className="text-xs text-muted">Time Window</p>
                <p className="text-xs font-semibold text-amber mt-0.5 flex items-center gap-1">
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
                  <span>
                    {location.timeWindow ||
                      formatTimeWindow(location.startTime, location.endTime)}
                  </span>
                </p>
              </div>
            )}
            {location.nights != null && location.nights > 0 && (
              <div>
                <p className="text-xs text-muted">Stay</p>
                <p className="text-xs font-semibold mt-0.5">
                  {location.nights}{" "}
                  {location.nights === 1 ? "night" : "nights"}
                </p>
              </div>
            )}
            {location.type && (
              <div>
                <p className="text-xs text-muted">Type</p>
                <p className="text-xs font-semibold mt-0.5 truncate">
                  {location.type}
                </p>
              </div>
            )}
          </div>
        )}

        <div className="mt-4 pt-3 border-t border-border">
          <ActivityWeatherTile
            activityName={location.name}
            locationName={
              location.formattedAddress ||
              location.formatted_address ||
              location.address ||
              undefined
            }
            time={
              location.timeWindow ||
              formatTimeWindow(location.startTime, location.endTime) ||
              location.startTime ||
              undefined
            }
            weather={location.weather}
            dayWeather={location.dayWeather}
            startTime={location.startTime}
            endTime={location.endTime}
            variant="detail"
            unit={tempUnit}
          />
        </div>
      </div>
    </section>
  );
}


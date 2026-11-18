"use client";

import Icon from "@/components/Icon";
import { OFF_PATH_LIMITS } from "@/lib/tripAdapter";

type TripType = "destination" | "road_trip";

const COPY: Record<TripType, { title: string; help: (place: string) => string; low: string; high: string }> = {
  road_trip: {
    title: "Off-Path Distance",
    help: () => "How far off your route you're willing to drive for stops, meals and sights",
    low: "tight to the road",
    high: "wide detours",
  },
  destination: {
    title: "Off-Path Distance",
    help: (place) => `How far outside ${place} you're willing to venture for day trips and sights`,
    low: "stay in the city",
    high: "nearby towns",
  },
};

function toMiles(km: number): string {
  const miles = km / 1.60934;
  return miles < 10 ? miles.toFixed(1) : String(Math.round(miles));
}

export interface OffPathDistanceFieldProps {
  tripType: TripType;
  /** The value being typed, in km ("" while the field is cleared). */
  value: string;
  onChange: (value: string) => void;
  error?: string;
  /** The destination's name, for the destination trip's help text. */
  placeName?: string | null;
  /** No box and no help sentence: the label, value, slider and its two ends only (the trip form). */
  plain?: boolean;
}

/**
 * The traveler's off-path distance (preferences.detourKm): a slider and a number box limited to the trip type's
 * range (OFF_PATH_LIMITS), so a far-flung value can't be picked in the first place.
 */
export default function OffPathDistanceField({ tripType, value, onChange, error, placeName, plain = false }: OffPathDistanceFieldProps) {
  const { min, max, default: fallback } = OFF_PATH_LIMITS[tripType];
  const copy = COPY[tripType];
  const parsed = parseFloat(value);
  const shown = Number.isFinite(parsed) ? parsed : fallback;

  return (
    <div
      className={
        plain
          ? "space-y-2.5"
          : "p-3.5 rounded-xl border border-(color:--color-border) bg-(color:--color-background)/50 space-y-2.5"
      }
    >
      <div className="flex items-center justify-between gap-3">
        <div>
          <label
            htmlFor={`off-path-${tripType}`}
            className={plain ? "wp-label" : "text-xs sm:text-sm font-medium text-(color:--color-text-primary)"}
          >
            {copy.title}
          </label>
          {!plain && (
            <div className="text-[11px] text-(color:--color-text-secondary) mt-0.5 leading-snug">
              {copy.help(placeName?.trim() || "your destination")}
            </div>
          )}
        </div>
        <span className="shrink-0 text-xs font-semibold text-(color:--color-accent) bg-(color:--color-surface) px-2.5 py-1 rounded-md border border-(color:--color-border)">
          {shown === 0 ? "Destination only" : `${shown} km · ${toMiles(shown)} mi`}
        </span>
      </div>
      <div className="flex items-center gap-3 pt-1">
        <input
          id={`off-path-${tripType}`}
          type="range"
          min={min}
          max={max}
          step="1"
          value={Math.min(max, Math.max(min, shown))}
          onChange={(e) => onChange(e.target.value)}
          aria-label={`${copy.title} in kilometers`}
          className="flex-1 accent-(color:--color-accent) h-1.5 bg-(color:--color-surface-muted) rounded-lg cursor-pointer"
        />
        <div className="relative w-20 shrink-0">
          <input
            type="number"
            min={min}
            max={max}
            step="1"
            value={value}
            onChange={(e) => onChange(e.target.value)}
            placeholder={String(fallback)}
            aria-label={`${copy.title} in kilometers (${min} to ${max})`}
            aria-invalid={Boolean(error)}
            className={`w-full rounded-lg border bg-(color:--color-surface) px-2.5 py-1 text-center text-xs font-medium text-(color:--color-text-primary) focus:outline-none transition-all [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none ${
              error
                ? "border-(color:--color-error) ring-2 ring-(color:--color-error)/20"
                : "border-(color:--color-border) focus:border-(color:--color-accent) focus:ring-1 focus:ring-(color:--color-focus)"
            }`}
          />
          <span className="absolute right-2 top-1.5 text-[10px] text-(color:--color-text-secondary) pointer-events-none">km</span>
        </div>
      </div>
      {error && (
        <p className="text-xs text-(color:--color-error) mt-1 flex items-center gap-1 font-medium">
          <Icon name="triangle-alert" size={14} />
          <span>{error}</span>
        </p>
      )}
      {plain ? (
        <div className="flex justify-between text-[11px] text-(color:--color-text-secondary) px-0.5">
          <span>{copy.low}</span>
          <span>{copy.high}</span>
        </div>
      ) : (
        <div className="flex justify-between text-[10px] text-(color:--color-text-secondary) px-0.5">
          <span>
            {min} km ({copy.low})
          </span>
          <span>{fallback} km (default)</span>
          <span>
            {max} km ({copy.high})
          </span>
        </div>
      )}
    </div>
  );
}

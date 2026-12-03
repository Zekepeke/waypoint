"use client";

import Icon from "@/components/Icon";
import React from "react";
import type {
  PlanActivityWeather,
  PlanDayWeather,
  PlanHourlyForecastPoint,
  PlanTransitWeather,
} from "@/lib/api";

// ─── Weather Condition Icons ──────────────────────────────────────────────────

export interface WeatherIconProps {
  condition?: string | null;
  className?: string;
  size?: number;
}

export function WeatherConditionIcon({
  condition,
  className = "text-amber",
  size = 24,
}: WeatherIconProps) {
  const norm = (condition || "").toLowerCase();

  // Thunderstorm / Storm
  if (norm.includes("thunder") || norm.includes("storm") || norm.includes("lightning")) {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={className}
        aria-hidden="true"
      >
        <path d="M17.5 15a4.5 4.5 0 0 0 .5-8.97A7 7 0 0 0 4.5 9.5a5 5 0 0 0 1 9.9" />
        <path d="m13 14-3 5h4l-2 5" />
      </svg>
    );
  }

  // Rain / Drizzle / Showers
  if (norm.includes("rain") || norm.includes("shower") || norm.includes("drizzle") || norm.includes("precip")) {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={className}
        aria-hidden="true"
      >
        <path d="M20 16.58A5 5 0 0 0 18 7h-1.26A8 8 0 1 0 4 15.25" />
        <path d="M8 19v2" />
        <path d="M8 13v2" />
        <path d="M12 21v2" />
        <path d="M12 15v2" />
        <path d="M16 19v2" />
        <path d="M16 13v2" />
      </svg>
    );
  }

  // Snow / Ice / Flurries
  if (norm.includes("snow") || norm.includes("ice") || norm.includes("flurr") || norm.includes("hail")) {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={className}
        aria-hidden="true"
      >
        <path d="M8 15h.01" />
        <path d="M8 19h.01" />
        <path d="M12 17h.01" />
        <path d="M12 21h.01" />
        <path d="M16 15h.01" />
        <path d="M16 19h.01" />
        <path d="M20 16.58A5 5 0 0 0 18 7h-1.26A8 8 0 1 0 4 15.25" />
      </svg>
    );
  }

  // Partly Cloudy / Scattered Clouds
  if (norm.includes("partly") || (norm.includes("cloud") && norm.includes("sun"))) {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={className}
        aria-hidden="true"
      >
        <path d="M12 2v2" />
        <path d="m4.93 4.93 1.41 1.41" />
        <path d="M20 12h2" />
        <path d="m19.07 4.93-1.41 1.41" />
        <path d="M15.94 10.58A5.5 5.5 0 0 0 9 6.25a5.53 5.53 0 0 0-1.8 4.33" />
        <path d="M17.5 21a4.5 4.5 0 0 0 .5-8.97A7 7 0 0 0 5 15.5a5 5 0 0 0 1.5 5.5h11z" />
      </svg>
    );
  }

  // Overcast / Cloudy / Fog / Mist
  if (norm.includes("cloud") || norm.includes("overcast") || norm.includes("fog") || norm.includes("mist")) {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={className}
        aria-hidden="true"
      >
        <path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9z" />
      </svg>
    );
  }

  // Wind / Breeze
  if (norm.includes("wind") || norm.includes("breez")) {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={className}
        aria-hidden="true"
      >
        <path d="M17.7 7.7a2.5 2.5 0 1 1 1.8 4.3H2" />
        <path d="M9.6 4.6A2 2 0 1 1 11 8H2" />
        <path d="M12.6 19.4A2 2 0 1 0 14 16H2" />
      </svg>
    );
  }

  // Default: Sunny / Clear
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2" />
      <path d="M12 20v2" />
      <path d="m4.93 4.93 1.41 1.41" />
      <path d="m17.66 17.66 1.41 1.41" />
      <path d="M2 12h2" />
      <path d="M20 12h2" />
      <path d="m6.34 17.66-1.41 1.41" />
      <path d="m19.07 4.93-1.41 1.41" />
    </svg>
  );
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

export function formatTemp(degrees?: number | null, unit: "F" | "C" = "F"): string {
  if (degrees == null || isNaN(degrees)) return "--°";
  const val = unit === "C" ? Math.round(((degrees - 32) * 5) / 9) : Math.round(degrees);
  return `${val}°${unit}`;
}

export function formatPrecip(precip?: number | null): string {
  if (precip == null || isNaN(precip)) return "0%";
  return `${Math.round(precip)}%`;
}

function formatSunTime(timeStr?: string | null): string {
  if (!timeStr) return "--";
  if (timeStr.includes("T")) {
    try {
      const d = new Date(timeStr);
      if (!isNaN(d.getTime())) {
        return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
      }
    } catch {
      // fallback
    }
  }
  return timeStr;
}

function formatHourLabel(timeStr?: string | null): string {
  if (!timeStr) return "";
  const parts = timeStr.split(":");
  const h = parseInt(parts[0], 10);
  if (isNaN(h)) return timeStr;
  const ampm = h >= 12 ? "PM" : "AM";
  const h12 = h % 12 || 12;
  return `${h12} ${ampm}`;
}

function parseHourNumber(timeStr?: string | null): number | null {
  if (!timeStr) return null;
  const h = parseInt(timeStr.split(":")[0], 10);
  return isNaN(h) ? null : h;
}

/**
 * Matches an activity's planned time window (startTime – endTime) against available hourly forecast points
 * from either the activity's own weather or its day's weather.
 */
export function resolveActivityWeather(
  activityWeather?: PlanActivityWeather | null,
  dayWeather?: PlanDayWeather | null,
  startTime?: string | null,
  endTime?: string | null
): PlanActivityWeather | null {
  const startH = parseHourNumber(startTime) ?? parseHourNumber(activityWeather?.time);
  const endH = parseHourNumber(endTime);
  const allHourly: PlanHourlyForecastPoint[] =
    (activityWeather?.hourlyForecast && activityWeather.hourlyForecast.length > 0
      ? activityWeather.hourlyForecast
      : dayWeather?.hourlyForecast) ?? [];

  let windowHourly: PlanHourlyForecastPoint[] = [];
  if (allHourly.length > 0 && startH != null) {
    const lastH = endH != null && endH >= startH ? endH : startH + 1;
    windowHourly = allHourly.filter((pt) => {
      const h = parseHourNumber(pt.time);
      return h != null && h >= startH && h <= lastH;
    });
  } else if (activityWeather?.hourlyForecast && activityWeather.hourlyForecast.length > 0) {
    windowHourly = activityWeather.hourlyForecast;
  }

  // If activityWeather already has a valid temperature or condition
  if (activityWeather && (activityWeather.temperature != null || activityWeather.condition)) {
    // If user retimed the activity and dayWeather has hourly points for the new startH, match the new hour
    const matchedPt =
      startH != null && dayWeather?.hourlyForecast?.length
        ? dayWeather.hourlyForecast.find((pt) => parseHourNumber(pt.time) === startH)
        : undefined;
    return {
      ...activityWeather,
      temperature: matchedPt?.temperature ?? activityWeather.temperature,
      precipitationLikelihood: matchedPt?.precipitationLikelihood ?? activityWeather.precipitationLikelihood,
      condition: matchedPt?.condition ?? activityWeather.condition,
      time: startTime || activityWeather.time,
      isHistoricalAverage: Boolean(activityWeather.isHistoricalAverage || dayWeather?.isHistoricalAverage),
      hourlyForecast: windowHourly,
    };
  }

  // Fallback: match from dayWeather's hourlyForecast or daily summary if available
  if (dayWeather && (dayWeather.maxTemperature != null || dayWeather.condition)) {
    const matchedPt =
      startH != null && dayWeather.hourlyForecast?.length
        ? dayWeather.hourlyForecast.find((pt) => parseHourNumber(pt.time) === startH) ??
          dayWeather.hourlyForecast[0]
        : undefined;
    const estTemp =
      matchedPt?.temperature ??
      (dayWeather.maxTemperature != null && dayWeather.minTemperature != null
        ? Math.round((dayWeather.maxTemperature + dayWeather.minTemperature) / 2)
        : dayWeather.maxTemperature);
    return {
      temperature: estTemp,
      precipitationLikelihood: matchedPt?.precipitationLikelihood ?? dayWeather.precipitationLikelihood,
      condition: matchedPt?.condition ?? dayWeather.condition,
      time: startTime || matchedPt?.time || null,
      temperatureUnit: dayWeather.temperatureUnit,
      isHistoricalAverage: Boolean(dayWeather.isHistoricalAverage),
      hourlyForecast: windowHourly,
    };
  }

  return null;
}

// ─── Day Weather Tile ─────────────────────────────────────────────────────────

export interface DayWeatherTileProps {
  dayDate?: string;
  dayNumber?: number;
  locationName?: string;
  weather?: PlanDayWeather | null;
  variant?: "card" | "compact" | "banner" | "inline" | "detailed";
  unit?: "F" | "C";
  className?: string;
}

export function DayWeatherTile({
  dayDate,
  dayNumber,
  locationName,
  weather,
  variant = "card",
  unit = "F",
  className = "",
}: DayWeatherTileProps) {
  const hasWeather =
    weather != null &&
    (weather.maxTemperature != null ||
      weather.minTemperature != null ||
      Boolean(weather.condition));
  const condition = weather?.condition || "Clear";
  const maxTemp = weather?.maxTemperature;
  const minTemp = weather?.minTemperature;
  const precip = weather?.precipitationLikelihood;
  const sunrise = formatSunTime(weather?.sunrise);
  const sunset = formatSunTime(weather?.sunset);
  const isHistorical = Boolean(weather?.isHistoricalAverage);
  const hourlyList = React.useMemo(() => {
    const raw = weather?.hourlyForecast ?? [];
    if (raw.length <= 12) return raw;
    // Show waking hours (06:00 - 22:00) if 24 hours are present
    const waking = raw.filter((pt) => {
      const h = parseHourNumber(pt.time);
      return h == null || (h >= 6 && h <= 22);
    });
    return waking.length > 0 ? waking : raw;
  }, [weather?.hourlyForecast]);

  if (!hasWeather) {
    if (variant === "inline" || variant === "compact") {
      return (
        <span className={`inline-flex items-center gap-1.5 text-xs text-muted italic ${className}`}>
          The weather forecast is not available
        </span>
      );
    }
    return (
      <div
        className={`rounded-xl border border-border/70 bg-surface/60 px-3.5 py-2.5 text-xs text-muted italic ${className}`}
      >
        The weather forecast is not available
      </div>
    );
  }

  // Plain text, no chrome: for headers that already have plenty going on.
  if (variant === "inline") {
    return (
      <p
        className={`flex items-center gap-1.5 text-xs text-muted ${className}`}
        title={`Weather for ${locationName || "the day"}: ${condition}`}
      >
        <WeatherConditionIcon condition={condition} size={14} className="text-amber shrink-0" />
        {weather?.condition && (
          <>
            <span className="capitalize">{weather.condition}</span>
            <span aria-hidden="true">·</span>
          </>
        )}
        <span className="font-semibold text-ink">{formatTemp(maxTemp, unit)}</span>
        {minTemp != null && <span>/ {formatTemp(minTemp, unit)}</span>}
        {precip != null && precip > 0 && (
          <>
            <span aria-hidden="true">·</span>
            <span className="text-blue-600">{formatPrecip(precip)} rain</span>
          </>
        )}
        {isHistorical && (
          <span className="rounded bg-amber/10 text-amber px-1.5 py-0.2 text-[10px] font-semibold">
            Typical for this time of year
          </span>
        )}
      </p>
    );
  }

  if (variant === "compact") {
    return (
      <div
        className={`inline-flex items-center gap-2 rounded-full border border-border/80 bg-surface/90 px-3 py-1 shadow-xs backdrop-blur-xs text-xs ${className}`}
        title={`Weather for ${locationName || "the day"}: ${condition}`}
      >
        <WeatherConditionIcon condition={condition} size={15} className="text-amber shrink-0" />
        <span className="font-semibold text-ink">
          {formatTemp(maxTemp, unit)}
          {minTemp != null && (
            <span className="text-muted font-normal ml-1">/ {formatTemp(minTemp, unit)}</span>
          )}
        </span>
        {precip != null && (
          <span className="flex items-center gap-1 text-[11px] text-blue-600 font-medium border-l border-border/60 pl-2">
            <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor">
              <path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z" />
            </svg>
            {formatPrecip(precip)}
          </span>
        )}
        {sunset !== "--" && (
          <span className="text-[11px] text-muted font-medium border-l border-border/60 pl-2 whitespace-nowrap">
            Sunset {sunset}
          </span>
        )}
        {isHistorical && (
          <span
            className="rounded-full bg-amber/15 text-amber px-1.5 py-0.2 text-[10px] font-semibold border border-amber/25"
            title="What this date is usually like here, from the same dates in the last 5 years. The forecast replaces it about 2 weeks ahead."
          >
            Typical for this time of year
          </span>
        )}
      </div>
    );
  }

  if (variant === "detailed") {
    return (
      <div
        className={`@container w-full max-w-full min-w-0 overflow-hidden rounded-xl border border-amber/30 bg-surface/90 p-3 space-y-2.5 shadow-2xs ${className}`}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Summary Row: Condition, High/Low, Precipitation, Sun Schedule, Historical Badge */}
        <div className="flex flex-wrap items-center justify-between gap-2 min-w-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber/15 text-amber">
              <WeatherConditionIcon condition={condition} size={20} />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className="font-display text-sm font-bold text-ink capitalize">
                  {condition}
                </span>
                {isHistorical && (
                  <span
                    className="rounded bg-amber/15 text-amber border border-amber/30 px-1.5 py-0.5 text-[10px] font-semibold leading-none"
                    title="What this date is usually like here, from the same dates in the last 5 years. The forecast replaces it about 2 weeks ahead."
                  >
                    Typical for this time of year
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 text-[11px] text-muted mt-0.5 flex-wrap">
                <span>
                  High <strong className="text-ink">{formatTemp(maxTemp, unit)}</strong> · Low{" "}
                  <strong className="text-ink">{formatTemp(minTemp, unit)}</strong>
                </span>
                <span>·</span>
                <span className="text-blue-600 font-semibold flex items-center gap-0.5">
                  <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor">
                    <path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z" />
                  </svg>
                  {formatPrecip(precip)}<span className="hidden @min-[22rem]:inline">&nbsp;precip</span>
                </span>
                {(sunrise !== "--" || sunset !== "--") && (
                  <>
                    <span>·</span>
                    <span>
                      <Icon name="sunrise" size={13} className="mr-1" />{sunrise} – {sunset}
                    </span>
                  </>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Hourly Forecast Strip (constrained to tile width and scrollable) */}
        {hourlyList.length > 0 && (
          <div className="pt-2 border-t border-border/60 w-full min-w-0 overflow-hidden">
            <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1.5">
              Hourly Forecast ({isHistorical ? "Typical Day" : "Local Time"})
            </p>
            <div
              onWheel={(event) => {
                if (Math.abs(event.deltaY) > Math.abs(event.deltaX)) {
                  event.currentTarget.scrollLeft += event.deltaY;
                }
              }}
              className="flex items-stretch gap-1.5 w-full max-w-full min-w-0 overflow-x-auto overscroll-x-contain pb-1.5 [scrollbar-width:thin]"
            >
              {hourlyList.map((pt) => (
                <div
                  key={pt.time}
                  className="flex flex-col items-center justify-between rounded-lg bg-panel border border-border/60 px-2 py-1.5 min-w-[54px] shrink-0 text-center"
                >
                  <span className="text-[10px] font-medium text-muted whitespace-nowrap">
                    {formatHourLabel(pt.time)}
                  </span>
                  <div className="my-1">
                    <WeatherConditionIcon
                      condition={pt.condition || condition}
                      size={14}
                      className="text-amber"
                    />
                  </div>
                  <span className="text-xs font-bold text-ink">
                    {formatTemp(pt.temperature, unit)}
                  </span>
                  <span className="text-[10px] text-blue-600 font-medium">
                    {formatPrecip(pt.precipitationLikelihood)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  }

  if (variant === "banner") {
    return (
      <div
        className={`relative overflow-hidden rounded-2xl border border-amber/25 bg-gradient-to-r from-amber/10 via-surface to-amber/5 p-4 sm:p-5 shadow-xs ${className}`}
      >
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-amber/15 text-amber shadow-xs">
              <WeatherConditionIcon condition={condition} size={28} />
            </div>
            <div>
              <div className="flex items-center gap-2">
                {dayNumber != null && (
                  <span className="rounded-md bg-amber px-2 py-0.5 text-[11px] font-bold text-white uppercase tracking-wider">
                    Day {dayNumber}
                  </span>
                )}
                {locationName && (
                  <h3 className="font-display text-base font-bold text-ink leading-tight">
                    {locationName}
                  </h3>
                )}
              </div>
              <p className="mt-1 text-xs text-muted flex items-center gap-2">
                <span>{condition}</span>
                {dayDate && <span className="text-border">•</span>}
                {dayDate && <span>{dayDate}</span>}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-5 sm:gap-7 border-t sm:border-t-0 sm:border-l border-border/70 pt-3 sm:pt-0 sm:pl-6">
            <div className="text-right sm:text-left">
              <span className="text-[11px] font-medium uppercase tracking-wider text-muted block">
                High / Low
              </span>
              <span className="text-xl font-bold font-display text-ink leading-snug">
                {formatTemp(maxTemp, unit)}{" "}
                <span className="text-sm font-normal text-muted">/ {formatTemp(minTemp, unit)}</span>
              </span>
            </div>

            <div>
              <span className="text-[11px] font-medium uppercase tracking-wider text-muted block">
                Precipitation
              </span>
              <span className="flex items-center gap-1 text-sm font-semibold text-blue-700">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor">
                  <path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z" />
                </svg>
                {formatPrecip(precip)}
              </span>
            </div>

            {(sunrise !== "--" || sunset !== "--") && (
              <div className="hidden md:block">
                <span className="text-[11px] font-medium uppercase tracking-wider text-muted block">
                  Sun Schedule
                </span>
                <span className="text-xs text-ink font-medium">
                  ↑ {sunrise} · ↓ {sunset}
                </span>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  // Default "card" variant
  return (
    <div
      className={`rounded-2xl border border-border/80 bg-surface p-5 shadow-xs transition-all hover:border-amber/40 hover:shadow-md ${className}`}
    >
      <div className="flex items-start justify-between gap-3 mb-4">
        <div>
          {dayNumber != null && (
            <span className="inline-block rounded-md bg-amber/15 text-amber px-2 py-0.5 text-[11px] font-bold tracking-wide uppercase mb-1">
              Day {dayNumber} Forecast
            </span>
          )}
          {locationName && (
            <h4 className="font-display text-base font-bold text-ink leading-tight">
              {locationName}
            </h4>
          )}
          {dayDate && <p className="text-xs text-muted mt-0.5">{dayDate}</p>}
        </div>

        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-amber/10 text-amber shadow-2xs">
          <WeatherConditionIcon condition={condition} size={24} />
        </div>
      </div>

      <div className="mb-4 flex items-baseline justify-between rounded-xl bg-surface-muted/60 p-3.5 border border-border/50">
        <div>
          <span className="text-xs font-medium text-muted block">Expected Weather</span>
          <span className="font-display text-lg font-bold text-ink">{condition}</span>
        </div>
        <div className="text-right">
          <span className="font-display text-2xl font-extrabold text-ink leading-none">
            {formatTemp(maxTemp, unit)}
          </span>
          {minTemp != null && (
            <span className="text-xs text-muted block mt-0.5">Low: {formatTemp(minTemp, unit)}</span>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2.5 pt-1 text-xs">
        <div className="flex items-center gap-2 rounded-lg bg-surface-muted/40 p-2.5 border border-border/40">
          <span className="flex h-7 w-7 items-center justify-center rounded-md bg-blue-50 text-blue-600 shrink-0">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
              <path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z" />
            </svg>
          </span>
          <div className="min-w-0">
            <span className="text-[10px] uppercase font-semibold text-muted block">Rain Chance</span>
            <span className="font-semibold text-ink truncate block">{formatPrecip(precip)}</span>
          </div>
        </div>

        <div className="flex items-center gap-2 rounded-lg bg-surface-muted/40 p-2.5 border border-border/40">
          <span className="flex h-7 w-7 items-center justify-center rounded-md bg-amber/15 text-amber shrink-0">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4" />
            </svg>
          </span>
          <div className="min-w-0">
            <span className="text-[10px] uppercase font-semibold text-muted block">Sunrise / Sunset</span>
            <span className="font-semibold text-ink truncate block">
              {sunrise} / {sunset}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

// ─── Activity Weather Tile ────────────────────────────────────────────────────

export interface ActivityWeatherTileProps {
  activityName?: string;
  category?: string;
  time?: string;
  locationName?: string;
  weather?: PlanActivityWeather | null;
  dayWeather?: PlanDayWeather | null;
  startTime?: string | null;
  endTime?: string | null;
  variant?: "card" | "compact" | "pill" | "detail";
  unit?: "F" | "C";
  className?: string;
}

export function ActivityWeatherTile({
  activityName,
  category = "Activity",
  time,
  locationName,
  weather,
  dayWeather,
  startTime,
  endTime,
  variant = "card",
  unit = "F",
  className = "",
}: ActivityWeatherTileProps) {
  const resolved = React.useMemo(
    () => resolveActivityWeather(weather, dayWeather, startTime, endTime),
    [weather, dayWeather, startTime, endTime]
  );

  const hasWeather =
    resolved != null &&
    (resolved.temperature != null || Boolean(resolved.condition));
  const temp = resolved?.temperature;
  const precip = resolved?.precipitationLikelihood;
  const condition = resolved?.condition || "Clear";
  const displayTime = time || resolved?.time || "Planned Time";
  const isHistorical = Boolean(resolved?.isHistoricalAverage);
  const hourlyWindow = resolved?.hourlyForecast ?? [];

  if (!hasWeather) {
    if (variant === "pill") {
      return null;
    }
    return (
      <div
        className={`rounded-xl border border-border/70 bg-surface/60 px-3.5 py-2.5 text-xs text-muted italic ${className}`}
      >
        The weather forecast is not available
      </div>
    );
  }

  // Contextual activity weather advice
  const isRainLikely = precip != null && precip >= 35;
  const isVeryHot = temp != null && temp >= 88;
  const isChilly = temp != null && temp <= 50;

  const tipText = isRainLikely
    ? "Rain forecast — keep an umbrella handy"
    : isVeryHot
    ? "Warm conditions — stay hydrated"
    : isChilly
    ? "Cooler air — dress in layers"
    : "Ideal weather for this stop";

  if (variant === "pill") {
    return (
      <span
        className={`inline-flex items-center gap-1.5 rounded-full bg-surface/40 px-2.5 py-0.5 text-xs text-muted border border-border/80 ${className}`}
        title={`${condition} at ${displayTime}${isHistorical ? " (typical for this time of year)" : ""}`}
      >
        <WeatherConditionIcon condition={condition} size={13} className="text-amber shrink-0" />
        <span className="font-medium text-ink">{formatTemp(temp, unit)}</span>
      </span>
    );
  }

  if (variant === "compact") {
    return (
      <div
        className={`flex items-center justify-between gap-3 rounded-xl border border-border/70 bg-surface/90 px-3.5 py-2.5 shadow-2xs backdrop-blur-xs text-xs ${className}`}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-amber/15 text-amber">
            <WeatherConditionIcon condition={condition} size={16} />
          </div>
          <div className="min-w-0">
            <p className="font-semibold text-ink truncate text-xs">{activityName || "Activity"}</p>
            <p className="text-[11px] text-muted truncate">{displayTime}</p>
          </div>
        </div>

        <div className="text-right shrink-0">
          <span className="font-bold text-ink text-sm font-display block">
            {formatTemp(temp, unit)}
          </span>
          <span className="text-[10px] text-muted block capitalize">{condition}</span>
        </div>
      </div>
    );
  }

  if (variant === "detail") {
    return (
      <div
        className={`w-full max-w-full min-w-0 overflow-hidden rounded-xl border border-amber/25 bg-surface/70 p-3.5 space-y-2.5 ${className}`}
      >
        <div className="flex items-center justify-between gap-2 flex-wrap min-w-0">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="text-[11px] font-bold uppercase tracking-wider text-muted">
              Weather at Planned Time
            </span>
            {isHistorical && (
              <span
                className="rounded bg-amber/15 text-amber border border-amber/30 px-1.5 py-0.5 text-[10px] font-semibold leading-none"
                title="What this date is usually like here, from the same dates in the last 5 years. The forecast replaces it about 2 weeks ahead."
              >
                Typical for this time of year
              </span>
            )}
          </div>
          {displayTime && (
            <span className="text-[11px] font-semibold text-amber">
              {displayTime}
            </span>
          )}
        </div>

        <div className="@container flex items-center justify-between gap-3 rounded-lg bg-panel p-2.5 border border-border/60 min-w-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber/15 text-amber">
              <WeatherConditionIcon condition={condition} size={20} />
            </div>
            <div className="min-w-0">
              <p className="font-display text-sm font-bold text-ink capitalize truncate">
                {condition}
              </p>
              <p className="text-[11px] text-muted truncate">{tipText}</p>
            </div>
          </div>

          <div className="text-right shrink-0">
            <span className="font-display text-lg font-bold text-ink block leading-none">
              {formatTemp(temp, unit)}
            </span>
            <span className="text-[11px] text-blue-600 font-semibold flex items-center justify-end gap-0.5 mt-1">
              <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor">
                <path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z" />
              </svg>
              {formatPrecip(precip)}<span className="hidden @min-[20rem]:inline">&nbsp;precip</span>
            </span>
          </div>
        </div>

        {hourlyWindow.length > 1 && (
          <div className="pt-1 w-full min-w-0 overflow-hidden">
            <p className="text-[10px] font-semibold uppercase tracking-wider text-muted mb-1.5">
              Hourly Breakdown During Visit
            </p>
            <div
              onWheel={(event) => {
                if (Math.abs(event.deltaY) > Math.abs(event.deltaX)) {
                  event.currentTarget.scrollLeft += event.deltaY;
                }
              }}
              className="flex items-stretch gap-1.5 w-full max-w-full min-w-0 overflow-x-auto overscroll-x-contain pb-1.5 [scrollbar-width:thin]"
            >
              {hourlyWindow.map((pt) => (
                <div
                  key={pt.time}
                  className="flex flex-col items-center justify-between rounded-lg bg-panel border border-border/60 px-2.5 py-1.5 min-w-[56px] shrink-0 text-center"
                >
                  <span className="text-[10px] font-medium text-muted whitespace-nowrap">
                    {formatHourLabel(pt.time)}
                  </span>
                  <div className="my-0.5">
                    <WeatherConditionIcon
                      condition={pt.condition || condition}
                      size={13}
                      className="text-amber"
                    />
                  </div>
                  <span className="text-xs font-bold text-ink">
                    {formatTemp(pt.temperature, unit)}
                  </span>
                  <span className="text-[10px] text-blue-600 font-medium">
                    {formatPrecip(pt.precipitationLikelihood)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  }

  // Default "card" variant
  return (
    <div
      className={`rounded-2xl border border-border/80 bg-surface p-4 sm:p-5 shadow-xs transition-all hover:border-amber/40 hover:shadow-md ${className}`}
    >
      <div className="flex items-start justify-between gap-3 mb-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <span className="rounded-md bg-surface-muted px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-muted border border-border/40">
              {category}
            </span>
            {displayTime && (
              <span className="text-xs font-semibold text-amber flex items-center gap-1">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="12" cy="12" r="10" />
                  <polyline points="12 6 12 12 16 14" />
                </svg>
                {displayTime}
              </span>
            )}
          </div>
          <h4 className="font-display text-base font-bold text-ink leading-snug truncate">
            {activityName || "Scheduled Activity"}
          </h4>
          {locationName && (
            <p className="text-xs text-muted truncate mt-0.5">{locationName}</p>
          )}
        </div>

        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber/10 text-amber shadow-2xs">
          <WeatherConditionIcon condition={condition} size={22} />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2.5 my-3 rounded-xl bg-surface-muted/50 p-3 border border-border/40 text-xs">
        <div>
          <span className="text-[10px] uppercase font-semibold text-muted block">Forecast at Time</span>
          <span className="font-bold font-display text-base text-ink">{condition}</span>
        </div>
        <div className="text-right">
          <span className="text-[10px] uppercase font-semibold text-muted block">Temperature</span>
          <span className="font-display text-xl font-bold text-ink leading-tight">
            {formatTemp(temp, unit)}
          </span>
        </div>
      </div>

      <div className="flex items-center justify-between text-xs pt-1">
        <div className="flex items-center gap-1.5 text-blue-700 font-medium">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor">
            <path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z" />
          </svg>
          <span>Rain: {formatPrecip(precip)}</span>
        </div>

        <div className="text-right">
          <span className="text-[11px] text-muted italic">{tipText}</span>
        </div>
      </div>
    </div>
  );
}

// ─── Transit Weather Tile (Road Trips) ────────────────────────────────────────

export interface TransitWeatherTileProps {
  fromLocation?: string;
  toLocation?: string;
  driveMinutes?: number;
  transitWeather?: PlanTransitWeather | null;
  unit?: "F" | "C";
  className?: string;
}

export function TransitWeatherTile({
  fromLocation = "Origin",
  toLocation = "Destination",
  driveMinutes,
  transitWeather,
  unit = "F",
  className = "",
}: TransitWeatherTileProps) {
  const cond = transitWeather?.condition || "Fair driving weather";
  const maxTemp = transitWeather?.maxTemperature;
  const minTemp = transitWeather?.minTemperature;
  const precip = transitWeather?.precipitationLikelihood;
  const waypoints = transitWeather?.waypoints || [];

  return (
    <div
      className={`rounded-2xl border border-amber/30 bg-gradient-to-br from-surface via-surface to-amber/5 p-5 shadow-xs ${className}`}
    >
      <div className="flex items-start justify-between gap-3 mb-3">
        <div>
          <span className="inline-block rounded-md bg-amber px-2 py-0.5 text-[10px] font-bold text-white uppercase tracking-wider mb-1">
            Road Trip Transit Weather
          </span>
          <h4 className="font-display text-base font-bold text-ink">
            {fromLocation} → {toLocation}
          </h4>
          {driveMinutes != null && (
            <p className="text-xs text-muted mt-0.5">
              Approx. {Math.floor(driveMinutes / 60)}h {driveMinutes % 60}m driving corridor
            </p>
          )}
        </div>

        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-amber/15 text-amber shadow-2xs">
          <WeatherConditionIcon condition={cond} size={24} />
        </div>
      </div>

      <div className="mb-4 rounded-xl bg-surface-muted/60 p-3.5 border border-border/50 flex items-center justify-between">
        <div>
          <span className="text-xs font-semibold text-muted block">Corridor Conditions</span>
          <span className="font-display text-sm font-bold text-ink">{cond}</span>
        </div>
        <div className="text-right">
          <span className="font-display text-lg font-bold text-ink">
            {formatTemp(maxTemp, unit)}
            {minTemp != null && (
              <span className="text-xs font-normal text-muted ml-1">/ {formatTemp(minTemp, unit)}</span>
            )}
          </span>
          {precip != null && (
            <span className="block text-[11px] text-blue-600 font-medium">
              Precip: {formatPrecip(precip)}
            </span>
          )}
        </div>
      </div>

      {waypoints.length > 0 && (
        <div className="space-y-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-muted block">
            Corridor Waypoints
          </span>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {waypoints.map((wp, idx) => (
              <div
                key={idx}
                className="flex items-center justify-between rounded-lg bg-surface p-2.5 border border-border/60 text-xs"
              >
                <div className="min-w-0 pr-2">
                  <p className="font-medium text-ink truncate">{wp.name || `Waypoint ${idx + 1}`}</p>
                  <p className="text-[10px] text-muted">{wp.condition || "Clear"}</p>
                </div>
                <div className="text-right shrink-0">
                  <span className="font-bold text-ink">{formatTemp(wp.temperature, unit)}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ─── Modular Temperature Unit Hook & Toggle ───────────────────────────────────

const TEMP_UNIT_STORAGE_KEY = "waypoint_temp_unit";
const TEMP_UNIT_EVENT_NAME = "waypoint:temp-unit-change";

/**
 * Modular React hook that reads and persists the user's preferred temperature unit ("F" | "C")
 * across the Trip Planning page, Calendar page, and Settings page.
 */
export function useTemperatureUnit(initialUnit: "F" | "C" = "F"): [
  "F" | "C",
  (nextUnit: "F" | "C") => void
] {
  const [unit, setUnitState] = React.useState<"F" | "C">(() => {
    if (typeof window !== "undefined") {
      const saved = window.localStorage.getItem(TEMP_UNIT_STORAGE_KEY);
      if (saved === "C" || saved === "F") return saved;
    }
    return initialUnit;
  });

  React.useEffect(() => {
    if (typeof window === "undefined") return;
    const syncUnit = () => {
      const saved = window.localStorage.getItem(TEMP_UNIT_STORAGE_KEY);
      if (saved === "C" || saved === "F") {
        setUnitState(saved);
      }
    };
    syncUnit();
    window.addEventListener("storage", syncUnit);
    window.addEventListener(TEMP_UNIT_EVENT_NAME, syncUnit);
    return () => {
      window.removeEventListener("storage", syncUnit);
      window.removeEventListener(TEMP_UNIT_EVENT_NAME, syncUnit);
    };
  }, []);

  const setUnit = React.useCallback((nextUnit: "F" | "C") => {
    setUnitState(nextUnit);
    if (typeof window !== "undefined") {
      try {
        window.localStorage.setItem(TEMP_UNIT_STORAGE_KEY, nextUnit);
        window.dispatchEvent(new CustomEvent(TEMP_UNIT_EVENT_NAME, { detail: nextUnit }));
      } catch {
        // ignore storage errors
      }
    }
  }, []);

  return [unit, setUnit];
}

export interface TemperatureUnitToggleProps {
  unit: "F" | "C";
  onChange: (nextUnit: "F" | "C") => void;
  className?: string;
}

/** Modular °F / °C segmented toggle reusable in headers, calendars, and settings menus. */
export function TemperatureUnitToggle({
  unit,
  onChange,
  className = "",
}: TemperatureUnitToggleProps) {
  return (
    <div
      className={`wp-segmented bg-surface-muted p-0.5 rounded-lg border border-border/70 flex items-center ${className}`}
      role="group"
      aria-label="Temperature unit"
    >
      <button
        type="button"
        onClick={() => onChange("F")}
        className={`px-2 py-1 text-[11px] font-semibold rounded-md transition-all cursor-pointer border-0 ${
          unit === "F"
            ? "bg-panel text-ink shadow-2xs"
            : "bg-transparent text-muted hover:text-ink"
        }`}
        aria-pressed={unit === "F"}
      >
        °F
      </button>
      <button
        type="button"
        onClick={() => onChange("C")}
        className={`px-2 py-1 text-[11px] font-semibold rounded-md transition-all cursor-pointer border-0 ${
          unit === "C"
            ? "bg-panel text-ink shadow-2xs"
            : "bg-transparent text-muted hover:text-ink"
        }`}
        aria-pressed={unit === "C"}
      >
        °C
      </button>
    </div>
  );
}



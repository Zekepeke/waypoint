/**
 * Export a trip's plan: an .ics calendar file (Apple Calendar, Google Calendar, Outlook) or a printable PDF.
 * Both are built in the browser from the plan the page already holds; nothing goes through the backend.
 */
import type { BudgetSummary, PlanActivity, PlanDay, PlanDayWeather, TripResponse } from "./api";
import type { TripExportFormat } from "@/components/planning/TripExportOptions";
import { formatPrecip, formatTemp, resolveActivityWeather } from "@/components/WeatherTile";
import { formatPlanDate, formatTimeRange } from "./tripAdapter";
import { iconSvg, weatherIconName } from "./icons";

export interface TripExportData {
  tripId: string;
  name: string;
  startDate: string;
  endDate: string;
  destination: string;
  budgetUsd?: number | null;
  /** The plan's own estimate of what the trip costs one traveler. */
  estimatedCostUsd?: number | null;
  pace?: string | null;
  /** The unit the traveler reads temperatures in on the calendar (forecasts are stored in °F). */
  tempUnit?: "F" | "C";
  days: PlanDay[];
}

export function exportDataFromTrip(
  trip: TripResponse,
  days: PlanDay[],
  {
    budget,
    name = trip.name,
    tempUnit,
    estimatedCostUsd,
  }: {
    budget?: BudgetSummary | null;
    name?: string;
    tempUnit?: "F" | "C";
    /** The cost the page shows (chosen flights and hotels, estimates for what the trip leaves out); else the plan's. */
    estimatedCostUsd?: number | null;
  } = {}
): TripExportData {
  return {
    tripId: trip.id,
    name: name || "Trip",
    startDate: trip.startDate,
    endDate: trip.endDate,
    destination: trip.destinationSummary,
    budgetUsd: trip.preferences?.budget ?? budget?.budgetUsd ?? null,
    estimatedCostUsd: estimatedCostUsd ?? budget?.totalUsd ?? null,
    pace: trip.preferences?.pace ?? null,
    tempUnit,
    days,
  };
}

export async function exportTrip(format: TripExportFormat, data: TripExportData): Promise<void> {
  if (!data.days.some((day) => day.activities.length > 0)) {
    throw new Error("This trip doesn't have a plan to export yet.");
  }
  if (format === "ics") {
    downloadTripIcs(data);
  } else {
    await printTripPdf(data);
  }
}

// --- Calendar file ---

/** Minutes since midnight for "HH:MM" (hours past 24 allowed), or null if it isn't a time. */
function parseMinutes(time?: string | null): number | null {
  const match = /^(\d{1,2}):(\d{2})/.exec(time ?? "");
  if (!match) return null;
  return parseInt(match[1], 10) * 60 + parseInt(match[2], 10);
}

/** "2026-06-15" plus minutes since that midnight -> "20260615T093000" (a local, floating time). */
function icsLocalDateTime(date: string, minutes: number): string {
  const [y, m, d] = date.split("-").map((part) => parseInt(part, 10));
  const dt = new Date(Date.UTC(y, m - 1, d, 0, minutes));
  const pad = (n: number) => String(n).padStart(2, "0");
  return (
    `${dt.getUTCFullYear()}${pad(dt.getUTCMonth() + 1)}${pad(dt.getUTCDate())}` +
    `T${pad(dt.getUTCHours())}${pad(dt.getUTCMinutes())}00`
  );
}

function icsUtcStamp(now: Date): string {
  return now.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
}

function escapeIcsText(text: string): string {
  return text
    .replace(/\\/g, "\\\\")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,")
    .replace(/\r?\n/g, "\\n");
}

/** Lines longer than 75 bytes are folded onto continuation lines that start with a space (RFC 5545 3.1). */
function foldIcsLine(line: string): string {
  const encoder = new TextEncoder();
  const parts: string[] = [];
  let current = "";
  let currentBytes = 0;
  for (const char of line) {
    const bytes = encoder.encode(char).length;
    const limit = parts.length === 0 ? 75 : 74; // continuation lines spend one byte on the leading space
    if (currentBytes + bytes > limit) {
      parts.push(current);
      current = "";
      currentBytes = 0;
    }
    current += char;
    currentBytes += bytes;
  }
  parts.push(current);
  return parts.join("\r\n ");
}

function eventDescription(activity: PlanActivity): string {
  const lines: string[] = [];
  if (activity.summary) lines.push(activity.summary);
  else if (activity.category) lines.push(activity.category);
  if (activity.estimatedCostUsd != null) lines.push(`Estimated cost: ${formatUsd(activity.estimatedCostUsd)}`);
  if (activity.openingHours) lines.push(`Hours: ${activity.openingHours}`);
  if (activity.phone) lines.push(`Phone: ${activity.phone}`);
  if (activity.website) lines.push(activity.website);
  lines.push("Planned with Waypoint");
  return lines.join("\n");
}

/**
 * The plan as an iCalendar file, one event per scheduled activity and meal.
 *
 * Times are written as floating local times (no time zone): the plan stores the destination's local clock
 * time without saying which zone that is, and a floating time shows at that clock time on whatever device
 * opens the file.
 */
export function buildTripIcs(data: TripExportData, now: Date = new Date()): string {
  const stamp = icsUtcStamp(now);
  const lines: string[] = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Waypoint//Trip Export//EN",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    `X-WR-CALNAME:${escapeIcsText(data.name)}`,
  ];

  for (const day of data.days) {
    day.activities.forEach((activity, index) => {
      const start = parseMinutes(activity.startTime);
      let end = parseMinutes(activity.endTime);
      if (start === null) return;
      if (end === null) end = start + 60;
      if (end <= start) end += 24 * 60; // runs past midnight

      const location = activity.address
        ? `${activity.name}, ${activity.address}`
        : activity.name;

      lines.push(
        "BEGIN:VEVENT",
        `UID:${data.tripId}-${day.date}-${index}@waypoint`,
        `DTSTAMP:${stamp}`,
        `DTSTART:${icsLocalDateTime(day.date, start)}`,
        `DTEND:${icsLocalDateTime(day.date, end)}`,
        `SUMMARY:${escapeIcsText(activity.name)}`,
        `LOCATION:${escapeIcsText(location)}`,
        `DESCRIPTION:${escapeIcsText(eventDescription(activity))}`,
        `CATEGORIES:${escapeIcsText(activity.isMeal ? "Meal" : activity.category || "Activity")}`
      );
      if (activity.location) {
        lines.push(`GEO:${activity.location.lat};${activity.location.lng}`);
      }
      if (activity.website) {
        lines.push(`URL:${activity.website}`);
      }
      lines.push("END:VEVENT");
    });
  }

  lines.push("END:VCALENDAR");
  return lines.map(foldIcsLine).join("\r\n") + "\r\n";
}

function fileSlug(name: string): string {
  return name.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "trip";
}

export function downloadTripIcs(data: TripExportData): void {
  const blob = new Blob([buildTripIcs(data)], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${fileSlug(data.name)}.ics`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// --- PDF ---

function formatUsd(amount: number): string {
  return amount.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatDateRange(start: string, end: string): string {
  const first = formatPlanDate(start);
  const last = formatPlanDate(end);
  const year = start.slice(0, 4);
  if (!first) return "";
  return last && last !== first ? `${first} – ${last}, ${year}` : `${first}, ${year}`;
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// The calendar page's own wording for durations, meal types and travel modes (app/calendar/page.tsx).
function formatDuration(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h > 0 && m > 0) return `${h} hr ${m} min`;
  if (h > 0) return `${h} hr${h > 1 ? "s" : ""}`;
  return `${m} mins`;
}

function mealTypeFromTime(startTime: string): "Breakfast" | "Lunch" | "Dinner" {
  const minutes = parseMinutes(startTime) ?? 0;
  if (minutes < 11 * 60) return "Breakfast";
  if (minutes < 16 * 60) return "Lunch";
  return "Dinner";
}

/** Walk when the stops are within 1.5 km (with a 1.3 detour factor), as the recommendation system plans it. */
function travelMode(prev: PlanActivity, curr: PlanActivity, minutes: number): "walk" | "drive" {
  if (prev.location && curr.location) {
    const toRad = (deg: number) => (deg * Math.PI) / 180;
    const dLat = toRad(curr.location.lat - prev.location.lat);
    const dLng = toRad(curr.location.lng - prev.location.lng);
    const a =
      Math.sin(dLat / 2) ** 2 +
      Math.cos(toRad(prev.location.lat)) * Math.cos(toRad(curr.location.lat)) * Math.sin(dLng / 2) ** 2;
    const km = 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a)) * 1.3;
    return km <= 1.5 ? "walk" : "drive";
  }
  return minutes <= 15 ? "walk" : "drive";
}

/** The weather's line icon (lib/icons.ts), in the text color around it. */
function weatherIcon(condition: string | null | undefined, size: number): string {
  return iconSvg(weatherIconName(condition), { size });
}

/** "2026-06-15T07:12" (Open-Meteo, local to the place) -> "7:12 AM". */
function formatSunTime(time?: string | null): string | null {
  if (!time) return null;
  return formatTimeRange(time.includes("T") ? time.split("T")[1] : time, null) || null;
}

function dayWeatherHtml(weather: PlanDayWeather | null | undefined, unit: "F" | "C"): string {
  if (!weather || (weather.maxTemperature == null && !weather.condition)) {
    return `<div class="day-weather muted">Weather not available yet</div>`;
  }
  const rain =
    weather.precipitationLikelihood != null && weather.precipitationLikelihood > 0
      ? `<span class="rain">${formatPrecip(weather.precipitationLikelihood)} rain</span>`
      : "";
  const sunrise = formatSunTime(weather.sunrise);
  const sunset = formatSunTime(weather.sunset);
  return `
    <div class="day-weather">
      <div class="wx-main">
        <span class="wx-icon">${weatherIcon(weather.condition, 26)}</span>
        <div>
          <div class="wx-temps">
            <strong>${formatTemp(weather.maxTemperature, unit)}</strong>
            ${weather.minTemperature != null ? `<span>/ ${formatTemp(weather.minTemperature, unit)}</span>` : ""}
          </div>
          <div class="wx-cond">${escapeHtml(weather.condition ?? "")}</div>
        </div>
      </div>
      <div class="wx-meta">
        ${rain}
        ${sunrise ? `<span>Sunrise ${sunrise}</span>` : ""}
        ${sunset ? `<span>Sunset ${sunset}</span>` : ""}
        ${weather.isHistoricalAverage ? `<span class="hist">Hist. Avg</span>` : ""}
      </div>
    </div>`;
}

function activityWeatherPill(activity: PlanActivity, day: PlanDay, unit: "F" | "C"): string {
  const weather = resolveActivityWeather(activity.weather, day.weather, activity.startTime, activity.endTime);
  if (!weather || (weather.temperature == null && !weather.condition)) return "";
  const parts = [`${weatherIcon(weather.condition, 12)} ${formatTemp(weather.temperature, unit)}`];
  if (weather.condition) parts.push(escapeHtml(weather.condition));
  const rain =
    weather.precipitationLikelihood != null && weather.precipitationLikelihood > 0
      ? ` · <span class="rain">${formatPrecip(weather.precipitationLikelihood)} rain</span>`
      : "";
  return `<span class="wx-pill">${parts.join(" · ")}${rain}</span>`;
}

function entryDetails(activity: PlanActivity): string {
  const lines: string[] = [];
  if (activity.summary) lines.push(`<p class="summary-line">${escapeHtml(activity.summary)}</p>`);
  const facts = [
    activity.address,
    activity.estimatedCostUsd != null
      ? activity.estimatedCostUsd === 0
        ? "Free"
        : `~${formatUsd(activity.estimatedCostUsd)}`
      : null,
  ].filter((part): part is string => Boolean(part));
  if (facts.length) lines.push(`<p class="facts">${escapeHtml(facts.join(" · "))}</p>`);
  return lines.join("");
}

const PDF_FONTS =
  "https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@600;700" +
  "&family=Figtree:wght@400;500;600;700&family=Space+Mono:wght@400;700&display=swap";

// Waypoint's design tokens (styles/theme.css); the calendar's "amber" classes are the pine accent.
const PDF_STYLES = `
  :root {
    --paper: #eeebdd; --panel: #f8f5ec; --surface-muted: #e1ddc8; --ink: #16291f; --muted: #55645a;
    --border: #cdc9b3; --accent: #234a39; --accent-5: rgb(35 74 57 / 5%); --accent-10: rgb(35 74 57 / 10%);
    --accent-15: rgb(35 74 57 / 15%); --accent-20: rgb(35 74 57 / 20%); --accent-30: rgb(35 74 57 / 30%);
    --rain: #2563eb;
  }
  @page { margin: 14mm 12mm; }
  * { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  body { margin: 0; font-family: Figtree, system-ui, sans-serif; color: var(--ink); font-size: 10pt; line-height: 1.4; }
  h1, h2 { font-family: "Bricolage Grotesque", system-ui, sans-serif; font-weight: 700; margin: 0; }
  p { margin: 0; }
  .mono { font-family: "Space Mono", ui-monospace, monospace; }

  .overview { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 18px 20px;
    margin-bottom: 20px; }
  .eyebrow { display: inline-block; font-size: 8pt; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em;
    color: var(--accent); background: var(--accent-10); border: 1px solid var(--accent-20); border-radius: 6px;
    padding: 3px 9px; }
  .overview h1 { font-size: 22pt; margin-top: 8px; }
  .overview .sub { color: var(--muted); margin-top: 2px; }
  .tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 14px; }
  .tile { background: rgb(225 221 200 / 60%); border: 1px solid rgb(205 201 179 / 80%); border-radius: 12px;
    padding: 8px 12px; text-align: center; }
  .tile .num { font-size: 14pt; font-weight: 700; }
  .tile .lbl { font-size: 7.5pt; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }
  .facts-row { display: flex; flex-wrap: wrap; gap: 6px 20px; margin-top: 12px; }
  .fact .lbl { font-size: 7.5pt; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }
  .fact .val { font-weight: 600; }

  .day + .day { break-before: page; }
  .day-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px;
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
    margin-bottom: 14px; break-inside: avoid; }
  .day-title { display: flex; gap: 12px; align-items: flex-start; }
  .badge { width: 40px; height: 40px; border-radius: 12px; background: var(--accent-15); border: 1px solid var(--accent-30);
    color: var(--accent); font-family: "Bricolage Grotesque", system-ui, sans-serif; font-weight: 700; font-size: 13pt;
    display: flex; align-items: center; justify-content: center; flex-shrink: 0; }
  .title-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .title-row h2 { font-size: 15pt; }
  .date-pill { font-size: 8.5pt; padding: 2px 9px; border-radius: 999px; background: var(--surface-muted);
    border: 1px solid var(--border); color: var(--muted); font-weight: 500; }
  .day-stats { font-size: 8.5pt; color: var(--muted); margin-top: 4px; }

  .day-weather { min-width: 190px; border: 1px solid var(--border); background: rgb(225 221 200 / 40%);
    border-radius: 10px; padding: 8px 12px; }
  .day-weather.muted { color: var(--muted); font-size: 8.5pt; min-width: 0; }
  .wx-main { display: flex; align-items: center; gap: 8px; }
  .wx-icon { font-size: 18pt; line-height: 1; }
  .wx-temps strong { font-size: 13pt; }
  .wx-temps span { color: var(--muted); }
  .wx-cond { font-size: 8.5pt; color: var(--muted); }
  .wx-meta { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 8pt; color: var(--muted); margin-top: 4px; }
  .rain { color: var(--rain); }
  .hist { background: var(--accent-10); color: var(--accent); border-radius: 4px; padding: 0 5px; font-weight: 600; }

  .timeline { position: relative; padding-left: 34px; }
  .timeline::before { content: ""; position: absolute; left: 13px; top: 10px; bottom: 10px; width: 2px;
    background: rgb(205 201 179 / 80%); }
  .entry { position: relative; margin-bottom: 10px; break-inside: avoid; }
  .dot { position: absolute; left: -31px; top: 12px; width: 20px; height: 20px; border-radius: 999px; font-size: 8pt;
    display: flex; align-items: center; justify-content: center; }
  .dot-activity { background: var(--panel); border: 2px solid var(--accent); color: var(--accent); font-weight: 700; }
  .dot-meal { background: var(--accent); color: #fff; box-shadow: 0 0 0 3px #fff; }
  .dot-transit { top: 2px; background: var(--surface-muted); border: 1px solid var(--border); }
  .card { border-radius: 12px; padding: 10px 14px; }
  .card-activity { background: var(--panel); border: 1px solid var(--border); }
  .card-meal { background: var(--accent-5); border: 1px solid var(--accent-30); }
  .card-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;
    padding-bottom: 6px; margin-bottom: 6px; }
  .card-meal .card-head { border-bottom: 1px solid var(--accent-20); }
  .card-activity .card-head { border-bottom: 1px solid var(--border); }
  .head-left { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .chip { font-size: 7.5pt; font-weight: 600; text-transform: uppercase; padding: 1px 6px; border-radius: 4px;
    background: var(--surface-muted); color: var(--muted); }
  .meal-badge { font-size: 7.5pt; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; padding: 2px 7px;
    border-radius: 6px; background: var(--accent); color: #fff; }
  .meal-label { font-size: 8.5pt; font-weight: 600; color: var(--accent); }
  .must { font-size: 7.5pt; font-weight: 700; color: #b95a2b; }
  .time-pill { font-family: "Space Mono", ui-monospace, monospace; font-size: 8pt; color: var(--muted);
    background: #fff; border: 1px solid rgb(205 201 179 / 60%); border-radius: 6px; padding: 2px 8px; white-space: nowrap; }
  .wx-pill { font-size: 8pt; color: var(--muted); background: #fff; border: 1px solid rgb(205 201 179 / 70%);
    border-radius: 999px; padding: 1px 8px; white-space: nowrap; }
  .name-row { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; }
  .name { font-weight: 700; font-size: 11pt; }
  .rating { color: var(--accent); font-weight: 500; font-size: 9pt; white-space: nowrap; }
  .summary-line { color: var(--ink); font-size: 9pt; margin-top: 2px; }
  .facts { color: var(--muted); font-size: 8.5pt; margin-top: 2px; }
  .wx-row { margin-top: 6px; }
  .transit { position: relative; margin: 4px 0 10px; break-inside: avoid; }
  .transit-pill { display: inline-flex; gap: 8px; align-items: center; font-size: 8.5pt; padding: 4px 10px;
    border-radius: 8px; border: 1px dashed var(--border); background: rgb(225 221 200 / 50%); color: var(--muted); }
  .transit-pill strong { color: var(--ink); }
  footer { margin-top: 18px; color: var(--muted); font-size: 8pt; text-align: center; }
`;

/**
 * The printable itinerary, styled like the calendar page: a trip overview, then each day on its own page
 * with the day's weather and its activities, meals and travel in order, each with the weather at that time.
 */
export function buildTripPdfHtml(data: TripExportData): string {
  const unit = data.tempUnit ?? "F";
  const plannedDays = data.days.filter((day) => day.activities.length > 0);

  let totalActivities = 0;
  let totalMeals = 0;
  let totalTravel = 0;

  const days = plannedDays
    .map((day, dayIndex) => {
      const activities = [...day.activities].sort(
        (a, b) => (parseMinutes(a.startTime) ?? 0) - (parseMinutes(b.startTime) ?? 0)
      );
      const meals = activities.filter((a) => a.isMeal).length;
      const travel = activities.slice(1).reduce((sum, a) => sum + (a.travelMinutesFromPrevious ?? 0), 0);
      totalActivities += activities.length - meals;
      totalMeals += meals;
      totalTravel += travel;

      const entries = activities
        .map((activity, index) => {
          const time = `${iconSvg("clock", { size: 12 })} ${escapeHtml(formatTimeRange(activity.startTime, activity.endTime))}`;
          const weather = activityWeatherPill(activity, day, unit);
          const minutes = activity.travelMinutesFromPrevious ?? 0;
          let transit = "";
          if (index > 0 && minutes > 0) {
            const prev = activities[index - 1];
            const mode = travelMode(prev, activity, minutes);
            transit = `
              <div class="transit">
                <span class="dot dot-transit">${iconSvg(mode === "walk" ? "footprints" : "car", { size: 11 })}</span>
                <span class="transit-pill">
                  <strong>${formatDuration(minutes)} ${mode}</strong>
                  <span>between ${escapeHtml(prev.name)} and ${escapeHtml(activity.name)}</span>
                </span>
              </div>`;
          }

          if (activity.isMeal) {
            const start = parseMinutes(activity.startTime);
            const end = parseMinutes(activity.endTime);
            const length = start !== null && end !== null && end > start ? ` • ${formatDuration(end - start)}` : "";
            return `${transit}
              <div class="entry">
                <span class="dot dot-meal">${iconSvg("utensils", { size: 11 })}</span>
                <div class="card card-meal">
                  <div class="card-head">
                    <div class="head-left">
                      <span class="meal-badge">${mealTypeFromTime(activity.startTime)}</span>
                      <span class="meal-label">Meal Break${length}</span>
                    </div>
                    <span class="time-pill">${time}</span>
                  </div>
                  <div class="name-row">
                    <span class="name">${escapeHtml(activity.name)}</span>
                    ${activity.rating ? `<span class="rating">★ ${activity.rating.toFixed(1)}</span>` : ""}
                  </div>
                  ${entryDetails(activity)}
                  ${weather ? `<div class="wx-row">${weather}</div>` : ""}
                </div>
              </div>`;
          }

          const stopNumber = activities.slice(0, index + 1).filter((a) => !a.isMeal).length;
          return `${transit}
            <div class="entry">
              <span class="dot dot-activity">${stopNumber}</span>
              <div class="card card-activity">
                <div class="card-head">
                  <div class="head-left">
                    <span class="chip">${escapeHtml(activity.category || "Activity")}</span>
                    ${activity.mustVisit ? `<span class="must">★ Must visit</span>` : ""}
                  </div>
                  <span class="time-pill">${time}</span>
                </div>
                <div class="name-row">
                  <span class="name">${escapeHtml(activity.name)}</span>
                  ${activity.rating ? `<span class="rating">★ ${activity.rating.toFixed(1)}</span>` : ""}
                </div>
                ${entryDetails(activity)}
                ${weather ? `<div class="wx-row">${weather}</div>` : ""}
              </div>
            </div>`;
        })
        .join("");

      return `
        <section class="day">
          <div class="day-head">
            <div class="day-title">
              <div class="badge">D${dayIndex + 1}</div>
              <div>
                <div class="title-row">
                  <h2>${escapeHtml(day.stopName || `Day ${dayIndex + 1}`)}</h2>
                  <span class="date-pill">${escapeHtml(formatPlanDate(day.date) ?? day.date)}</span>
                </div>
                <p class="day-stats">
                  ${iconSvg("map-pin", { size: 13 })} ${activities.length - meals} Planned Stops &nbsp;•&nbsp;
                  ${iconSvg("utensils", { size: 13 })} ${meals} Meal Breaks
                  &nbsp;•&nbsp; ${iconSvg("car", { size: 13 })} ${formatDuration(travel)} Travel Time
                </p>
              </div>
            </div>
            ${dayWeatherHtml(day.weather, unit)}
          </div>
          <div class="timeline">${entries}</div>
        </section>`;
    })
    .join("");

  const facts: [string, string][] = [
    ["Budget", data.budgetUsd != null ? formatUsd(data.budgetUsd) : "No budget set"],
    ["Pace", data.pace ? capitalize(data.pace) : "—"],
  ];
  if (data.estimatedCostUsd != null) {
    facts.push(["Estimated cost", `${formatUsd(data.estimatedCostUsd)} per traveler`]);
  }
  const subtitle = [formatDateRange(data.startDate, data.endDate), data.destination].filter(Boolean).join(" · ");

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>${escapeHtml(data.name)}</title>
<link rel="stylesheet" href="${PDF_FONTS}">
<style>${PDF_STYLES}</style>
</head>
<body>
  <header class="overview">
    <span class="eyebrow">Trip Itinerary · ${plannedDays.length} Day${plannedDays.length === 1 ? "" : "s"}</span>
    <h1>${escapeHtml(data.name)}</h1>
    ${subtitle ? `<p class="sub">${escapeHtml(subtitle)}</p>` : ""}
    <div class="tiles">
      <div class="tile"><div class="num">${totalActivities}</div><div class="lbl">Activities</div></div>
      <div class="tile"><div class="num">${totalMeals}</div><div class="lbl">Meal Breaks</div></div>
      <div class="tile"><div class="num">${formatDuration(totalTravel)}</div><div class="lbl">Travel Time</div></div>
    </div>
    <div class="facts-row">
      ${facts
        .map(([label, value]) => `<div class="fact"><div class="lbl">${label}</div><div class="val">${escapeHtml(value)}</div></div>`)
        .join("")}
    </div>
  </header>
  ${days}
  <footer>Planned with Waypoint</footer>
</body>
</html>`;
}

/**
 * Opens the browser's print dialog on the itinerary, where "Save as PDF" saves it. Printed from a hidden
 * iframe so popup blockers don't get in the way and the trip page itself is left as it is.
 */
export function printTripPdf(data: TripExportData): Promise<void> {
  return new Promise((resolve, reject) => {
    const iframe = document.createElement("iframe");
    iframe.setAttribute("aria-hidden", "true");
    iframe.style.position = "fixed";
    iframe.style.width = "0";
    iframe.style.height = "0";
    iframe.style.border = "0";
    iframe.style.visibility = "hidden";

    iframe.onload = async () => {
      const win = iframe.contentWindow;
      if (!win) {
        iframe.remove();
        reject(new Error("Couldn't open the print dialog."));
        return;
      }
      // Removing the frame while the dialog is open would cancel the print.
      const cleanup = () => setTimeout(() => iframe.remove(), 0);
      win.addEventListener("afterprint", cleanup, { once: true });
      setTimeout(() => iframe.isConnected && iframe.remove(), 5 * 60 * 1000);
      // Wait for Waypoint's fonts, but not for long: offline, the print falls back to system fonts.
      await Promise.race([win.document.fonts.ready, new Promise((done) => setTimeout(done, 3000))]);
      win.focus();
      win.print();
      resolve();
    };

    iframe.srcdoc = buildTripPdfHtml(data);
    document.body.appendChild(iframe);
  });
}

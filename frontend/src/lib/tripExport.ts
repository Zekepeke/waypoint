/**
 * Export a trip's plan: an .ics calendar file (Apple Calendar, Google Calendar, Outlook) or a printable PDF.
 * Both are built in the browser from the plan the page already holds; nothing goes through the backend.
 */
import type { BudgetSummary, PlanActivity, PlanDay, TripResponse } from "./api";
import type { TripExportFormat } from "@/components/planning/TripExportOptions";
import { formatPlanDate, formatTimeRange } from "./tripAdapter";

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
  days: PlanDay[];
}

export function exportDataFromTrip(
  trip: TripResponse,
  days: PlanDay[],
  budget?: BudgetSummary | null,
  name: string = trip.name
): TripExportData {
  return {
    tripId: trip.id,
    name: name || "Trip",
    startDate: trip.startDate,
    endDate: trip.endDate,
    destination: trip.destinationSummary,
    budgetUsd: trip.preferences?.budget ?? budget?.budgetUsd ?? null,
    estimatedCostUsd: budget?.totalUsd ?? null,
    pace: trip.preferences?.pace ?? null,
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

const PDF_STYLES = `
  @page { margin: 16mm 14mm; }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
    color: #1c1917; font-size: 11pt; line-height: 1.4; }
  h1 { font-size: 22pt; margin: 0 0 4pt; }
  .summary { border: 1px solid #d6d3d1; border-radius: 8pt; padding: 12pt 14pt; margin-bottom: 18pt; }
  .summary-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8pt 18pt; margin-top: 10pt; }
  .label { font-size: 8pt; text-transform: uppercase; letter-spacing: 0.06em; color: #78716c; }
  .value { font-weight: 600; }
  .day + .day { break-before: page; }
  .day h2 { font-size: 15pt; margin: 0 0 2pt; }
  .day .stop { color: #78716c; margin: 0 0 10pt; }
  .item { display: grid; grid-template-columns: 34mm 1fr; gap: 10pt; padding: 7pt 0;
    border-top: 1px solid #e7e5e4; break-inside: avoid; }
  .time { font-weight: 600; white-space: nowrap; }
  .name { font-weight: 600; }
  .details { color: #57534e; font-size: 9.5pt; }
  .travel { color: #a8a29e; font-size: 9pt; padding: 2pt 0 2pt 44mm; }
  footer { margin-top: 18pt; color: #a8a29e; font-size: 8pt; }
`;

/** The printable itinerary: a trip summary, then each day's schedule in order, one day per page. */
export function buildTripPdfHtml(data: TripExportData): string {
  const summaryFields: [string, string][] = [
    ["Dates", formatDateRange(data.startDate, data.endDate) || "—"],
    ["Destination", data.destination || "—"],
    ["Budget", data.budgetUsd != null ? formatUsd(data.budgetUsd) : "No budget set"],
    ["Pace", data.pace ? capitalize(data.pace) : "—"],
  ];
  if (data.estimatedCostUsd != null) {
    summaryFields.push(["Estimated cost", `${formatUsd(data.estimatedCostUsd)} per traveler`]);
  }

  const days = data.days
    .filter((day) => day.activities.length > 0)
    .map((day, dayNumber) => {
      const activities = [...day.activities].sort(
        (a, b) => (parseMinutes(a.startTime) ?? 0) - (parseMinutes(b.startTime) ?? 0)
      );
      const items = activities
        .map((activity, index) => {
          const details = [
            activity.isMeal ? "Meal" : activity.category,
            activity.address,
            activity.estimatedCostUsd != null ? formatUsd(activity.estimatedCostUsd) : null,
          ].filter((part): part is string => Boolean(part));
          const travel =
            index > 0 && activity.travelMinutesFromPrevious
              ? `<div class="travel">${activity.travelMinutesFromPrevious} min travel</div>`
              : "";
          return `${travel}
            <div class="item${activity.isMeal ? " meal" : ""}">
              <div class="time">${escapeHtml(formatTimeRange(activity.startTime, activity.endTime))}</div>
              <div>
                <div class="name">${escapeHtml(activity.name)}</div>
                ${details.length ? `<div class="details">${escapeHtml(details.join(" · "))}</div>` : ""}
                ${activity.summary ? `<div class="details">${escapeHtml(activity.summary)}</div>` : ""}
              </div>
            </div>`;
        })
        .join("");
      return `
        <section class="day">
          <h2>Day ${dayNumber + 1} · ${escapeHtml(formatPlanDate(day.date) ?? day.date)}</h2>
          ${day.stopName ? `<p class="stop">${escapeHtml(day.stopName)}</p>` : ""}
          ${items}
        </section>`;
    })
    .join("");

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>${escapeHtml(data.name)}</title>
<style>${PDF_STYLES}</style>
</head>
<body>
  <header class="summary">
    <h1>${escapeHtml(data.name)}</h1>
    <div class="summary-grid">
      ${summaryFields
        .map(([label, value]) => `<div><div class="label">${label}</div><div class="value">${escapeHtml(value)}</div></div>`)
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

    iframe.onload = () => {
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
      win.focus();
      win.print();
      resolve();
    };

    iframe.srcdoc = buildTripPdfHtml(data);
    document.body.appendChild(iframe);
  });
}

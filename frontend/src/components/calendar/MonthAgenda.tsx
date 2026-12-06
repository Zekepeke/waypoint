"use client";

import Icon from "@/components/Icon";
import { LogisticsChips } from "@/components/calendar/TripLogistics";
import type { CalendarLogisticsItem } from "@/lib/calendarLogistics";

/** What the agenda reads of a calendar item (the calendar page's CalendarTimelineItem fits). */
export interface AgendaItem {
  id: string;
  type: "activity" | "meal" | "transit";
  name?: string;
  startTime?: string;
}

/** What the agenda reads of a trip day (the calendar page's CalendarDayData fits). */
export interface AgendaDay {
  dayNumber: number;
  dateStr: string;
  stopName: string;
  items: AgendaItem[];
}

export interface MonthAgendaProps {
  /** The trip's days that fall in the month shown, in order. */
  days: AgendaDay[];
  /** The day the calendar has selected, outlined as in the grid. */
  selectedDayNumber: number | null;
  logisticsOn: (dateStr: string) => CalendarLogisticsItem[];
  formatTime: (time?: string | null) => string;
  onOpenDay: (dayNumber: number) => void;
  onOpenItem: (itemId: string) => void;
  className?: string;
}

function dateParts(dateStr: string): { weekday: string; day: string } {
  const [y, m, d] = dateStr.split("-").map(Number);
  const date = new Date(y, (m ?? 1) - 1, d ?? 1);
  return { weekday: date.toLocaleDateString("en-US", { weekday: "short" }), day: String(date.getDate()) };
}

/**
 * The month as a list on phones, where seven columns leave each day too narrow to read: one card per trip day in
 * the month, with its flights and stays and every activity and meal, each opening as it does from the grid.
 */
export default function MonthAgenda({
  days,
  selectedDayNumber,
  logisticsOn,
  formatTime,
  onOpenDay,
  onOpenItem,
  className = "",
}: MonthAgendaProps) {
  if (days.length === 0) {
    return (
      <p className={`wp-trip-surface p-4 text-sm text-muted ${className}`}>
        The trip has no days this month. Jump to the trip to see them.
      </p>
    );
  }
  return (
    <ol className={`flex flex-col gap-3 ${className}`} aria-label="Trip days this month">
      {days.map((day) => {
        const { weekday, day: dayOfMonth } = dateParts(day.dateStr);
        const visits = day.items.filter((item) => item.type !== "transit");
        const selected = day.dayNumber === selectedDayNumber;
        return (
          <li
            key={day.dateStr}
            className={`wp-trip-surface overflow-hidden ${selected ? "ring-2 ring-inset ring-amber/70" : ""}`}
          >
            <div className="flex items-center gap-3 border-b border-border/60 p-3">
              <span className="flex w-11 shrink-0 flex-col items-center leading-none" aria-hidden="true">
                <span className="font-mono text-[11px] font-bold uppercase text-muted">{weekday}</span>
                <span className="mt-1 flex h-8 w-8 items-center justify-center rounded-full bg-amber text-sm font-bold text-white">
                  {dayOfMonth}
                </span>
              </span>
              <div className="min-w-0 flex-1">
                <p className="font-display text-base font-semibold text-ink">Day {day.dayNumber}</p>
                <p className="truncate text-xs text-muted">
                  <Icon name="map-pin" size={13} className="mr-1" />
                  {day.stopName}
                </p>
              </div>
              <button
                type="button"
                className="wp-button wp-button--secondary wp-button--sm shrink-0"
                onClick={() => onOpenDay(day.dayNumber)}
                aria-label={`Open Day ${day.dayNumber}, ${weekday} ${dayOfMonth}`}
              >
                Open day
              </button>
            </div>
            <div className="flex flex-col gap-2 p-3">
              <LogisticsChips items={logisticsOn(day.dateStr)} compact />
              {visits.length === 0 ? (
                <p className="text-xs text-muted">Nothing planned.</p>
              ) : (
                <ul className="flex flex-col">
                  {visits.map((item) => (
                    <li key={item.id}>
                      <button
                        type="button"
                        onClick={() => onOpenItem(item.id)}
                        className="flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-lg border-0 bg-transparent px-1 text-left hover:bg-surface-muted/60"
                      >
                        <span className="w-16 shrink-0 font-mono text-[11px] text-muted">{formatTime(item.startTime)}</span>
                        <span
                          className={`min-w-0 flex-1 truncate text-sm ${item.type === "meal" ? "text-amber" : "text-ink"}`}
                        >
                          {item.type === "meal" ? <Icon name="utensils" size={13} className="mr-1" /> : null}
                          {item.name}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

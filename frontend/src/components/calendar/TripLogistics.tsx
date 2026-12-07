"use client";

import React from "react";
import Icon from "@/components/Icon";
import type { CalendarLogisticsItem, LogisticsKind } from "@/lib/calendarLogistics";
import type { IconName } from "@/lib/icons";

const ICON: Record<LogisticsKind, IconName> = {
  flight: "plane",
  drive: "car",
  checkin: "hotel",
  night: "bed",
  checkout: "luggage",
};

const LABEL: Record<LogisticsKind, string> = {
  flight: "Flight",
  drive: "Drive",
  checkin: "Check in",
  night: "Overnight",
  checkout: "Check out",
};

function formatTime(time?: string | null): string {
  if (!time) return "";
  const [h, m] = time.split(":").map((p) => parseInt(p, 10));
  if (Number.isNaN(h)) return time;
  return `${h % 12 || 12}:${String(m || 0).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`;
}

function timeRange(item: CalendarLogisticsItem): string {
  if (item.time && item.endTime) return `${formatTime(item.time)} – ${formatTime(item.endTime)}`;
  return formatTime(item.time);
}

function tone(kind: LogisticsKind): string {
  if (kind === "flight") return "border-amber/30 bg-amber/5";
  if (kind === "drive") return "border-sky-500/30 bg-sky-500/5";
  return "border-violet-500/30 bg-violet-500/5";
}

/** The day view: each flight, drive or hotel as its own entry on the day's timeline. */
export function LogisticsTimeline({ items }: { items: CalendarLogisticsItem[] }) {
  if (items.length === 0) return null;
  return (
    <>
      {items.map((item) => {
        const range = timeRange(item);
        return (
          <div key={item.id} className="relative pl-8 sm:pl-10" data-logistics={item.kind}>
            <div className="absolute left-[2px] sm:left-[6px] top-3 w-5 h-5 rounded-full bg-panel border border-border flex items-center justify-center text-[10px] shadow-xs ring-4 ring-panel">
              <Icon name={ICON[item.kind]} size={11} className="text-ink" />
            </div>
            <div className={`rounded-xl border p-3 ${tone(item.kind)}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="px-2 py-0.5 rounded-md bg-panel border border-border text-[10px] font-bold uppercase tracking-wide text-muted">
                    {LABEL[item.kind]}
                  </span>
                  <span className="text-sm font-semibold text-ink truncate">{item.title}</span>
                </div>
                <span className="text-xs font-semibold text-ink tabular-nums">
                  {range}
                  {range && item.durationText ? " · " : ""}
                  {item.durationText}
                </span>
              </div>
              {(item.detail || item.priceUsd) && (
                <p className="mt-1 text-xs text-muted">
                  {item.detail}
                  {item.detail && item.priceUsd ? " · " : ""}
                  {item.priceUsd
                    ? `${item.priceEstimated ? "Est. " : ""}$${Math.round(item.priceUsd).toLocaleString("en-US")}`
                    : ""}
                </p>
              )}
            </div>
          </div>
        );
      })}
    </>
  );
}

/** The full-trip and month views: a short line per flight, drive or hotel. */
export function LogisticsChips({
  items,
  compact = false,
  max,
}: {
  items: CalendarLogisticsItem[];
  compact?: boolean;
  max?: number;
}) {
  if (items.length === 0) return null;
  const shown = max != null ? items.slice(0, max) : items;
  return (
    <div className={compact ? "space-y-0.5" : "space-y-1.5"}>
      {shown.map((item) => {
        const time = formatTime(item.time);
        return (
          <div
            key={item.id}
            title={[item.title, item.detail, item.durationText].filter(Boolean).join(" · ")}
            className={`rounded-md border ${tone(item.kind)} ${
              compact ? "px-1.5 py-0.5 text-[10px] truncate" : "px-2.5 py-1.5 text-[11px]"
            } text-ink`}
          >
            <Icon name={ICON[item.kind]} size={11} className="mr-1" />
            {!compact && time && <span className="font-semibold tabular-nums">{time} </span>}
            <span className={compact ? "" : "font-medium"}>{item.title}</span>
            {!compact && item.durationText && <span className="text-muted"> · {item.durationText}</span>}
          </div>
        );
      })}
      {max != null && items.length > max && (
        <div className="text-[10px] text-muted">+{items.length - max} more travel &amp; stays</div>
      )}
    </div>
  );
}

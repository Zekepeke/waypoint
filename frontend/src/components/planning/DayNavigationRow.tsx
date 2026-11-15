"use client";

import Icon from "@/components/Icon";
import React, { useRef, useEffect } from "react";

export interface DayNavItem {
  dayNumber: number;
  dayTitle: string;
  displayDate?: string;
  totalStops: number;
  hotelName?: string;
  hotelNightPrice?: number;
}

export interface DayNavigationRowProps {
  dayItems: DayNavItem[];
  selectedDay: number | null;
  onSelectDay: (dayNumber: number | null) => void;
  className?: string;
}

export default function DayNavigationRow({
  dayItems,
  selectedDay,
  onSelectDay,
  className = "",
}: DayNavigationRowProps) {
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);

  // Auto-scroll selected button into view
  useEffect(() => {
    if (!scrollContainerRef.current) return;
    const activeEl = scrollContainerRef.current.querySelector<HTMLElement>("[data-active='true']");
    if (activeEl) {
      activeEl.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
    }
  }, [selectedDay]);

  const handlePrev = () => {
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollBy({ left: -140, behavior: "smooth" });
    }
    if (selectedDay !== null) {
      const idx = dayItems.findIndex((d) => d.dayNumber === selectedDay);
      if (idx > 0) {
        onSelectDay(dayItems[idx - 1].dayNumber);
      } else {
        onSelectDay(null); // Return to All Days
      }
    }
  };

  const handleNext = () => {
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollBy({ left: 140, behavior: "smooth" });
    }
    if (selectedDay === null) {
      if (dayItems.length > 0) {
        onSelectDay(dayItems[0].dayNumber);
      }
    } else {
      const idx = dayItems.findIndex((d) => d.dayNumber === selectedDay);
      if (idx >= 0 && idx < dayItems.length - 1) {
        onSelectDay(dayItems[idx + 1].dayNumber);
      }
    }
  };

  const isAtFirst = selectedDay === null;
  const isAtLast = selectedDay !== null && dayItems.length > 0 && selectedDay === dayItems[dayItems.length - 1].dayNumber;

  if (dayItems.length === 0) {
    return null;
  }

  return (
    <nav
      aria-label="Trip calendar dates by day"
      className={`shrink-0 border-b border-border bg-panel px-2 py-2 flex items-center gap-1 z-10 select-none ${className}`}
    >
      {/* Left Chevron Navigation Arrow */}
      <button
        type="button"
        onClick={handlePrev}
        disabled={isAtFirst}
        className="h-8 w-8 rounded-lg flex items-center justify-center text-muted hover:text-ink hover:bg-surface border border-transparent hover:border-border transition-colors cursor-pointer shrink-0 disabled:opacity-30 disabled:cursor-not-allowed"
        aria-label="Previous day"
      >
        <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M10 12L6 8L10 4" />
        </svg>
      </button>

      {/* Horizontal Scrollable Calendar Date Pills */}
      <div
        ref={scrollContainerRef}
        className="flex-1 min-w-0 flex items-center gap-1.5 overflow-x-auto [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden scroll-smooth py-0.5 px-0.5"
      >
        {/* "All Days" Pill */}
        <button
          type="button"
          onClick={() => onSelectDay(null)}
          data-active={selectedDay === null}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold shrink-0 transition-all cursor-pointer whitespace-nowrap flex flex-col items-center justify-center min-w-[64px] ${
            selectedDay === null
              ? "bg-amber text-white shadow-xs font-bold"
              : "bg-surface text-muted hover:text-ink hover:bg-surface-muted border border-border/60"
          }`}
        >
          <span>All Days</span>
          <span className={`text-[10px] font-normal leading-none mt-0.5 ${selectedDay === null ? "text-white/85" : "text-muted"}`}>
            Full route
          </span>
        </button>

        {/* Individual Day Calendar Date Pills */}
        {dayItems.map((item) => {
          const isActive = selectedDay === item.dayNumber;
          return (
            <button
              key={item.dayNumber}
              type="button"
              onClick={() => onSelectDay(item.dayNumber)}
              data-active={isActive}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold shrink-0 transition-all cursor-pointer whitespace-nowrap flex flex-col items-center justify-center min-w-[68px] ${
                isActive
                  ? "bg-amber text-white shadow-xs font-bold"
                  : "bg-surface text-muted hover:text-ink hover:bg-surface-muted border border-border/60"
              }`}
            >
              <span>Day {item.dayNumber}</span>
              {item.displayDate && (
                <span className={`text-[10px] font-normal leading-none mt-0.5 ${isActive ? "text-white/85" : "text-muted"}`}>
                  {item.displayDate}
                </span>
              )}
              {item.hotelName && (
                <span
                  title={item.hotelName}
                  className={`text-[9px] font-medium leading-none mt-1 flex items-center gap-0.5 max-w-[84px] truncate ${
                    isActive ? "text-white/90" : "text-amber"
                  }`}
                >
                  <Icon name="bed" size={9} />
                  <span className="truncate">{item.hotelName}</span>
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Right Chevron Navigation Arrow */}
      <button
        type="button"
        onClick={handleNext}
        disabled={isAtLast}
        className="h-8 w-8 rounded-lg flex items-center justify-center text-muted hover:text-ink hover:bg-surface border border-transparent hover:border-border transition-colors cursor-pointer shrink-0 disabled:opacity-30 disabled:cursor-not-allowed"
        aria-label="Next day"
      >
        <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M6 4L10 8L6 12" />
        </svg>
      </button>
    </nav>
  );
}

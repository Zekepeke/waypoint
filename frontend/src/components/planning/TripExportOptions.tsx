"use client";

import { useState, type ReactNode } from "react";

export type TripExportFormat = "ics" | "pdf";

export interface TripExportOptionsProps {
  /** Runs the export (see lib/tripExport.ts). Left out while the trip hasn't loaded: the options then show as unavailable. */
  onExport?: (format: TripExportFormat) => void | Promise<void>;
}

interface ExportOption {
  format: TripExportFormat;
  title: string;
  description: string;
  icon: ReactNode;
}

const OPTIONS: ExportOption[] = [
  {
    format: "ics",
    title: "Calendar file (.ics)",
    description: "Apple Calendar, Google Calendar, Outlook, and more",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="4" width="18" height="18" rx="2" />
        <path d="M16 2v4M8 2v4M3 10h18" />
        <path d="M12 14v4M10 16l2 2 2-2" />
      </svg>
    ),
  },
  {
    format: "pdf",
    title: "PDF itinerary",
    description: "Trip summary and each day's schedule, one day per page",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
        <path d="M14 2v6h6M8 13h8M8 17h5" />
      </svg>
    ),
  },
];

export default function TripExportOptions({ onExport }: TripExportOptionsProps) {
  const [busyFormat, setBusyFormat] = useState<TripExportFormat | null>(null);
  const [doneFormat, setDoneFormat] = useState<TripExportFormat | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleExport(format: TripExportFormat) {
    if (!onExport) return;
    setError(null);
    setDoneFormat(null);
    setBusyFormat(format);
    try {
      await onExport(format);
      setDoneFormat(format);
    } catch (err: unknown) {
      console.error("Failed to export trip:", err);
      setError(err instanceof Error ? err.message : "Couldn't export this trip. Please try again.");
    } finally {
      setBusyFormat(null);
    }
  }

  return (
    <div className="space-y-2 pt-2 border-t border-border">
      <div className="flex items-center justify-between">
        <label className="text-xs font-semibold text-ink uppercase tracking-wider">
          Export Itinerary
        </label>
        <span className="text-[11px] text-muted">
          {onExport ? "All activities and meals" : "Coming soon"}
        </span>
      </div>

      <div className="grid gap-2">
        {OPTIONS.map((option) => {
          const isBusy = busyFormat === option.format;
          const isDone = doneFormat === option.format;

          return (
            <button
              key={option.format}
              type="button"
              disabled={!onExport || busyFormat !== null}
              onClick={() => handleExport(option.format)}
              title={onExport ? undefined : "Export isn't available yet"}
              className="w-full flex items-center gap-3 p-2.5 rounded-xl border border-border bg-surface-muted/30 hover:bg-surface-muted/70 hover:border-amber/50 text-left transition-colors cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-surface-muted/30 disabled:hover:border-border"
            >
              <span className="w-8 h-8 rounded-lg bg-amber/15 text-amber flex items-center justify-center shrink-0">
                {option.icon}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-xs font-semibold text-ink">{option.title}</span>
                <span className="block text-[11px] text-muted truncate">{option.description}</span>
              </span>
              <span className="shrink-0 text-xs text-muted">
                {isBusy ? (
                  <span className="inline-block w-3 h-3 border-2 border-amber border-t-transparent rounded-full animate-spin" />
                ) : isDone ? (
                  <span className="text-emerald-700 font-semibold">✓</span>
                ) : (
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M12 3v12M7 10l5 5 5-5M5 21h14" />
                  </svg>
                )}
              </span>
            </button>
          );
        })}
      </div>

      {doneFormat === "ics" && (
        <p className="p-3 text-[11px] leading-relaxed bg-surface-muted/40 border border-border rounded-xl text-muted">
          Open the file to add your trip to Apple Calendar or Outlook. For Google Calendar, open <span className="font-semibold text-ink">Settings → Import &amp; export</span>,
          choose the downloaded .ics file, and pick the calendar to add your trip to.
        </p>
      )}

      {error && (
        <p className="text-xs text-rose-600 py-1">{error}</p>
      )}
    </div>
  );
}

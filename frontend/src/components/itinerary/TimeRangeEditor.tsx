"use client";

import { useState } from "react";

export interface TimeRangeEditorProps {
  /** "HH:MM" */
  start: string;
  end: string;
  error?: string | null;
  onSave: (start: string, end: string) => void;
  onCancel: () => void;
}

/** Set a visit's own start and end times. Later visits that would overlap are pushed back by the caller. */
export default function TimeRangeEditor({ start, end, error, onSave, onCancel }: TimeRangeEditorProps) {
  const [from, setFrom] = useState(start);
  const [to, setTo] = useState(end);
  const valid = /^\d{2}:\d{2}$/.test(from) && /^\d{2}:\d{2}$/.test(to) && to > from;

  return (
    <form
      className="flex items-center gap-1.5 flex-wrap"
      onClick={(event) => event.stopPropagation()}
      onSubmit={(event) => {
        event.preventDefault();
        if (valid) onSave(from, to);
      }}
      onKeyDown={(event) => event.key === "Escape" && onCancel()}
    >
      <input
        type="time"
        value={from}
        autoFocus
        step={300}
        onChange={(e) => setFrom(e.target.value)}
        aria-label="Start time"
        className="rounded-md border border-border bg-surface px-1.5 py-0.5 text-[11px] text-ink focus:outline-none focus:border-amber"
      />
      <span className="text-[11px] text-muted">to</span>
      <input
        type="time"
        value={to}
        step={300}
        onChange={(e) => setTo(e.target.value)}
        aria-label="End time"
        aria-invalid={!valid || Boolean(error)}
        className={`rounded-md border bg-surface px-1.5 py-0.5 text-[11px] text-ink focus:outline-none ${
          valid && !error ? "border-border focus:border-amber" : "border-red-500"
        }`}
      />
      <button
        type="submit"
        disabled={!valid}
        className="rounded-md bg-amber text-white px-2 py-0.5 text-[11px] font-semibold border-0 cursor-pointer disabled:opacity-50"
      >
        Save
      </button>
      <button
        type="button"
        onClick={onCancel}
        className="rounded-md bg-transparent text-muted px-1.5 py-0.5 text-[11px] font-semibold border-0 cursor-pointer hover:text-ink"
      >
        Cancel
      </button>
      {!valid && (
        <span className="basis-full mt-1 rounded-md border border-red-300 bg-red-50 px-2 py-1 text-[11px] font-medium text-red-700">
          The end time must be after the start time.
        </span>
      )}
      {valid && error && (
        <span
          role="alert"
          className="basis-full mt-1 rounded-md border border-red-300 bg-red-50 px-2 py-1 text-[11px] font-medium text-red-700 leading-snug"
        >
          {error}
        </span>
      )}
    </form>
  );
}


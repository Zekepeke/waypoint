"use client";

import React from "react";
import { Button } from "@/components/ui";
import type { AssistantProposalLine } from "@/lib/assistant";
import { clock12, reasonText } from "@/lib/dayReasons";

/** "2026-11-07" as "Saturday" (a calendar date: no time zone may move it). */
export function weekday(iso: string | null | undefined): string | null {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", { weekday: "long", timeZone: "UTC" });
}

function dayName(line: AssistantProposalLine): string {
  const name = weekday(line.onDate);
  if (name && line.dayNumber) return `${name}, day ${line.dayNumber}`;
  return name ?? (line.dayNumber ? `day ${line.dayNumber}` : "a day");
}

function Line({ line }: { line: AssistantProposalLine }) {
  if (line.kind === "replan") {
    const settings = [line.pace === "relaxed" ? "Relaxed" : null, line.indoorOnly ? "Indoor only" : null].filter(
      (s): s is string => s !== null,
    );
    const reasons = (line.reasons ?? [])
      .map((reason) => reasonText(reason, line.onDate))
      .filter((text): text is string => Boolean(text));
    return (
      <>
        <span className="flex flex-wrap items-center gap-1.5">
          <span className="font-semibold">Replan {dayName(line)}</span>
          {settings.map((setting) => (
            <span key={setting} className="wp-tag">
              {setting}
            </span>
          ))}
        </span>
        {reasons.length > 0 && (
          <ul className="wp-meta mt-0.5 space-y-0.5">
            {reasons.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        )}
      </>
    );
  }
  if (line.kind === "event" && line.event) {
    const { title, start, end, venue, sample } = line.event;
    return (
      <>
        <span className="flex flex-wrap items-center gap-1.5">
          <span className="font-semibold">Add {title}</span>
          {sample && (
            <span className="wp-tag" title="Development data, not a real listing">
              Sample
            </span>
          )}
        </span>
        <span className="wp-meta mt-0.5 block">
          {dayName(line)}, {clock12(start) ?? start} to {clock12(end) ?? end} at {venue}
        </span>
      </>
    );
  }
  return <span>{line.text}</span>;
}

export type ProposalLinesProps = {
  lines: AssistantProposalLine[];
  /** What the proposal check left out, and why. */
  leftOut?: string[];
};

/** A Story 12 proposal's changes, one line each, and what couldn't be included. */
export default function ProposalLines({ lines, leftOut = [] }: ProposalLinesProps) {
  return (
    <>
      <ul className="mt-2 space-y-2 leading-snug text-ink" aria-label="Changes in this proposal">
        {lines.map((line, i) => (
          <li key={`${line.kind}-${i}`} className="flex gap-2">
            <span aria-hidden="true" className="text-muted">
              •
            </span>
            <span className="min-w-0 flex-1">
              <Line line={line} />
            </span>
          </li>
        ))}
      </ul>
      {leftOut.length > 0 && <LeftOut items={leftOut} />}
    </>
  );
}

export function LeftOut({ items }: { items: string[] }) {
  return (
    <p className="wp-alert wp-alert--warning mt-2.5 text-xs leading-snug" aria-label="Left out">
      I couldn&apos;t include {items.join("; ")}.
    </p>
  );
}

/** A proposal the trip moved past (409 CHANGE_STALE): say so, and offer to ask again against the trip as it is. */
export function StaleNotice({ canRepropose, onRepropose, busy }: {
  canRepropose: boolean;
  onRepropose?: () => void;
  busy?: boolean;
}) {
  return (
    <div className="wp-alert wp-alert--warning mt-2.5 text-xs" role="alert">
      <p className="font-semibold">This trip changed since this proposal.</p>
      {canRepropose && onRepropose && (
        <div className="mt-2">
          <Button size="sm" variant="secondary" onClick={onRepropose} disabled={busy}>
            Re-propose
          </Button>
        </div>
      )}
    </div>
  );
}

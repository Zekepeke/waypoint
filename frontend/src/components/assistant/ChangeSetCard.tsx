"use client";

import React from "react";
import { Button } from "@/components/ui";
import { cx } from "@/components/ui/cx";
import type { AssistantChangeSet, AssistantChangeStatus, AssistantDayDiff, AssistantVisit } from "@/lib/assistant";

export type ChangeAction = "apply" | "discard" | "undo";

export type ChangeSetCardProps = {
  change: AssistantChangeSet;
  /** The action in flight for this change, if any. */
  deciding: ChangeAction | null;
  error: string | null;
  /** Whether this member may apply changes (owners and editors). */
  canDecide: boolean;
  onApply: () => void;
  onDiscard: () => void;
  onUndo?: () => void;
  /** Whether the trip page is showing this change on the itinerary and map now. */
  previewing?: boolean;
  /** Show (or stop showing) this change on the trip page. */
  onPreview?: () => void;
};

type Row = { visit: AssistantVisit; note: string | null; tone: "new" | "moved" | "gone" | null };

/** A changed day as one timeline: the stops it will have, plus the ones leaving it, each marked. */
function rows(day: AssistantDayDiff): Row[] {
  const staying: Row[] = day.after.map((visit) => ({
    visit,
    note: visit.change === "added" ? "new" : visit.change === "moved" ? "moved here" : visit.change === "retimed" ? "new time" : null,
    tone: visit.change === "added" ? "new" : visit.change ? "moved" : null,
  }));
  const leaving: Row[] = day.before
    .filter((visit) => visit.change === "removed" || visit.change === "moved")
    .map((visit) => ({ visit, note: visit.change === "removed" ? "removed" : "to another day", tone: "gone" }));
  return [...staying, ...leaving].sort((a, b) => a.visit.start.localeCompare(b.visit.start));
}

const TONE: Record<NonNullable<Row["tone"]>, string> = {
  new: "text-(--color-success) font-semibold",
  moved: "text-(--color-warning) font-semibold",
  gone: "text-muted line-through",
};

function DayTimeline({ day }: { day: AssistantDayDiff }) {
  return (
    <div className="mt-2.5">
      <p className="wp-meta font-semibold">
        Day {day.dayNumber} · {day.stopName}
      </p>
      <ol className="mt-1 space-y-0.5">
        {rows(day).map(({ visit, note, tone }) => (
          <li key={`${visit.placeId ?? visit.name}-${note ?? "kept"}`} className="flex items-baseline gap-2 leading-snug">
            <span className={cx("w-10 shrink-0 font-mono text-[11px] text-muted", tone === "gone" && "line-through")}>
              {visit.start}
            </span>
            <span className={cx("min-w-0 flex-1 truncate", tone ? TONE[tone] : "text-ink")} title={visit.name}>
              {visit.name}
            </span>
            {note && <span className={cx("shrink-0 text-[11px]", tone === "gone" ? "text-muted" : TONE[tone ?? "moved"])}>{note}</span>}
          </li>
        ))}
      </ol>
    </div>
  );
}

const STATUS_LABEL: Record<AssistantChangeStatus, string> = {
  pending: "Waiting for you",
  applying: "Applying…",
  applied: "Applied",
  discarded: "Discarded",
  undone: "Undone",
};

/** A change the assistant proposed, in a green box right under the answer that proposed it: what it changes, then
 * Apply or Discard. Once applied it greys out and Apply becomes Undo; decided either way, it stays in the conversation
 * as a record of what happened. */
export default function ChangeSetCard({
  change,
  deciding,
  error,
  canDecide,
  onApply,
  onDiscard,
  onUndo,
  previewing = false,
  onPreview,
}: ChangeSetCardProps) {
  const pending = change.status === "pending";
  return (
    <section
      className={cx(
        "w-full rounded-xl border-[1.5px] p-3 text-sm",
        // Green while it's a live proposal or applied; a discarded or undone one is just a record.
        change.status === "discarded" || change.status === "undone"
          ? "border-border bg-panel"
          : "border-(--color-success) bg-(--color-success-subtle)",
      )}
      aria-label="Proposed change"
      data-status={change.status}
    >
      {/* A decided change stays as a record, greyed; its Undo button doesn't. */}
      <div className={cx("transition-opacity", !pending && "opacity-60")} data-testid="change-record">
      <div className="flex items-center justify-between gap-2">
        <span className="wp-eyebrow inline-flex items-center gap-1.5 text-(--color-success)">
          <svg aria-hidden="true" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8">
            <path d="m10.5 2.5 3 3L6 13H3v-3l7.5-7.5Z" />
          </svg>
          Proposed change
        </span>
        <span className={cx("wp-meta inline-flex gap-1 font-semibold", change.status === "applied" && "text-(--color-success)")}>
          {change.status === "applied" && <span aria-hidden="true">✓</span>}
          <span>{STATUS_LABEL[change.status]}</span>
        </span>
      </div>
      <ul className="mt-2 space-y-1 leading-snug text-ink">
        {change.summary.map((line) => (
          <li key={line} className="flex gap-2">
            <span aria-hidden="true" className="text-muted">
              •
            </span>
            <span>{line}</span>
          </li>
        ))}
      </ul>
      {change.preview.fields.length > 0 && (
        <dl className="mt-2.5 space-y-1.5">
          {change.preview.fields.map((field) => (
            <div key={field.field}>
              <dt className="wp-meta font-semibold">{field.label}</dt>
              <dd className="leading-snug">
                <span className="text-muted line-through">{field.before}</span>
                <span aria-hidden="true" className="mx-1.5 text-muted">→</span>
                <span className="sr-only"> becomes </span>
                <span className="font-semibold text-ink">{field.after}</span>
              </dd>
            </div>
          ))}
        </dl>
      )}
      {change.preview.days.map((day) => (
        <DayTimeline key={day.date} day={day} />
      ))}
      {pending && change.warnings && change.warnings.length > 0 && (
        <div className="wp-alert wp-alert--warning mt-2.5 text-xs" aria-label="Heads up">
          <p className="font-semibold">Heads up</p>
          <ul className="mt-1 space-y-1 leading-snug">
            {change.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      )}
      {change.replans && pending && (
        <p className="wp-alert wp-alert--info mt-2.5 text-xs">
          Applying plans your itinerary again from these settings, replacing edits made to it by hand.
        </p>
      )}
      </div>
      {error && (
        <p className="wp-helper wp-helper--error mt-2" role="alert">
          {error}
        </p>
      )}
      {pending && canDecide && (
        <>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" onClick={onApply} loading={deciding === "apply"} disabled={deciding !== null}>
              Apply change
            </Button>
            <Button size="sm" variant="ghost" onClick={onDiscard} loading={deciding === "discard"} disabled={deciding !== null}>
              Discard
            </Button>
            {onPreview && change.preview.days.length > 0 && (
              <Button size="sm" variant="secondary" onClick={onPreview} aria-pressed={previewing}>
                {previewing ? "Hide preview" : "Preview on trip"}
              </Button>
            )}
          </div>
          <p className="wp-meta mt-2">Nothing changes until you apply it.</p>
        </>
      )}
      {change.status === "applied" && canDecide && onUndo && (
        <div className="mt-3 flex items-center gap-2">
          <Button size="sm" variant="secondary" onClick={onUndo} loading={deciding === "undo"} disabled={deciding !== null}>
            Undo
          </Button>
          <span className="wp-meta">Puts your trip back as it was before this change.</span>
        </div>
      )}
    </section>
  );
}

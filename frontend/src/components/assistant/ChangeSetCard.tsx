"use client";

import React from "react";
import { Button } from "@/components/ui";
import { cx } from "@/components/ui/cx";
import {
  alternativeAsChange,
  decidedOption,
  type AssistantChangeSet,
  type AssistantChangeStatus,
  type AssistantDayDiff,
  type AssistantVisit,
} from "@/lib/assistant";
import ProposalLines, { LeftOut, StaleNotice } from "./ProposalLines";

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
  /** Story 10: the card's alternatives (each passed as a change of its own, by its id): applying one, undoing it,
   * showing it on the trip page; the action in flight and the last error, per id; the id previewed now. */
  onApplyAlternative?: (alternative: AssistantChangeSet) => void;
  onUndoAlternative?: (alternative: AssistantChangeSet) => void;
  onPreviewAlternative?: (alternative: AssistantChangeSet) => void;
  decidingOptions?: Record<string, ChangeAction>;
  optionErrors?: Record<string, string>;
  previewingId?: string | null;
  /** Story 12: applying was refused because the trip changed since it was proposed (409 CHANGE_STALE), and how to
   * ask the assistant again against the trip as it is now. */
  stale?: boolean;
  onRepropose?: () => void;
  reproposing?: boolean;
};

// Conflicts that make the change worth reconsidering (a long trip across town or a dropped must-visit is only noted).
const BLOCKING = new Set(["closed", "overlap", "travel", "rain", "budget"]);

type Row = { visit: AssistantVisit; note: string | null; tone: "new" | "moved" | "gone" | null };

/** Story 12: in a day planned again, what stayed as it was because it had to (a pinned item, a must-visit, the
 * traveler's own stop). */
function isKept(visit: AssistantVisit): boolean {
  return !visit.change && (visit.source === "pinned" || visit.source === "user" || visit.mustVisit);
}

/** A changed day as one timeline: the stops it will have, plus the ones leaving it, each marked. `replanned`: the
 * day was planned again (Story 12), so the stops that stayed are marked kept. */
function rows(day: AssistantDayDiff, replanned = false): Row[] {
  const staying: Row[] = day.after.map((visit) => ({
    visit,
    note: visit.change === "added" ? "new" : visit.change === "moved" ? "moved here" : visit.change === "retimed" ? "new time"
      : replanned && isKept(visit) ? "kept" : null,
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

function DayTimeline({ day, replanned = false }: { day: AssistantDayDiff; replanned?: boolean }) {
  return (
    <div className="mt-2.5">
      <p className="wp-meta font-semibold">
        Day {day.dayNumber} · {day.stopName}
      </p>
      <ol className="mt-1 space-y-0.5">
        {rows(day, replanned).map(({ visit, note, tone }) => (
          <li key={`${visit.placeId ?? visit.name}-${note ?? "kept"}`} className="flex items-baseline gap-2 leading-snug">
            <span className={cx("w-10 shrink-0 font-mono text-[11px] text-muted", tone === "gone" && "line-through")}>
              {visit.start}
            </span>
            <span className={cx("min-w-0 flex-1 truncate", tone ? TONE[tone] : "text-ink")} title={visit.name}>
              {visit.name}
            </span>
            {note && (
              <span className={cx("shrink-0 text-[11px]", tone === "gone" || note === "kept" ? "text-muted" : TONE[tone ?? "moved"])}>
                {note}
              </span>
            )}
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

/** A change the assistant proposed, in a green box right under the answer that proposed it: what it changes, what it
 * runs into ("Heads up", with the exact reasons) and the alternatives that avoid it, then Apply (anyway) or Discard. Once applied it greys out and Apply becomes Undo; decided either way, it stays in the conversation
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
  onApplyAlternative,
  onUndoAlternative,
  onPreviewAlternative,
  decidingOptions = {},
  optionErrors = {},
  previewingId = null,
  stale = false,
  onRepropose,
  reproposing = false,
}: ChangeSetCardProps) {
  const pending = change.status === "pending";
  // Once an alternative is applied, the card shows it: what changed, its status, its Undo.
  const option = decidedOption(change);
  const viaAlternative = option !== null && option.id !== change.id;
  const shown = viaAlternative ? option : change;
  const alternatives = pending ? (change.alternatives ?? []).filter((a) => a.status === "pending") : [];
  const conflicted = (change.conflicts ?? []).some((c) => BLOCKING.has(c.kind)) || alternatives.length > 0;
  const busy = deciding !== null || Object.keys(decidingOptions).length > 0;
  const shownError = viaAlternative ? optionErrors[shown.id] ?? null : error;
  // Story 12: a proposal with one line per change (older ones show their change log).
  const lines = viaAlternative ? [] : change.lines ?? [];
  const replannedDates = new Set(lines.filter((l) => l.kind === "replan" && l.onDate).map((l) => l.onDate));
  const isProposal = lines.length > 0;
  return (
    <section
      className={cx(
        "w-full rounded-xl border-[1.5px] p-3 text-sm",
        // Green while it's a live proposal or applied; a discarded or undone one is just a record.
        shown.status === "discarded" || shown.status === "undone"
          ? "border-border bg-panel"
          : "border-(--color-success) bg-(--color-success-subtle)",
      )}
      aria-label="Proposed change"
      data-status={shown.status}
    >
      {/* A decided change stays as a record, greyed; its Undo button doesn't. */}
      <div className={cx("transition-opacity", !pending && "opacity-60")} data-testid="change-record">
      <div className="flex items-center justify-between gap-2">
        <span className="wp-eyebrow inline-flex items-center gap-1.5 text-(--color-success)">
          <svg aria-hidden="true" width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8">
            <path d="m10.5 2.5 3 3L6 13H3v-3l7.5-7.5Z" />
          </svg>
          {viaAlternative ? "Alternative" : "Proposed change"}
        </span>
        <span className={cx("wp-meta inline-flex gap-1 font-semibold", shown.status === "applied" && "text-(--color-success)")}>
          {shown.status === "applied" && <span aria-hidden="true">✓</span>}
          <span>{STATUS_LABEL[shown.status]}</span>
        </span>
      </div>
      {isProposal ? (
        <ProposalLines lines={lines} leftOut={change.leftOut} />
      ) : (
      <ul className="mt-2 space-y-1 leading-snug text-ink">
        {shown.summary.map((line) => (
          <li key={line} className="flex gap-2">
            <span aria-hidden="true" className="text-muted">
              •
            </span>
            <span>{line}</span>
          </li>
        ))}
      </ul>
      )}
      {!isProposal && !viaAlternative && (change.leftOut ?? []).length > 0 && <LeftOut items={change.leftOut ?? []} />}
      {shown.preview.fields.length > 0 && (
        <dl className="mt-2.5 space-y-1.5">
          {shown.preview.fields.map((field) => (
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
      {shown.preview.days.map((day) => (
        <DayTimeline key={day.date} day={day} replanned={replannedDates.has(day.date)} />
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
      {alternatives.length > 0 && (
        <div className="mt-2.5 rounded-lg border border-border bg-panel p-2.5" aria-label="Alternatives">
          <p className="wp-meta font-semibold">{alternatives.length > 1 ? "Or, to avoid that:" : "Or, to avoid that"}</p>
          <ul className="mt-1.5 space-y-2">
            {alternatives.map((alternative) => {
              const asChange = alternativeAsChange(change, alternative);
              return (
                <li key={alternative.id}>
                  <p className="leading-snug text-ink">{alternative.label}</p>
                  {optionErrors[alternative.id] && (
                    <p className="wp-helper wp-helper--error mt-1" role="alert">
                      {optionErrors[alternative.id]}
                    </p>
                  )}
                  {canDecide && onApplyAlternative && (
                    <div className="mt-1.5 flex flex-wrap gap-2">
                      <Button size="sm" variant="secondary" onClick={() => onApplyAlternative(asChange)}
                        loading={decidingOptions[alternative.id] === "apply"} disabled={busy}>
                        Apply this instead
                      </Button>
                      {onPreviewAlternative && alternative.preview.days.length > 0 && (
                        <Button size="sm" variant="ghost" onClick={() => onPreviewAlternative(asChange)}
                          aria-pressed={previewingId === alternative.id}>
                          {previewingId === alternative.id ? "Hide preview" : "Preview"}
                        </Button>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {shownError && (
        <p className="wp-helper wp-helper--error mt-2" role="alert">
          {shownError}
        </p>
      )}
      {stale && pending && <StaleNotice canRepropose={canDecide} onRepropose={onRepropose} busy={reproposing} />}
      {pending && canDecide && !stale && (
        <>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" onClick={onApply} loading={deciding === "apply"} disabled={busy}>
              {conflicted ? "Apply anyway" : "Apply change"}
            </Button>
            <Button size="sm" variant="ghost" onClick={onDiscard} loading={deciding === "discard"} disabled={busy}>
              {isProposal ? "Cancel" : "Discard"}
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
      {viaAlternative && shown.status === "applied" && canDecide && onUndoAlternative && (
        <div className="mt-3 flex items-center gap-2">
          <Button size="sm" variant="secondary" onClick={() => onUndoAlternative(shown)}
            loading={decidingOptions[shown.id] === "undo"} disabled={busy}>
            Undo
          </Button>
          <span className="wp-meta">Puts your trip back as it was before this change.</span>
        </div>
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

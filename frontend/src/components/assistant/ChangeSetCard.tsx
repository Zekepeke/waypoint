"use client";

import React from "react";
import { Button } from "@/components/ui";
import { cx } from "@/components/ui/cx";
import type { AssistantChangeSet, AssistantChangeStatus } from "@/lib/assistant";

export type ChangeAction = "apply" | "discard";

export type ChangeSetCardProps = {
  change: AssistantChangeSet;
  /** The action in flight for this change, if any. */
  deciding: ChangeAction | null;
  error: string | null;
  /** Whether this member may apply changes (owners and editors). */
  canDecide: boolean;
  onApply: () => void;
  onDiscard: () => void;
};

const STATUS_LABEL: Record<AssistantChangeStatus, string> = {
  pending: "Waiting for you",
  applied: "Applied",
  discarded: "Discarded",
  undone: "Undone",
};

/** A change the assistant proposed, under the answer that proposed it: the change log, then Apply or Discard. Once
 * decided it stays in the conversation, greyed out, as a record of what happened. */
export default function ChangeSetCard({ change, deciding, error, canDecide, onApply, onDiscard }: ChangeSetCardProps) {
  const pending = change.status === "pending";
  return (
    <section
      className={cx(
        "w-full rounded-xl border bg-panel p-3 text-sm transition-opacity",
        pending ? "border-ink" : "border-border opacity-60",
      )}
      aria-label="Proposed change"
      data-status={change.status}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="wp-eyebrow">Proposed change</span>
        <span className={cx("wp-meta font-semibold", change.status === "applied" && "text-(--color-success)")}>
          {STATUS_LABEL[change.status]}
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
      {error && (
        <p className="wp-helper wp-helper--error mt-2" role="alert">
          {error}
        </p>
      )}
      {pending && canDecide && (
        <>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" onClick={onApply} loading={deciding === "apply"} disabled={deciding !== null}>
              Apply
            </Button>
            <Button size="sm" variant="ghost" onClick={onDiscard} loading={deciding === "discard"} disabled={deciding !== null}>
              Discard
            </Button>
          </div>
          <p className="wp-meta mt-2">Nothing changes until you apply it.</p>
        </>
      )}
    </section>
  );
}

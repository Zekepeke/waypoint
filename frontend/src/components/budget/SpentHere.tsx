"use client";

import type { Expense } from "@/lib/budget";
import { formatCents, formatUsd } from "@/lib/money";

interface SpentHereProps {
  expenses: Expense[];
  /** The plan's estimate per traveler here, shown beside what was actually spent. */
  estimatedCostUsd?: number | null;
  /** Open one to see it, or edit it when the viewer may. */
  onOpen?: (expense: Expense) => void;
}

/** On a place's card: what the group logged spending there, like its journal notes, each opening in the form. */
export default function SpentHere({ expenses, estimatedCostUsd, onOpen }: SpentHereProps) {
  if (expenses.length === 0) return null;
  const total = expenses.reduce((sum, e) => sum + e.amountCents, 0);
  return (
    <div className="mt-2 rounded-lg border border-border/80 bg-surface/50 px-2.5 py-2">
      <p className="text-[11px] font-semibold text-ink">
        Spent here: {formatCents(total)} · {expenses.length} expense{expenses.length === 1 ? "" : "s"}
        {estimatedCostUsd != null && estimatedCostUsd > 0 && (
          <span className="font-normal text-muted"> (est. {formatUsd(estimatedCostUsd)} a person)</span>
        )}
      </p>
      <ul className="mt-1 flex flex-col gap-0.5">
        {expenses.map((e) => (
          <li key={e.id}>
            <button type="button" onClick={() => onOpen?.(e)} disabled={!onOpen}
              className="flex w-full justify-between gap-2 bg-transparent border-0 p-0 text-left text-[11px] text-muted hover:text-ink cursor-pointer disabled:cursor-default"
              aria-label={`${e.canEdit ? "Edit" : "View"} ${e.title}, ${formatCents(e.amountCents)}`}>
              <span className="truncate">{e.title}</span>
              <span>{formatCents(e.amountCents)}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

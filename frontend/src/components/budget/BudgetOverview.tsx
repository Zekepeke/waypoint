"use client";

import type { GroupBudget } from "@/lib/budget";
import { formatCents, formatUsd } from "@/lib/money";

/** The group's estimated total against its budget, my share of it, what each kind of cost comes to, and what's been
 * spent so far (the expenses logged). The estimate is per traveler times the group, each room split by its people. */
export default function BudgetOverview({ budget, myUid }: { budget: GroupBudget; myUid: string }) {
  const est = budget.estimate;
  const mine = est.members.find((m) => m.userId === myUid);
  const group = est.travelers > 1;
  const over = est.status === "over";
  const pct = est.groupBudgetUsd ? Math.min(100, Math.round((est.groupUsd / est.groupBudgetUsd) * 100)) : null;

  return (
    <section aria-labelledby="budget-overview" className="bg-panel rounded-xl border border-border p-5 flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 id="budget-overview" className="font-display text-lg font-bold">
            {group ? "The group's estimate" : "Your estimate"}
          </h2>
          <p className="text-sm text-muted">{est.message}</p>
        </div>
        {est.status !== "no_plan" && (
          <div className="flex gap-6 text-right">
            {group && (
              <div>
                <p className="text-[11px] uppercase tracking-wide text-muted">Group total</p>
                <p className={`text-2xl font-bold ${over ? "text-(color:--color-error)" : ""}`}>{formatUsd(est.groupUsd)}</p>
                {est.groupBudgetUsd != null && <p className="text-xs text-muted">of {formatUsd(est.groupBudgetUsd)}</p>}
              </div>
            )}
            <div>
              <p className="text-[11px] uppercase tracking-wide text-muted">{group ? "Your share" : "Total"}</p>
              <p className="text-2xl font-bold">{formatUsd(mine?.shareUsd ?? est.perPersonUsd)}</p>
              {est.budgetPerPersonUsd != null && <p className="text-xs text-muted">of {formatUsd(est.budgetPerPersonUsd)} each</p>}
            </div>
          </div>
        )}
      </div>

      {pct != null && (
        <div className="h-2 rounded-full bg-surface-muted overflow-hidden" role="progressbar" aria-valuenow={pct}
          aria-valuemin={0} aria-valuemax={100} aria-label="Estimate against the budget">
          <div className={`h-full ${over ? "bg-(--color-error)" : "bg-amber"}`} style={{ width: `${pct}%` }} />
        </div>
      )}

      {est.lines.length > 0 && (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-[11px] uppercase tracking-wide text-muted">
              <th className="font-semibold py-1">Cost</th>
              <th className="font-semibold py-1 text-right">Each</th>
              {group && <th className="font-semibold py-1 text-right">Group</th>}
            </tr>
          </thead>
          <tbody>
            {est.lines.map((line) => (
              <tr key={line.key} className="border-t border-border/60">
                <td className="py-1.5">
                  {line.label}
                  {line.estimated && <span className="ml-1.5 text-[10px] text-muted">est.</span>}
                  {line.key === "lodging" && group && <span className="block text-[11px] text-muted">{line.note}</span>}
                </td>
                <td className="py-1.5 text-right">
                  {line.key === "lodging" && mine ? formatUsd(mine.lodgingUsd) : formatUsd(line.perPersonUsd)}
                </td>
                {group && <td className="py-1.5 text-right">{formatUsd(line.groupUsd)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {budget.spentCents > 0 && (
        <p className="text-sm">
          <strong>{formatCents(budget.spentCents)}</strong> spent so far
          {group && <> · your part {formatCents(budget.myShareCents)}</>}
        </p>
      )}
    </section>
  );
}

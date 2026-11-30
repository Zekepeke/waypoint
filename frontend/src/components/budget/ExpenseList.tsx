"use client";

import { CATEGORIES, nameOf, type Expense, type GroupBudget } from "@/lib/budget";
import { formatCents } from "@/lib/money";

interface ExpenseListProps {
  budget: GroupBudget;
  myUid: string;
  expenses: Expense[];
  onOpen: (expense: Expense) => void;
}

const SPLIT_LABEL: Record<Expense["splitMode"], string> = {
  equal: "split evenly",
  amounts: "split by amount",
  percent: "split by percent",
  items: "split by receipt",
};

/** The trip's expenses, newest first: who paid, who's in it, where and when, and the viewer's part. */
export default function ExpenseList({ budget, myUid, expenses, onOpen }: ExpenseListProps) {
  if (expenses.length === 0) {
    return <p className="text-sm text-muted py-6 text-center">No expenses yet. Add one, or log it from a place on the trip.</p>;
  }
  return (
    <ul className="flex flex-col divide-y divide-border/60" aria-label="Expenses">
      {expenses.map((e) => {
        const payer = e.paidBy === myUid ? "You" : nameOf(e.paidBy, budget, e.usernames);
        const people = Object.keys(e.shares);
        const mine = e.shares[myUid];
        return (
          <li key={e.id}>
            <button type="button" onClick={() => onOpen(e)}
              className="w-full flex items-start justify-between gap-3 py-3 text-left bg-transparent border-0 cursor-pointer hover:bg-surface/60 rounded-lg px-2"
              aria-label={`${e.title}, ${formatCents(e.amountCents)}, paid by ${payer}${e.canEdit ? "" : " (view only)"}`}>
              <span className="min-w-0">
                <span className="block font-semibold truncate">{e.title}</span>
                <span className="block text-xs text-muted">
                  {payer} paid · {SPLIT_LABEL[e.splitMode]} among {people.length}
                  {" · "}{CATEGORIES.find((c) => c.value === e.category)?.label}
                </span>
                {(e.location || e.day) && (
                  <span className="block text-xs text-muted">
                    {e.day ? `Day ${e.day}` : ""}{e.day && e.location ? " · " : ""}{e.location?.name ?? ""}
                  </span>
                )}
              </span>
              <span className="text-right shrink-0">
                <span className="block font-semibold">{formatCents(e.amountCents)}</span>
                {mine != null && <span className="block text-xs text-muted">your part {formatCents(mine)}</span>}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

"use client";

import { useMemo, useState } from "react";

import { AvatarStack, CATEGORY_STYLE, CATEGORY_TILE } from "@/components/budget/visuals";
import { CATEGORIES, nameOf, type Expense, type ExpenseCategory, type GroupBudget } from "@/lib/budget";
import { formatCents } from "@/lib/money";

interface ExpenseListProps {
  budget: GroupBudget;
  myUid: string;
  onOpen: (expense: Expense) => void;
  onAdd?: () => void;
}

const SPLIT_LABEL: Record<Expense["splitMode"], string> = {
  equal: "Split evenly",
  amounts: "By amount",
  percent: "By percent",
  items: "By receipt",
};

/** The trip's expenses, newest first, as cards: what and where, who paid and who's in it, and the viewer's part.
 * Chips narrow it to a kind of cost or a day. */
export default function ExpenseList({ budget, myUid, onOpen, onAdd }: ExpenseListProps) {
  const [category, setCategory] = useState<ExpenseCategory | null>(null);
  const [day, setDay] = useState<number | null>(null);
  const categories = useMemo(() => CATEGORIES.filter((c) => budget.expenses.some((e) => e.category === c.value)),
    [budget.expenses]);
  const days = useMemo(() => [...new Set(budget.expenses.map((e) => e.day).filter((d): d is number => d != null))]
    .sort((a, b) => a - b), [budget.expenses]);
  const shown = budget.expenses.filter((e) => (category == null || e.category === category) && (day == null || e.day === day));
  const total = shown.reduce((s, e) => s + e.amountCents, 0);
  const who = (uid: string, e: Expense) => (uid === myUid ? "You" : nameOf(uid, budget, e.usernames));

  return (
    <section aria-labelledby="expenses-heading" className="wp-trip-card flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="expenses-heading" className="font-display text-xl font-semibold">Expenses</h2>
          <p className="text-sm text-muted">
            {shown.length} {shown.length === 1 ? "expense" : "expenses"} · {formatCents(total)}
          </p>
        </div>
        {onAdd && (
          <button type="button" onClick={onAdd} className="wp-chip text-xs inline-flex items-center gap-1.5">
            <span aria-hidden="true">+</span> Add
          </button>
        )}
      </div>

      {budget.expenses.length > 0 && (categories.length > 1 || days.length > 1) && (
        <div className="flex flex-col gap-2">
          {categories.length > 1 && (
            <div className="wp-chip-scroller flex gap-1.5" role="group" aria-label="Show a kind of expense">
              <button type="button" className="wp-chip text-xs" aria-pressed={category == null} onClick={() => setCategory(null)}>All</button>
              {categories.map((c) => (
                <button key={c.value} type="button" className="wp-chip text-xs inline-flex items-center gap-1.5 whitespace-nowrap"
                  aria-pressed={category === c.value} onClick={() => setCategory(category === c.value ? null : c.value)}>
                  <span className="bg-swatch" style={{ background: CATEGORY_STYLE[c.value].color, borderRadius: 999, width: 8, height: 8 }} />
                  {c.label}
                </button>
              ))}
            </div>
          )}
          {days.length > 1 && (
            <div className="wp-chip-scroller flex gap-1.5" role="group" aria-label="Show a day's expenses">
              <button type="button" className="wp-chip text-xs" aria-pressed={day == null} onClick={() => setDay(null)}>Every day</button>
              {days.map((d) => (
                <button key={d} type="button" className="wp-chip text-xs whitespace-nowrap" aria-pressed={day === d}
                  onClick={() => setDay(day === d ? null : d)}>Day {d}</button>
              ))}
            </div>
          )}
        </div>
      )}

      {shown.length === 0 ? (
        <div className="rounded-xl border-2 border-dashed border-border p-8 text-center">
          <p className="font-semibold">{budget.expenses.length ? "Nothing here with those filters." : "No expenses yet"}</p>
          {!budget.expenses.length && (
            <p className="text-sm text-muted mt-1">Add one here, or tap “Log expense” on a place in your trip.</p>
          )}
        </div>
      ) : (
        <ul className="flex flex-col gap-2.5" aria-label="Expenses">
          {shown.map((e) => {
            const style = CATEGORY_STYLE[e.category];
            const people = Object.keys(e.shares);
            const mine = e.shares[myUid];
            const payer = who(e.paidBy, e);
            return (
              <li key={e.id}>
                <button type="button" onClick={() => onOpen(e)}
                  className="wp-lift w-full flex items-center gap-3.5 rounded-xl border border-border bg-surface px-3.5 py-3 text-left cursor-pointer"
                  aria-label={`${e.title}, ${formatCents(e.amountCents)}, paid by ${payer}${e.canEdit ? "" : " (view only)"}`}>
                  <span className="bg-cat" style={{ background: CATEGORY_TILE[e.category].bg, color: CATEGORY_TILE[e.category].fg }}>
                    {style.icon}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block font-semibold truncate">{e.title}</span>
                    <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted">
                      <span>{payer} paid</span>
                      <span aria-hidden="true">·</span>
                      <span>{SPLIT_LABEL[e.splitMode]}</span>
                      {(e.day || e.location) && (
                        <>
                          <span aria-hidden="true">·</span>
                          <span className="truncate">{[e.day ? `Day ${e.day}` : null, e.location?.name].filter(Boolean).join(" · ")}</span>
                        </>
                      )}
                    </span>
                  </span>
                  <span className="hidden sm:inline-flex">
                    <AvatarStack size={26} max={4} people={people.map((uid) => ({ uid, name: nameOf(uid, budget, e.usernames) }))} />
                  </span>
                  <span className="text-right shrink-0 w-24">
                    <span className="block font-semibold tabular-nums">{formatCents(e.amountCents)}</span>
                    <span className="block text-[11px] text-muted tabular-nums">
                      {mine != null ? `you ${formatCents(mine)}` : "not in it"}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

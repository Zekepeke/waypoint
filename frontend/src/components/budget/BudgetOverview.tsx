"use client";

import { useState } from "react";

import { COST_STYLE, Glyph, RECEIPT, SWAP, USERS, WALLET } from "@/components/budget/visuals";
import type { CostLine, GroupBudget } from "@/lib/budget";
import { formatCents, formatUsd } from "@/lib/money";

type Scope = "each" | "group";

// The tiles' icon chips: soft tints from the home page's palette.
const TILE = {
  pine: { background: "var(--palette-pine-100)", color: "var(--palette-pine-700)" },
  sun: { background: "var(--palette-sun-100)", color: "var(--palette-sun-900)" },
  paper: { background: "var(--palette-paper-deep)", color: "var(--palette-ink-soft)" },
  terracotta: { background: "var(--palette-terracotta-100)", color: "var(--palette-terracotta)" },
};

/** The four numbers that matter, one tile each. */
function StatTiles({ budget, myUid }: { budget: GroupBudget; myUid: string }) {
  const est = budget.estimate;
  const mine = est.members.find((m) => m.userId === myUid);
  const group = est.travelers > 1;
  const net = budget.myNetCents;
  const tiles = [
    group && { label: "Group estimate", value: formatUsd(est.groupUsd), sub: est.groupBudgetUsd ? `of ${formatUsd(est.groupBudgetUsd)} budget` : `${est.travelers} travelers`, icon: USERS, tile: "pine" },
    { label: group ? "Your share" : "Your estimate", value: formatUsd(mine?.shareUsd ?? est.perPersonUsd), sub: est.budgetPerPersonUsd ? `of ${formatUsd(est.budgetPerPersonUsd)} each` : "estimated", icon: WALLET, tile: "sun" },
    { label: "Spent so far", value: formatCents(budget.spentCents), sub: group ? `your part ${formatCents(budget.myShareCents)}` : `${budget.expenses.length} expenses`, icon: RECEIPT, tile: "paper" },
    group && {
      label: net > 0 ? "You're owed" : net < 0 ? "You owe" : "Balance",
      value: net === 0 ? "All square" : formatCents(Math.abs(net)),
      sub: net === 0 ? "nothing to settle" : net > 0 ? "coming back to you" : "to settle up",
      icon: SWAP,
      tile: "terracotta",
      tone: net > 0 ? "var(--color-success)" : net < 0 ? "var(--palette-terracotta)" : undefined,
    },
  ].filter(Boolean) as { label: string; value: string; sub: string; icon: string; tone?: string; tile: keyof typeof TILE }[];

  return (
    <div className={`grid gap-3 grid-cols-2 ${tiles.length === 4 ? "lg:grid-cols-4" : "lg:grid-cols-2"}`}>
      {tiles.map((t) => (
        <div key={t.label} className="wp-stat">
          <span className="wp-stat-icon" style={TILE[t.tile]}><Glyph d={t.icon} size={17} /></span>
          <span className="wp-stat-label mt-1">{t.label}</span>
          <span className="wp-stat-value" style={t.tone ? { color: t.tone } : undefined}>{t.value}</span>
          <span className="text-xs text-muted">{t.sub}</span>
        </div>
      ))}
    </div>
  );
}

/** The estimate against the budget: how far along the bar, the estimate under its left end, the budget under its
 * right. */
export function BudgetMeter({ estimateUsd, budgetUsd, label }: { estimateUsd: number; budgetUsd: number | null; label: string }) {
  if (budgetUsd == null || budgetUsd <= 0) return null;
  const over = estimateUsd > budgetUsd;
  const pct = Math.min(100, Math.round((estimateUsd / budgetUsd) * 100));
  return (
    <div>
      <p className="wp-stat-label mb-2">{label}</p>
      <div className="bg-track" role="meter" aria-valuenow={Math.round(estimateUsd)} aria-valuemin={0}
        aria-valuemax={Math.round(budgetUsd)} aria-label={`${label}: ${formatUsd(estimateUsd)} of ${formatUsd(budgetUsd)}`}>
        <div className="bg-fill" data-over={over || undefined} style={{ width: `${pct}%` }} />
      </div>
      <div className="mt-1.5 flex justify-between text-xs">
        <span className="text-ink font-semibold">{formatUsd(estimateUsd)} <span className="text-muted font-normal">estimated</span></span>
        <span className="text-muted">{formatUsd(budgetUsd)} budget</span>
      </div>
    </div>
  );
}

/** Where the money goes: one bar split by kind of cost, with its legend. Hover or focus a part to pick it out;
 * switch between one person's costs and the group's. */
function CostBreakdown({ lines, myLodging, group }: { lines: CostLine[]; myLodging: number | null; group: boolean }) {
  const [scope, setScope] = useState<Scope>("each");
  const [hover, setHover] = useState<string | null>(null);
  const valueOf = (l: CostLine) => (scope === "group" ? l.groupUsd : l.key === "lodging" && myLodging != null ? myLodging : l.perPersonUsd);
  const shown = lines.filter((l) => valueOf(l) > 0);
  const total = shown.reduce((s, l) => s + valueOf(l), 0);
  if (total <= 0) return null;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-display text-lg font-semibold">Where the money goes</h3>
        {group && (
          <div role="tablist" aria-label="Show costs for" className="flex gap-1.5">
            {(["each", "group"] as Scope[]).map((s) => (
              <button key={s} type="button" role="tab" aria-selected={scope === s} className="wp-chip text-xs"
                onClick={() => setScope(s)}>
                {s === "each" ? "Your share" : "Whole group"}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="bg-track bg-bar" style={{ height: "1rem" }} data-hovering={hover ? "" : undefined}>
        {shown.map((l) => (
          <button key={l.key} type="button" className="bg-seg" data-on={hover === l.key || undefined}
            style={{ width: `${(valueOf(l) / total) * 100}%`, background: COST_STYLE[l.key].color }}
            aria-label={`${l.label}: ${formatUsd(valueOf(l))}, ${Math.round((valueOf(l) / total) * 100)}%`}
            title={`${l.label}: ${formatUsd(valueOf(l))}`}
            onMouseEnter={() => setHover(l.key)} onMouseLeave={() => setHover(null)}
            onFocus={() => setHover(l.key)} onBlur={() => setHover(null)} />
        ))}
      </div>
      <ul className="grid gap-1 sm:grid-cols-2" aria-label="Costs by kind">
        {shown.map((l) => (
          <li key={l.key}>
            <button type="button" className="bg-legend-row" data-on={hover === l.key || undefined}
              onMouseEnter={() => setHover(l.key)} onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(l.key)} onBlur={() => setHover(null)}>
              <span className="bg-swatch" style={{ background: COST_STYLE[l.key].color }} />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold text-ink truncate">{l.label}</span>
                <span className="block text-[11px] text-muted">
                  {Math.round((valueOf(l) / total) * 100)}% · {l.estimated ? "estimated" : l.key === "lodging" ? "hotel price" : "real fare"}
                </span>
              </span>
              <span className="text-sm font-semibold tabular-nums">{formatUsd(valueOf(l))}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The top of the Budget page: the headline numbers, the estimate against the budget, and its breakdown. */
export default function BudgetOverview({ budget, myUid }: { budget: GroupBudget; myUid: string }) {
  const est = budget.estimate;
  const mine = est.members.find((m) => m.userId === myUid);
  const group = est.travelers > 1;
  return (
    <section aria-label="The trip's estimate" className="flex flex-col gap-4">
      <StatTiles budget={budget} myUid={myUid} />
      {est.status !== "no_plan" ? (
        <div className="wp-trip-card grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <div className="flex flex-col gap-4">
            <div>
              <h3 className="font-display text-lg font-semibold">
                {est.status === "over" ? "Over budget" : est.status === "within" ? "On budget" : "The estimate"}
              </h3>
              <p className="text-sm text-muted mt-0.5">{est.message}</p>
            </div>
            <BudgetMeter estimateUsd={group ? est.groupUsd : est.perPersonUsd}
              budgetUsd={group ? est.groupBudgetUsd : est.budgetPerPersonUsd}
              label={group ? "The group's estimate" : "Your estimate"} />
            {group && (
              <BudgetMeter estimateUsd={mine?.shareUsd ?? est.perPersonUsd} budgetUsd={est.budgetPerPersonUsd}
                label="Your share" />
            )}
          </div>
          <CostBreakdown lines={est.lines} myLodging={mine?.lodgingUsd ?? null} group={group} />
        </div>
      ) : (
        <p className="wp-trip-card text-sm text-muted">{est.message}</p>
      )}
    </section>
  );
}

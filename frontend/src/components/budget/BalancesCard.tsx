"use client";

import { useState } from "react";

import { Button } from "@/components/ui";
import { Avatar } from "@/components/budget/visuals";
import { nameOf, type GroupBudget, type Payment, type Settlement } from "@/lib/budget";
import { formatCents } from "@/lib/money";

interface BalancesCardProps {
  budget: GroupBudget;
  myUid: string;
  onMarkPaid: (payment: Payment, method: Settlement["method"]) => Promise<boolean>;
  onUndo: (settlement: Settlement) => Promise<boolean>;
  onCopied: (message: string) => void;
}

/**
 * Settling up: where everyone stands (owed to the right, owing to the left), then the fewest payments that square
 * everyone, the viewer's first. The person paying gets Venmo and PayPal buttons (when the person they owe has saved
 * them) that open with the amount and the trip note filled in; PayPal can't take a note, so the button copies it.
 * "Mark as paid" clears that much of the balance.
 */
export default function BalancesCard({ budget, myUid, onMarkPaid, onUndo, onCopied }: BalancesCardProps) {
  const [busy, setBusy] = useState<string | null>(null);
  const label = (uid: string, fallback?: string | null) => (uid === myUid ? "You" : fallback || nameOf(uid, budget));
  const payments = [...budget.payments].sort(
    (a, b) => Number(b.fromUid === myUid || b.toUid === myUid) - Number(a.fromUid === myUid || a.toUid === myUid),
  );
  const amOwner = budget.members.find((m) => m.userId === myUid)?.role === "owner";
  const standing = budget.balances.filter((b) => !b.formerMember || b.netCents !== 0);
  const widest = Math.max(1, ...standing.map((b) => Math.abs(b.netCents)));

  async function mark(p: Payment, method: Settlement["method"]) {
    const key = `${p.fromUid}>${p.toUid}`;
    setBusy(key);
    await onMarkPaid(p, method);
    setBusy(null);
  }

  async function payPal(p: Payment) {
    try {
      await navigator.clipboard.writeText(p.links.note);
      onCopied(`Copied "${p.links.note}" to paste as PayPal's note.`);
    } catch {
      onCopied(`Add "${p.links.note}" as the note in PayPal.`);
    }
  }

  return (
    <section aria-labelledby="balances-heading" className="wp-trip-card flex flex-col gap-5">
      <div>
        <h2 id="balances-heading" className="font-display text-xl font-semibold">Settle up</h2>
        <p className="text-sm text-muted">
          {budget.myNetCents > 0
            ? `You're owed ${formatCents(budget.myNetCents)}.`
            : budget.myNetCents < 0
            ? `You owe ${formatCents(-budget.myNetCents)}.`
            : "You're all square."}
        </p>
      </div>

      {budget.expenses.length > 0 && (
        <ul className="flex flex-col gap-3" aria-label="Where everyone stands">
          {standing.map((b) => {
            const width = (Math.abs(b.netCents) / widest) * 50;
            const owed = b.netCents > 0;
            return (
              <li key={b.userId} className="grid grid-cols-[auto_minmax(0,5rem)_minmax(0,1fr)_auto] items-center gap-2.5">
                <Avatar uid={b.userId} name={b.username ?? "?"} size={28} />
                <span className="text-sm truncate">{label(b.userId, b.username)}{b.formerMember ? " (left)" : ""}</span>
                <span className="bg-balance" aria-hidden="true">
                  {b.netCents !== 0 && (
                    <span className="bg-balance-fill" style={{
                      width: `${width}%`, left: owed ? "50%" : `${50 - width}%`,
                      background: owed ? "var(--palette-sun)" : "var(--palette-terracotta)",
                    }} />
                  )}
                </span>
                <span className="text-xs font-semibold tabular-nums text-right w-20">
                  {b.netCents === 0 ? "square" : owed ? `gets ${formatCents(b.netCents)}` : `owes ${formatCents(-b.netCents)}`}
                </span>
              </li>
            );
          })}
        </ul>
      )}

      {payments.length === 0 ? (
        <p className="rounded-xl bg-surface-muted/60 px-4 py-3 text-sm text-muted">
          {budget.expenses.length ? "Everyone's square. Nice." : "Nothing to settle yet."}
        </p>
      ) : (
        <ul className="flex flex-col gap-3" aria-label="Payments to settle up">
          {payments.map((p) => {
            const key = `${p.fromUid}>${p.toUid}`;
            const iPay = p.fromUid === myUid;
            const involved = iPay || p.toUid === myUid;
            const owed = budget.members.find((m) => m.userId === p.toUid);
            return (
              <li key={key} className={`rounded-xl border p-3.5 flex flex-col gap-3 ${iPay ? "border-(--palette-ink-soft) bg-surface-muted/50" : "border-border"}`}>
                <div className="flex items-center gap-2.5">
                  <Avatar uid={p.fromUid} name={p.fromUsername ?? "?"} size={30} />
                  <svg width="22" height="14" viewBox="0 0 22 14" fill="none" stroke="currentColor" strokeWidth="2"
                    strokeLinecap="round" strokeLinejoin="round" className="text-muted shrink-0" aria-hidden="true">
                    <path d="M1 7h18M14 2l5 5-5 5" />
                  </svg>
                  <Avatar uid={p.toUid} name={p.toUsername ?? "?"} size={30} />
                  <p className="min-w-0 flex-1 text-sm leading-snug">
                    <strong>{label(p.fromUid, p.fromUsername)}</strong> {iPay ? "owe" : "owes"}{" "}
                    <strong>{label(p.toUid, p.toUsername)}</strong>
                  </p>
                  <span className="font-display text-lg font-semibold tabular-nums">{formatCents(p.amountCents)}</span>
                </div>
                {(iPay || involved || amOwner) && (
                  <div className="flex flex-wrap items-center gap-2">
                    {iPay && p.links.venmo && (
                      <Button size="sm" href={p.links.venmo} target="_blank" rel="noopener noreferrer">Pay with Venmo</Button>
                    )}
                    {iPay && p.links.paypal && (
                      <Button size="sm" variant={p.links.venmo ? "secondary" : "primary"} href={p.links.paypal}
                        target="_blank" rel="noopener noreferrer" onClick={() => void payPal(p)}>
                        Pay with PayPal
                      </Button>
                    )}
                    {iPay && !p.links.venmo && !p.links.paypal && (
                      <span className="text-xs text-muted">
                        {owed ? `${owed.username} hasn't added Venmo or PayPal to their profile yet.` : "Pay them back however you like."}
                      </span>
                    )}
                    {(involved || amOwner) && (
                      <Button size="sm" variant="ghost" loading={busy === key}
                        onClick={() => void mark(p, p.links.venmo ? "venmo" : p.links.paypal ? "paypal" : "other")}>
                        Mark as paid
                      </Button>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {budget.settlements.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-muted">Paid back ({budget.settlements.length})</summary>
          <ul className="mt-2 flex flex-col gap-2">
            {budget.settlements.map((s) => (
              <li key={s.id} className="flex items-center gap-2">
                <Avatar uid={s.fromUid} name={s.usernames[s.fromUid] ?? "?"} size={22} />
                <span className="flex-1">
                  {label(s.fromUid, s.usernames[s.fromUid])} paid {label(s.toUid, s.usernames[s.toUid])}{" "}
                  {formatCents(s.amountCents)}{s.method !== "other" ? ` by ${s.method === "venmo" ? "Venmo" : "PayPal"}` : ""}
                </span>
                {s.canUndo && (
                  <button type="button" className="text-xs text-amber bg-transparent border-0 cursor-pointer"
                    onClick={() => void onUndo(s)}>Undo</button>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

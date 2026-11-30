"use client";

import { useState } from "react";

import { Button } from "@/components/ui";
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
 * Settling up: the fewest payments that square everyone, the viewer's first. The person paying gets Venmo and PayPal
 * buttons (when the person they owe has saved them) that open with the amount and the trip note filled in; PayPal
 * can't take a note, so the button copies it too. "Mark as paid" clears that much of the balance.
 */
export default function BalancesCard({ budget, myUid, onMarkPaid, onUndo, onCopied }: BalancesCardProps) {
  const [busy, setBusy] = useState<string | null>(null);
  const label = (uid: string, fallback?: string | null) => (uid === myUid ? "You" : fallback || nameOf(uid, budget));
  const payments = [...budget.payments].sort(
    (a, b) => Number(b.fromUid === myUid || b.toUid === myUid) - Number(a.fromUid === myUid || a.toUid === myUid),
  );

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
    <section aria-labelledby="balances-heading" className="bg-panel rounded-xl border border-border p-5 flex flex-col gap-3">
      <div>
        <h2 id="balances-heading" className="font-display text-lg font-bold">Settle up</h2>
        <p className="text-sm text-muted">
          {budget.myNetCents > 0
            ? `You're owed ${formatCents(budget.myNetCents)}.`
            : budget.myNetCents < 0
            ? `You owe ${formatCents(-budget.myNetCents)}.`
            : "You're all square."}
        </p>
      </div>

      {payments.length === 0 ? (
        <p className="text-sm text-muted">{budget.expenses.length ? "Everyone's square." : "Nothing to settle yet."}</p>
      ) : (
        <ul className="flex flex-col gap-3" aria-label="Payments to settle up">
          {payments.map((p) => {
            const key = `${p.fromUid}>${p.toUid}`;
            const iPay = p.fromUid === myUid;
            const involved = iPay || p.toUid === myUid;
            const owed = budget.members.find((m) => m.userId === p.toUid);
            return (
              <li key={key} className="rounded-lg border border-border p-3 flex flex-col gap-2">
                <p className="text-sm">
                  <strong>{label(p.fromUid, p.fromUsername)}</strong> {iPay ? "owe" : "owes"}{" "}
                  <strong>{label(p.toUid, p.toUsername)}</strong> {formatCents(p.amountCents)}
                </p>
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
                  {(involved || budget.members.find((m) => m.userId === myUid)?.role === "owner") && (
                    <Button size="sm" variant="ghost" loading={busy === key}
                      onClick={() => void mark(p, p.links.venmo ? "venmo" : p.links.paypal ? "paypal" : "other")}>
                      Mark as paid
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {budget.settlements.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-muted">Paid back ({budget.settlements.length})</summary>
          <ul className="mt-2 flex flex-col gap-1.5">
            {budget.settlements.map((s) => (
              <li key={s.id} className="flex items-center justify-between gap-2">
                <span>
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

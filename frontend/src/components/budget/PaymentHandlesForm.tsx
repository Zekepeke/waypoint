"use client";

import { useState, type FormEvent } from "react";

import { Button, Card, Input } from "@/components/ui";
import { ApiError, updateProfile, type PaymentHandles } from "@/lib/api";

const VENMO = /^[A-Za-z0-9_-]{5,30}$/;
const PAYPAL = /^[A-Za-z0-9]{1,20}$/;

function tidyVenmo(raw: string): string {
  return raw.trim().replace(/^@/, "").trim();
}

function tidyPayPal(raw: string): string {
  return raw.trim().replace(/^https?:\/\//i, "").replace(/^www\./i, "").replace(/^paypal\.me\//i, "").replace(/\/+$/, "");
}

/** Profile → Payments (Story S3-6): the Venmo and PayPal names trip members use to pay this traveler back. Shown only
 * to the people on their trips, never in search. */
export default function PaymentHandlesForm({ initial, onSaved }: { initial?: PaymentHandles; onSaved: () => Promise<void> }) {
  const [venmo, setVenmo] = useState(initial?.venmo ?? "");
  const [paypal, setPaypal] = useState(initial?.paypal ?? "");
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);

  const venmoValue = tidyVenmo(venmo);
  const paypalValue = tidyPayPal(paypal);
  const venmoError = venmoValue && !VENMO.test(venmoValue) ? "A Venmo username is 5 to 30 letters, numbers, - or _." : null;
  const paypalError = paypalValue && !PAYPAL.test(paypalValue) ? "A PayPal.me name is up to 20 letters and numbers." : null;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (venmoError || paypalError) return;
    setSaving(true);
    setStatus(null);
    try {
      await updateProfile({ paymentHandles: { venmo: venmoValue || null, paypal: paypalValue || null } });
      await onSaved();
      setStatus({ ok: true, text: "Saved. Your trip members can now pay you back in a tap." });
    } catch (err) {
      setStatus({ ok: false, text: err instanceof ApiError ? err.message : "Those couldn't be saved. Try again." });
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card as="section" className="wp-card--panel">
      <div className="mb-6">
        <h2 className="text-lg sm:text-xl font-display text-(color:--color-text-primary) font-semibold">Getting paid back</h2>
        <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary)">
          When someone on your trip owes you, their Budget page opens Venmo or PayPal with the amount filled in. Only
          people on your trips see these. No payments go through Waypoint.
        </p>
      </div>
      {status && (
        <div role={status.ok ? "status" : "alert"} className={`wp-alert mb-6 ${status.ok ? "wp-alert--success" : ""}`}>
          {status.text}
        </div>
      )}
      <form onSubmit={submit} noValidate className="space-y-5 max-w-lg">
        <Input label="Venmo username" value={venmo} onChange={(e) => { setVenmo(e.target.value); setStatus(null); }}
          placeholder="@your-name" autoCapitalize="none" spellCheck={false} error={venmoError}
          hint="As it is in Venmo, after the @." />
        <Input label="PayPal.me name" value={paypal} onChange={(e) => { setPaypal(e.target.value); setStatus(null); }}
          placeholder="yourname" autoCapitalize="none" spellCheck={false} error={paypalError}
          hint="The part after paypal.me/ in your PayPal.me link." />
        <Button type="submit" loading={saving} disabled={Boolean(venmoError || paypalError)}>Save</Button>
      </form>
    </Card>
  );
}

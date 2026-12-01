/** Money on the group budget (Story S3-6): the backend keeps it in whole US cents, so splits add up exactly. */

/** "$42.10" (cents shown), or "-$4.00" for a discount. */
export function formatCents(cents: number): string {
  const sign = cents < 0 ? "-" : "";
  const dollars = (Math.abs(cents) / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${sign}$${dollars}`;
}

/** "$1,204": whole dollars, for estimates (never a quote). */
export function formatUsd(usd: number): string {
  return `$${Math.round(usd).toLocaleString("en-US")}`;
}

/**
 * A typed amount in cents, or null when it isn't one: "$12.50", "12.5", "1,204" are fine; more than two decimals
 * or anything else isn't. `allowNegative` for a receipt's discount lines.
 */
export function parseCents(raw: string, allowNegative = false): number | null {
  const text = raw.trim().replace(/[$,\s]/g, "");
  if (!text) return null;
  const pattern = allowNegative ? /^-?(\d+(\.\d{1,2})?|\.\d{1,2})$/ : /^(\d+(\.\d{1,2})?|\.\d{1,2})$/;
  if (!pattern.test(text)) return null;
  return Math.round(Number(text) * 100);
}

/** Cents as the form shows them to edit: "12.50". */
export function centsInput(cents: number | null | undefined): string {
  return cents == null ? "" : (cents / 100).toFixed(2);
}

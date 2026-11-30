/**
 * The group budget's split math (Story S3-6), the same as the backend's (backend/app/services/splits.py) so the
 * add-expense form can preview each person's part before it's saved. The backend's numbers are what's kept.
 *
 * Whole cents throughout; leftover cents from rounding go to the largest remainders, ties to whoever is listed
 * first (the trip's members in the order they joined).
 */

export const PERCENT_SCALE = 100;

export function allocate(total: number, weights: Record<string, number>, order: string[]): Record<string, number> {
  const people = [...order.filter((p) => p in weights), ...Object.keys(weights).filter((p) => !order.includes(p))];
  if (people.length === 0) return {};
  if (total === 0) return Object.fromEntries(people.map((p) => [p, 0]));
  const whole = people.reduce((sum, p) => sum + Math.max(0, weights[p]), 0);
  if (whole <= 0) return allocate(total, Object.fromEntries(people.map((p) => [p, 1])), people);
  const shares: Record<string, number> = {};
  const remainders: { rest: number; i: number; person: string }[] = [];
  people.forEach((person, i) => {
    const exact = total * Math.max(0, weights[person]);
    const share = Math.floor(exact / whole);
    shares[person] = share;
    remainders.push({ rest: exact - share * whole, i, person });
  });
  let left = total - Object.values(shares).reduce((a, b) => a + b, 0);
  remainders.sort((a, b) => b.rest - a.rest || a.i - b.i);
  for (const r of remainders) {
    if (left <= 0) break;
    shares[r.person] += 1;
    left -= 1;
  }
  return shares;
}

export function equalSplit(total: number, participants: string[]): Record<string, number> {
  const people = [...new Set(participants)];
  return allocate(total, Object.fromEntries(people.map((p) => [p, 1])), people);
}

/** Percentages kept to hundredths, as the backend takes them: their total, in hundredths of a percent. */
export function percentTotal(percents: Record<string, number>): number {
  return Object.values(percents).reduce((sum, v) => sum + Math.round(v * PERCENT_SCALE), 0);
}

export function percentSplit(total: number, percents: Record<string, number>, order: string[]): Record<string, number> {
  const scaled = Object.fromEntries(
    Object.entries(percents).filter(([, v]) => v > 0).map(([p, v]) => [p, Math.round(v * PERCENT_SCALE)]),
  );
  return allocate(total, scaled, order);
}

export interface SplitItem {
  name: string;
  priceCents: number;
  memberIds: string[];
}

/** Each person's own items (shared ones split among whoever had them), plus tax and tip in proportion. */
export function itemSplit(items: SplitItem[], taxCents: number, tipCents: number, order: string[]): Record<string, number> {
  const own: Record<string, number> = {};
  for (const item of items) {
    if (item.memberIds.length === 0) continue;
    for (const [person, cents] of Object.entries(equalSplit(item.priceCents, item.memberIds))) {
      own[person] = (own[person] ?? 0) + cents;
    }
  }
  const extras = allocate(taxCents + tipCents, own, order);
  return Object.fromEntries(Object.entries(own).map(([p, c]) => [p, c + (extras[p] ?? 0)]));
}

export function sumCents(values: Record<string, number> | number[]): number {
  return (Array.isArray(values) ? values : Object.values(values)).reduce((a, b) => a + b, 0);
}

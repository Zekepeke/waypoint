"use client";

import { createContext, useContext, type ReactNode } from "react";

import Icon from "@/components/Icon";
import type { CostKey, ExpenseCategory } from "@/lib/budget";
import { memberInitial } from "@/lib/memberDisplay";

// Members' colors on the budget, the home page's tones (the map's pins use brighter ones to stand out on it). In
// member order, so people on a trip each get a different one.
const AVATAR_TONES: { bg: string; fg: string }[] = [
  { bg: "var(--palette-pine-700)", fg: "var(--palette-paper-light)" },
  { bg: "var(--palette-terracotta)", fg: "var(--palette-paper-light)" },
  { bg: "var(--palette-sun)", fg: "var(--palette-pine-900)" },
  { bg: "var(--palette-ink-soft)", fg: "var(--palette-paper-light)" },
  { bg: "var(--palette-terracotta-100)", fg: "var(--palette-terracotta-900)" },
  { bg: "var(--palette-sage)", fg: "var(--palette-pine-900)" },
];

/** The trip's members in order (the Budget page provides it), so each gets their own tone. */
export const MemberOrder = createContext<string[]>([]);

export function avatarTone(uid: string, order: string[] = []): { bg: string; fg: string } {
  const at = order.indexOf(uid);
  if (at >= 0) return AVATAR_TONES[at % AVATAR_TONES.length];
  let hash = 0;
  for (const ch of uid) hash = (hash * 31 + ch.charCodeAt(0)) | 0;
  return AVATAR_TONES[Math.abs(hash) % AVATAR_TONES.length];
}

function Line({ d, size = 18 }: { d: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}

export const BAG = "M6 7h12l1 13H5zM9 7a3 3 0 0 1 6 0";
export const RECEIPT = "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6M9 16h3";
export const WALLET = "M3 7h15a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3H3zM3 7l12-3v3M16 13h2";
export const USERS = "M16 20v-1a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v1M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 20v-1a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8";
export const SWAP = "M7 7h13l-3-3M17 17H4l3 3";

/** Each kind of cost's color (budget.css --cat-*) and icon: the estimate's lines and the expenses' categories. */
export const COST_STYLE: Record<CostKey, { color: string; icon: ReactNode; short: string }> = {
  flights: { color: "var(--cat-flights)", icon: <Icon name="plane" size={18} />, short: "Getting there" },
  side_trips: { color: "var(--cat-flights)", icon: <Icon name="plane" size={18} />, short: "Side trips" },
  lodging: { color: "var(--cat-lodging)", icon: <Icon name="bed" size={18} />, short: "Stays" },
  food: { color: "var(--cat-food)", icon: <Icon name="utensils" size={18} />, short: "Food" },
  activities: { color: "var(--cat-activities)", icon: <Icon name="sparkles" size={18} />, short: "Activities" },
  transit: { color: "var(--cat-transit)", icon: <Icon name="car" size={18} />, short: "Getting around" },
};

/** A category's soft tile: a tint from the home page's palette behind its icon. */
export const CATEGORY_TILE: Record<ExpenseCategory, { bg: string; fg: string }> = {
  food: { bg: "var(--palette-sun-100)", fg: "var(--palette-sun-900)" },
  lodging: { bg: "var(--palette-terracotta-100)", fg: "var(--palette-terracotta)" },
  transport: { bg: "var(--palette-paper-deep)", fg: "var(--palette-ink-soft)" },
  activities: { bg: "var(--palette-pine-100)", fg: "var(--palette-pine-700)" },
  shopping: { bg: "var(--palette-paper-deep)", fg: "var(--palette-ink-soft)" },
  other: { bg: "var(--palette-paper-deep)", fg: "var(--palette-ink-soft)" },
};

export const CATEGORY_STYLE: Record<ExpenseCategory, { color: string; icon: ReactNode }> = {
  food: { color: "var(--cat-food)", icon: <Icon name="utensils" size={18} /> },
  lodging: { color: "var(--cat-lodging)", icon: <Icon name="bed" size={18} /> },
  transport: { color: "var(--cat-transit)", icon: <Icon name="car" size={18} /> },
  activities: { color: "var(--cat-activities)", icon: <Icon name="sparkles" size={18} /> },
  shopping: { color: "var(--palette-ink-soft)", icon: <Line d={BAG} /> },
  other: { color: "var(--palette-ink-faint)", icon: <Line d={RECEIPT} /> },
};

export function Glyph({ d, size }: { d: string; size?: number }) {
  return <Line d={d} size={size} />;
}

/** A member's initial on their tone from the site's palette. */
export function Avatar({ uid, name, size = 32, title }: { uid: string; name: string; size?: number; title?: string }) {
  const tone = avatarTone(uid, useContext(MemberOrder));
  return (
    <span className="bg-avatar" title={title ?? name}
      style={{ width: size, height: size, background: tone.bg, color: tone.fg, fontSize: size * 0.4 }}>
      {memberInitial(name || "?")}
    </span>
  );
}

export function AvatarStack({ people, size = 30, max = 5 }: { people: { uid: string; name: string }[]; size?: number; max?: number }) {
  const shown = people.slice(0, max);
  const more = people.length - shown.length;
  return (
    <span className="bg-avatars" aria-label={people.map((p) => p.name).join(", ")}>
      {shown.map((p) => <Avatar key={p.uid} uid={p.uid} name={p.name} size={size} />)}
      {more > 0 && (
        <span className="bg-avatar" style={{ width: size, height: size, background: "var(--palette-paper-deep)", color: "var(--palette-ink)", fontSize: size * 0.36 }}>
          +{more}
        </span>
      )}
    </span>
  );
}

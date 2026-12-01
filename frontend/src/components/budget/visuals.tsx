"use client";

import type { ReactNode } from "react";

import Icon from "@/components/Icon";
import type { CostKey, ExpenseCategory } from "@/lib/budget";
import { memberColor, memberInitial } from "@/lib/memberDisplay";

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

/** A member's initial on their color (the same color as their pin on the map). */
export function Avatar({ uid, name, size = 32, title }: { uid: string; name: string; size?: number; title?: string }) {
  return (
    <span className="bg-avatar" title={title ?? name}
      style={{ width: size, height: size, background: memberColor(uid), fontSize: size * 0.4 }}>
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
        <span className="bg-avatar" style={{ width: size, height: size, background: "var(--palette-ink-faint)", fontSize: size * 0.36 }}>
          +{more}
        </span>
      )}
    </span>
  );
}

"use client";

import { useState } from "react";

import { Button } from "@/components/ui";
import type { PinnedItem } from "@/lib/api";
import { formatPlanDate, formatTimeRange } from "@/lib/tripAdapter";

export interface FlaggedPinnedItemsProps {
  /** The trip's pinned items; only those flagged (outside the trip's dates) are listed. */
  items: PinnedItem[];
  canEdit: boolean;
  onRemove: (item: PinnedItem) => Promise<void>;
}

/**
 * Pinned items left outside the trip's dates by a date change: they have no stop in the plan, so they're listed here
 * for the traveler to remove (or to bring back by changing the dates again).
 */
export default function FlaggedPinnedItems({ items, canEdit, onRemove }: FlaggedPinnedItemsProps) {
  const [removing, setRemoving] = useState<string | null>(null);
  const flagged = items.filter((item) => item.flagged);
  if (flagged.length === 0) return null;

  return (
    <section className="wp-alert wp-alert--warning flex flex-col gap-2" aria-label="Pinned events outside your trip dates">
      <p className="font-semibold">
        {flagged.length === 1
          ? "1 pinned event is outside your trip dates."
          : `${flagged.length} pinned events are outside your trip dates.`}
      </p>
      <ul className="flex flex-col gap-1.5">
        {flagged.map((item) => (
          <li key={item.id} className="flex flex-wrap items-center justify-between gap-2">
            <span className="min-w-0">
              <span className="font-semibold">{item.title}</span>
              <span className="text-(color:--color-text-secondary)">
                {" "}
                · {formatPlanDate(item.date)}, {formatTimeRange(item.startTime, item.endTime)}
              </span>
            </span>
            {canEdit && (
              <Button
                size="sm"
                variant="secondary"
                loading={removing === item.id}
                onClick={async () => {
                  setRemoving(item.id);
                  try {
                    await onRemove(item);
                  } finally {
                    setRemoving(null);
                  }
                }}
              >
                Remove
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

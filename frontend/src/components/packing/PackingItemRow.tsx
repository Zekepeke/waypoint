"use client";

import type { DropdownOption } from "@/components/Dropdown";
import { UNASSIGNED } from "@/components/packing/PackingItemForm";
import { EVERYONE, isPacked, type PackingItem, type PackingMember } from "@/lib/packing";
import { memberColor, memberInitial } from "@/lib/memberDisplay";

interface PackingItemRowProps {
  item: PackingItem;
  myUid: string | null;
  assigneeOptions: DropdownOption[];
  /** The trip's members, to show who has packed their copy of an item for everyone. */
  members: readonly PackingMember[];
  onToggle: (packed: boolean) => void;
  onAssign: (assignee: string | null) => void;
  onEdit: () => void;
  onRemove: () => void;
}

/** One item: check it off, see why it was suggested, change who brings it, edit or remove it. */
function PackedBy({ item, members }: { item: PackingItem; members: readonly PackingMember[] }) {
  const packers = members.filter((m) => m.uid in item.packedBy);
  if (members.length < 2) return null;
  const names = packers.map((m) => m.username ?? "Trip member");
  return (
    <span
      className="flex items-center gap-1"
      title={packers.length ? `Packed by ${names.join(", ")}` : "Nobody has packed theirs yet"}
    >
      <span className="sr-only">{packers.length ? `Packed by ${names.join(", ")}.` : "Nobody has packed theirs yet."}</span>
      <span className="font-mono text-[11px] text-muted" aria-hidden="true">
        {packers.length}/{members.length}
      </span>
      <span className="flex -space-x-1.5" aria-hidden="true">
        {packers.slice(0, 4).map((m) => (
          <span
            key={m.uid}
            className="inline-flex h-5 w-5 items-center justify-center rounded-full border border-panel text-[10px] font-bold text-white"
            style={{ background: memberColor(m.uid) }}
          >
            {memberInitial(m.username ?? "?")}
          </span>
        ))}
      </span>
    </span>
  );
}

export default function PackingItemRow({ item, myUid, assigneeOptions, members, onToggle, onAssign, onEdit, onRemove }: PackingItemRowProps) {
  const packed = isPacked(item, myUid);
  const checkboxId = `packing-${item.id}`;
  const forEveryone = item.assignee === EVERYONE;

  return (
    <li className="group flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5 border-b border-border/70 last:border-b-0">
      <input
        id={checkboxId}
        type="checkbox"
        checked={packed}
        onChange={(e) => onToggle(e.target.checked)}
        className="h-5 w-5 shrink-0 cursor-pointer accent-amber"
      />
      <label htmlFor={checkboxId} className="flex-1 min-w-[10rem] cursor-pointer">
        <span className={`text-sm font-semibold ${packed ? "text-muted line-through" : "text-ink"}`}>
          {item.name}
          {item.quantity > 1 && <span className="ml-1.5 font-mono text-xs text-muted">×{item.quantity}</span>}
        </span>
        {item.reason && <span className="block text-xs text-muted mt-0.5">{item.reason}</span>}
        {forEveryone && <span className="sr-only">Everyone brings their own; this is your copy.</span>}
      </label>
      <div className="flex items-center gap-1.5 ml-auto">
        {forEveryone && <PackedBy item={item} members={members} />}
        {/* The browser's own arrow sits against the edge and differs by browser; this one is centered in its own space. */}
        <div className="relative">
          <select
            aria-label={`Who's bringing ${item.name}`}
            value={item.assignee ?? UNASSIGNED}
            onChange={(e) => onAssign(e.target.value === UNASSIGNED ? null : e.target.value)}
            className="appearance-none w-[9.5rem] truncate rounded-full border border-border bg-panel py-1.5 pl-3.5 pr-8 text-xs font-semibold leading-tight text-ink cursor-pointer hover:border-amber focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber transition-colors"
          >
            {assigneeOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <svg
            width="12"
            height="12"
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            aria-hidden="true"
            className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted"
          >
            <path d="M4 6l4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </div>
        <button
          type="button"
          onClick={onEdit}
          aria-label={`Edit ${item.name}`}
          className="rounded-lg p-1.5 text-muted hover:text-ink hover:bg-surface-muted border-0 bg-transparent cursor-pointer"
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
            <path d="M11.5 2.5l2 2L6 12H4v-2l7.5-7.5z" strokeLinejoin="round" />
          </svg>
        </button>
        <button
          type="button"
          onClick={onRemove}
          aria-label={`Remove ${item.name}`}
          className="rounded-lg p-1.5 text-muted hover:text-(--color-error) hover:bg-surface-muted border-0 bg-transparent cursor-pointer"
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
            <path d="M4 4l8 8M12 4l-8 8" strokeLinecap="round" />
          </svg>
        </button>
      </div>
    </li>
  );
}

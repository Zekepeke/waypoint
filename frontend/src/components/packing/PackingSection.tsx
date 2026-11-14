"use client";

import { useState } from "react";

import type { DropdownOption } from "@/components/Dropdown";
import PackingItemRow from "@/components/packing/PackingItemRow";
import { isPacked, type AssigneeSection, type PackingItem, type PackingMember } from "@/lib/packing";
import { memberColor, memberInitial } from "@/lib/memberDisplay";

interface PackingSectionProps {
  section: AssigneeSection;
  myUid: string | null;
  assigneeOptions: DropdownOption[];
  members: readonly PackingMember[];
  onToggle: (item: PackingItem, packed: boolean) => void;
  onAssign: (item: PackingItem, assignee: string | null) => void;
  onEdit: (item: PackingItem) => void;
  onRemove: (item: PackingItem) => void;
}

const BLURBS: Record<string, string> = {
  everyone: "Each person packs their own. Checking one off counts for you only.",
  unassigned: "Shared things nobody has claimed yet. Pick who's bringing each one.",
};

function SectionBadge({ section }: { section: AssigneeSection }) {
  if (section.member) {
    const name = section.member.username ?? "?";
    return (
      <span className="wp-avatar shrink-0" style={{ background: memberColor(section.member.uid), color: "#fff" }} aria-hidden="true">
        {memberInitial(name)}
      </span>
    );
  }
  return (
    <span className="wp-avatar shrink-0" aria-hidden="true">
      {section.key === "everyone" ? (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6">
          <circle cx="5.5" cy="5.5" r="2.2" />
          <circle cx="11" cy="6" r="1.8" />
          <path d="M1.5 13c.4-2.4 2-3.6 4-3.6s3.6 1.2 4 3.6M10 9.6c1.9 0 3.2 1 3.6 3" strokeLinecap="round" />
        </svg>
      ) : (
        "?"
      )}
    </span>
  );
}

/** Everything one person (or everyone, or nobody yet) is bringing, by category. */
export default function PackingSection({
  section, myUid, assigneeOptions, members, onToggle, onAssign, onEdit, onRemove,
}: PackingSectionProps) {
  const items = section.groups.flatMap((g) => g.items);
  const packed = items.filter((i) => isPacked(i, myUid)).length;
  const headingId = `packing-section-${section.key}`;
  const bodyId = `${headingId}-items`;
  const allPacked = section.count > 0 && packed === section.count;
  // A section that's all packed folds away on its own (until someone unchecks something); opening or closing it by
  // hand sticks.
  const [openByHand, setOpenByHand] = useState<boolean | null>(null);
  const open = openByHand ?? !allPacked;

  return (
    <section aria-labelledby={headingId} className="rounded-xl border border-border bg-panel">
      <header className="flex items-center gap-3 px-4 sm:px-5 py-3 border-b border-border">
        <SectionBadge section={section} />
        <div className="flex-1 min-w-0">
          <h2 id={headingId} className="font-display text-base font-bold text-ink truncate">
            {section.label}
          </h2>
          {BLURBS[section.key] && <p className="text-xs text-muted">{BLURBS[section.key]}</p>}
        </div>
        <p className={`font-mono text-xs shrink-0 ${allPacked ? "text-amber font-bold" : "text-muted"}`}>
          {section.count === 0 ? "Nothing yet" : allPacked ? "All packed" : `${packed}/${section.count} packed`}
        </p>
        {section.count > 0 && (
          <button
            type="button"
            onClick={() => setOpenByHand(!open)}
            aria-expanded={open}
            aria-controls={bodyId}
            aria-label={open ? `Collapse ${section.label}` : `Expand ${section.label}`}
            className="rounded-lg p-1 text-muted hover:text-ink hover:bg-surface-muted border-0 bg-transparent cursor-pointer"
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"
              className={`transition-transform ${open ? "rotate-180" : ""}`}>
              <path d="M4 6l4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        )}
      </header>
      {section.count > 0 && !open ? null : section.count === 0 ? (
        <p className="px-4 sm:px-5 py-3 text-xs text-muted">
          {section.isMe ? "Nothing assigned to you yet. Claim something from the list." : "Nothing assigned yet."}
        </p>
      ) : (
        <div id={bodyId} className="px-4 sm:px-5 pb-2">
          {section.groups.map((group) => (
            <div key={group.category} className="pt-3">
              <h3 className="wp-label text-muted">{group.category}</h3>
              <ul className="mt-1">
                {group.items.map((item) => (
                  <PackingItemRow
                    key={item.id}
                    item={item}
                    myUid={myUid}
                    assigneeOptions={assigneeOptions}
                    members={members}
                    onToggle={(value) => onToggle(item, value)}
                    onAssign={(value) => onAssign(item, value)}
                    onEdit={() => onEdit(item)}
                    onRemove={() => onRemove(item)}
                  />
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

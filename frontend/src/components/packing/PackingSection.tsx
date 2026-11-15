"use client";

import { useState } from "react";

import type { DropdownOption } from "@/components/Dropdown";
import Icon from "@/components/Icon";
import PackingItemForm from "@/components/packing/PackingItemForm";
import PackingItemRow from "@/components/packing/PackingItemRow";
import {
  EVERYONE,
  isPacked,
  type AssigneeSection,
  type CategoryGroup,
  type PackingItem,
  type PackingItemInput,
  type PackingMember,
} from "@/lib/packing";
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
  /** Add an item to this section (it goes to the section's person, Everyone, the group's section, or nobody). */
  onAdd: (item: PackingItemInput) => Promise<boolean>;
  /** Ask to delete the section with everything in it (only for sections that can be: see `deletable`). */
  onDelete: () => void;
  /** Ask to delete one category's block from this section, with its items. */
  onDeleteCategory: (group: CategoryGroup) => void;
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
  if (section.custom) {
    return (
      <span className="wp-avatar shrink-0" aria-hidden="true">
        <Icon name="luggage" size={14} />
      </span>
    );
  }
  return (
    <span className="wp-avatar shrink-0" aria-hidden="true">
      {section.key === EVERYONE ? (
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

const headerButton =
  "inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-semibold text-muted hover:text-ink hover:bg-surface-muted border-0 bg-transparent cursor-pointer transition-colors";

/** One section of the list: what one person, everyone, one of the group's own sections, or nobody yet is bringing,
 * in a block of its own per category. It folds away (smoothly) and can take new items of its own. */
export default function PackingSection({
  section, myUid, assigneeOptions, members, onToggle, onAssign, onEdit, onRemove, onAdd, onDelete, onDeleteCategory,
}: PackingSectionProps) {
  const items = section.groups.flatMap((g) => g.items);
  const packed = items.filter((i) => isPacked(i, myUid)).length;
  const headingId = `packing-section-${section.key}`;
  const bodyId = `${headingId}-items`;
  const allPacked = section.count > 0 && packed === section.count;
  // A section that's all packed folds away on its own (until someone unchecks something); opening or closing it by
  // hand sticks.
  const [openByHand, setOpenByHand] = useState<boolean | null>(null);
  const [adding, setAdding] = useState(false);
  const open = adding || (openByHand ?? !allPacked);
  // What an item added here is assigned to.
  const assignee = section.key === "unassigned" ? null : section.key;

  const emptyText = section.isMe
    ? "Nothing assigned to you yet. Add something, or claim it from the list."
    : section.custom
      ? "Nothing here yet. Add something, or move items here from the list."
      : "Nothing assigned yet.";

  return (
    <section aria-labelledby={headingId} className="rounded-2xl border border-border bg-panel shadow-xs overflow-hidden">
      <header className="flex items-center gap-3 px-4 sm:px-5 py-3.5">
        <SectionBadge section={section} />
        <div className="flex-1 min-w-0">
          <h2 id={headingId} className="font-display text-base font-bold text-ink truncate">
            {section.label}
          </h2>
          {BLURBS[section.key] && <p className="text-xs text-muted">{BLURBS[section.key]}</p>}
        </div>
        <p className={`hidden sm:block font-mono text-xs shrink-0 ${allPacked ? "text-amber font-bold" : "text-muted"}`}>
          {section.count === 0 ? "Nothing yet" : allPacked ? "All packed" : `${packed}/${section.count} packed`}
        </p>
        <div className="flex items-center gap-0.5 shrink-0">
          <button
            type="button"
            onClick={() => setAdding(true)}
            aria-label={`Add an item to ${section.label}`}
            className={headerButton}
          >
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              <path d="M8 3v10M3 8h10" strokeLinecap="round" />
            </svg>
            <span className="hidden sm:inline">Add</span>
          </button>
          {section.deletable && (
            <button
              type="button"
              onClick={onDelete}
              aria-label={`Delete ${section.label}`}
              className={`${headerButton} hover:text-(--color-error)`}
            >
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
                <path d="M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.5h6.6L12 4M6.8 6.5v5M9.2 6.5v5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          )}
          {section.count > 0 && (
            <button
              type="button"
              onClick={() => {
                setAdding(false);
                setOpenByHand(!open);
              }}
              aria-expanded={open}
              aria-controls={bodyId}
              aria-label={open ? `Collapse ${section.label}` : `Expand ${section.label}`}
              className={headerButton}
            >
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"
                className={`transition-transform duration-300 motion-reduce:transition-none ${open ? "rotate-180" : ""}`}>
                <path d="M4 6l4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          )}
        </div>
      </header>

      {/* Grows and shrinks to fit what's in it: rows from 0fr to 1fr animate the height without measuring it. */}
      <div
        id={bodyId}
        className={`grid transition-[grid-template-rows] duration-300 ease-out motion-reduce:transition-none ${
          open || section.count === 0 ? "grid-rows-[1fr]" : "grid-rows-[0fr]"
        }`}
        inert={!open && section.count > 0}
      >
        <div className="min-h-0 overflow-hidden">
          <div className="border-t border-border px-4 sm:px-5 py-4 flex flex-col gap-3">
            {adding && (
              <div className="rounded-xl border border-amber/40 bg-(--color-sun-subtle) p-3 sm:p-4">
                <PackingItemForm
                  inline
                  fixedAssignee
                  autoFocus
                  assigneeOptions={assigneeOptions}
                  initial={{ name: "", category: "Misc", quantity: 1, assignee }}
                  submitLabel={`Add to ${section.label}`}
                  onCancel={() => setAdding(false)}
                  onSubmit={async (item) => {
                    const ok = await onAdd({ ...item, assignee });
                    if (ok) setAdding(false);
                    return ok;
                  }}
                />
              </div>
            )}
            {section.count === 0
              ? !adding && <p className="text-xs text-muted">{emptyText}</p>
              : section.groups.map((group) => (
                  <div key={group.category} className="rounded-xl border border-border/70 bg-ground/40 px-3 sm:px-4 pt-3 pb-1">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="wp-label text-muted">{group.category}</h3>
                      <div className="flex items-center gap-1">
                        <span className="font-mono text-[11px] text-muted">
                          {group.items.filter((i) => isPacked(i, myUid)).length}/{group.items.length}
                        </span>
                        <button
                          type="button"
                          onClick={() => onDeleteCategory(group)}
                          aria-label={`Delete ${group.category} from ${section.label}`}
                          className="rounded-md p-1 text-muted hover:text-(--color-error) hover:bg-surface-muted border-0 bg-transparent cursor-pointer transition-colors"
                        >
                          <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
                            <path d="M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.5h6.6L12 4M6.8 6.5v5M9.2 6.5v5" strokeLinecap="round" strokeLinejoin="round" />
                          </svg>
                        </button>
                      </div>
                    </div>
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
        </div>
      </div>
    </section>
  );
}

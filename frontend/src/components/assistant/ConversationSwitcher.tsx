"use client";

import React, { useEffect, useRef, useState } from "react";
import { Button, Modal } from "@/components/ui";
import type { AssistantConversation } from "@/lib/assistant";

export type ConversationSwitcherProps = {
  conversations: AssistantConversation[];
  /** The saved conversations haven't arrived yet (none stored on this device either). */
  listLoading?: boolean;
  /** null: a new conversation, not saved until its first question. */
  activeId: string | null;
  /** While an answer streams or a conversation loads: switching, renaming and deleting wait. */
  disabled: boolean;
  onSelect: (id: string | null) => void;
  /** The pointer or focus reached a saved conversation: load it ahead of the click. */
  onPreview?: (id: string) => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
};

function Icon({ children, size = 16 }: { children: React.ReactNode; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {children}
    </svg>
  );
}

const pencil = (
  <>
    <path d="M12 20h9" />
    <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
  </>
);
const trash = (
  <>
    <path d="M3 6h18" />
    <path d="M8 6V4h8v2" />
    <path d="M19 6l-1 14H6L5 6" />
  </>
);

const title = (c: AssistantConversation) => c.title || "Untitled conversation";

/** The current conversation's name, a button to start a new one, and the saved ones (rename or delete each). */
export default function ConversationSwitcher({
  conversations,
  listLoading = false,
  activeId,
  disabled,
  onSelect,
  onPreview,
  onRename,
  onDelete,
}: ConversationSwitcherProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [deleting, setDeleting] = useState<AssistantConversation | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const active = conversations.find((c) => c.id === activeId) ?? null;

  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
        setRenamingId(null);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopPropagation(); // closes the menu (or the rename), not the assistant
      if (renamingId) setRenamingId(null);
      else setMenuOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [menuOpen, renamingId]);

  const startRename = (c: AssistantConversation) => {
    setRenamingId(c.id);
    setDraftTitle(c.title);
  };

  const saveRename = (c: AssistantConversation) => {
    const next = draftTitle.trim();
    if (next && next !== c.title) onRename(c.id, next);
    setRenamingId(null);
  };

  return (
    <div className="space-y-2">
      <p className="truncate text-sm font-semibold text-ink" title={active ? title(active) : undefined}>
        {active ? title(active) : <span className="font-normal text-muted">New conversation</span>}
      </p>

      <div className="flex items-center gap-2">
        <Button
          variant="secondary"
          size="sm"
          className="shrink-0 whitespace-nowrap"
          disabled={disabled}
          onClick={() => onSelect(null)}
          title="Start a new conversation"
        >
          <Icon size={14}>
            <path d="M12 5v14M5 12h14" />
          </Icon>
          New conversation
        </Button>

        {(conversations.length > 0 || listLoading) && (
          <div className="wp-select" ref={menuRef}>
            <Button
              variant="ghost"
              size="sm"
              className="whitespace-nowrap"
              disabled={disabled}
              aria-haspopup="true"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((isOpen) => !isOpen)}
            >
              Past conversations
              <Icon size={14}>
                <path d="M6 9l6 6 6-6" />
              </Icon>
            </Button>

            {menuOpen && (
              <div className="wp-dropdown wp-select-menu !left-auto right-0 !w-72 max-h-72 overflow-y-auto !p-1.5">
                {conversations.length === 0 && (
                  <p className="wp-meta inline-flex items-center gap-2 px-3 py-2">
                    <span className="wp-spinner" aria-hidden="true" /> Loading past conversations…
                  </p>
                )}
                <ul className="space-y-1" aria-label="Past conversations">
                  {conversations.map((c) => {
                    const current = c.id === activeId;
                    return (
                      <li
                        key={c.id}
                        className={`group flex items-center gap-1 rounded-(--radius-sm) pr-1 transition-colors ${
                          current ? "bg-(--color-accent-subtle)" : "hover:bg-surface-muted"
                        }`}
                      >
                        {renamingId === c.id ? (
                          <form
                            className="flex flex-1 items-center gap-1 py-1 pl-1"
                            onSubmit={(event) => {
                              event.preventDefault();
                              saveRename(c);
                            }}
                          >
                            <input
                              className="wp-control !min-h-8 flex-1 !py-1 text-sm"
                              aria-label="Conversation name"
                              value={draftTitle}
                              maxLength={80}
                              autoFocus
                              onChange={(event) => setDraftTitle(event.target.value)}
                            />
                            <button type="submit" className="wp-icon-button" aria-label="Save name" title="Save">
                              <Icon>
                                <path d="M5 12l5 5L20 7" />
                              </Icon>
                            </button>
                          </form>
                        ) : (
                          <>
                            <button
                              type="button"
                              aria-current={current || undefined}
                              className={`min-w-0 flex-1 cursor-pointer truncate border-0 bg-transparent px-3 py-2 text-left text-sm ${
                                current ? "font-semibold text-(--color-accent)" : "text-ink"
                              }`}
                              title={title(c)}
                              onPointerEnter={() => onPreview?.(c.id)}
                              onFocus={() => onPreview?.(c.id)}
                              onClick={() => {
                                setMenuOpen(false);
                                if (!current) onSelect(c.id);
                              }}
                            >
                              {title(c)}
                            </button>
                            <button
                              type="button"
                              className="wp-icon-button !h-8 !w-8 shrink-0"
                              onClick={() => startRename(c)}
                              aria-label={`Rename ${title(c)}`}
                              title="Rename"
                            >
                              <Icon size={15}>{pencil}</Icon>
                            </button>
                            <button
                              type="button"
                              className="wp-icon-button !h-8 !w-8 shrink-0 hover:!text-(--color-error)"
                              onClick={() => {
                                setMenuOpen(false);
                                setDeleting(c);
                              }}
                              aria-label={`Delete ${title(c)}`}
                              title="Delete"
                            >
                              <Icon size={15}>{trash}</Icon>
                            </button>
                          </>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>

      <Modal
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title="Delete this conversation?"
        description={deleting ? <>&ldquo;{title(deleting)}&rdquo; and its messages will be deleted. This can&apos;t be undone.</> : null}
        footer={
          <>
            <Button variant="secondary" onClick={() => setDeleting(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                if (deleting) onDelete(deleting.id);
                setDeleting(null);
              }}
            >
              Delete
            </Button>
          </>
        }
      />
    </div>
  );
}

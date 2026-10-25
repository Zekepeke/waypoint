"use client";

import React, { useState } from "react";
import type { AssistantConversation } from "@/lib/assistant";

export type ConversationSwitcherProps = {
  conversations: AssistantConversation[];
  /** null: a new conversation, not saved until its first question. */
  activeId: string | null;
  disabled: boolean;
  onSelect: (id: string | null) => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
};

export default function ConversationSwitcher({
  conversations,
  activeId,
  disabled,
  onSelect,
  onRename,
  onDelete,
}: ConversationSwitcherProps) {
  const [renaming, setRenaming] = useState<string | null>(null);
  const active = conversations.find((c) => c.id === activeId) ?? null;

  if (renaming !== null && active) {
    return (
      <form
        className="flex items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          const title = renaming.trim();
          if (title) onRename(active.id, title);
          setRenaming(null);
        }}
      >
        <input
          className="wp-control flex-1 text-sm"
          value={renaming}
          maxLength={80}
          autoFocus
          aria-label="Conversation name"
          onChange={(event) => setRenaming(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.stopPropagation();
              setRenaming(null);
            }
          }}
        />
        <button type="submit" className="wp-button wp-button--secondary wp-button--sm">
          Save
        </button>
      </form>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <label className="sr-only" htmlFor="assistant-conversation">
        Conversation
      </label>
      <select
        id="assistant-conversation"
        className="wp-control flex-1 min-w-0 text-sm"
        value={activeId ?? ""}
        disabled={disabled}
        onChange={(event) => onSelect(event.target.value || null)}
      >
        <option value="">New conversation</option>
        {conversations.map((c) => (
          <option key={c.id} value={c.id}>
            {c.title || "Untitled conversation"}
          </option>
        ))}
      </select>
      {active && (
        <>
          <button
            type="button"
            className="wp-icon-button text-xs text-muted hover:text-ink"
            disabled={disabled}
            onClick={() => setRenaming(active.title)}
            title="Rename this conversation"
            aria-label="Rename this conversation"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M12 20h9" />
              <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
            </svg>
          </button>
          <button
            type="button"
            className="wp-icon-button text-xs text-muted hover:text-ink"
            disabled={disabled}
            onClick={() => {
              if (window.confirm("Delete this conversation? This can't be undone.")) onDelete(active.id);
            }}
            title="Delete this conversation"
            aria-label="Delete this conversation"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M3 6h18" />
              <path d="M8 6V4h8v2" />
              <path d="M19 6l-1 14H6L5 6" />
            </svg>
          </button>
        </>
      )}
    </div>
  );
}

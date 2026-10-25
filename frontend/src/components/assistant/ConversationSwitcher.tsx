"use client";

import React, { useState } from "react";
import Dropdown from "@/components/Dropdown";
import { Button, Input } from "@/components/ui";
import type { AssistantConversation } from "@/lib/assistant";

export type ConversationSwitcherProps = {
  conversations: AssistantConversation[];
  /** null: a new conversation, not saved until its first question. */
  activeId: string | null;
  /** While an answer streams or a conversation loads: switching, renaming and deleting wait. */
  disabled: boolean;
  onSelect: (id: string | null) => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
};

const NEW = "new";

function PencilIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 20h9" />
      <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
    </svg>
  );
}

function TrashIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M3 6h18" />
      <path d="M8 6V4h8v2" />
      <path d="M19 6l-1 14H6L5 6" />
    </svg>
  );
}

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
        className="flex items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          const title = renaming.trim();
          if (title) onRename(active.id, title);
          setRenaming(null);
        }}
      >
        <Input
          label="Rename conversation"
          wrapperClassName="flex-1 min-w-0"
          value={renaming}
          maxLength={80}
          autoFocus
          onChange={(event) => setRenaming(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.stopPropagation();
              setRenaming(null);
            }
          }}
        />
        <Button type="submit" variant="secondary" size="sm">
          Save
        </Button>
      </form>
    );
  }

  const options = [
    { value: NEW, label: "New conversation" },
    ...conversations.map((c) => ({
      value: c.id,
      label: c.title || "Untitled conversation",
      meta: c.questionCount === 1 ? "1 question" : `${c.questionCount} questions`,
    })),
  ];

  return (
    <div className="flex items-end gap-1">
      <div className="flex-1 min-w-0">
        <Dropdown
          label="Conversation"
          options={options}
          value={activeId ?? NEW}
          onChange={(value) => {
            if (!disabled) onSelect(value === NEW ? null : value);
          }}
        />
      </div>
      {active && (
        <>
          <button
            type="button"
            className="wp-icon-button"
            disabled={disabled}
            onClick={() => setRenaming(active.title)}
            title="Rename this conversation"
            aria-label="Rename this conversation"
          >
            <PencilIcon />
          </button>
          <button
            type="button"
            className="wp-icon-button"
            disabled={disabled}
            onClick={() => {
              if (window.confirm("Delete this conversation? This can't be undone.")) onDelete(active.id);
            }}
            title="Delete this conversation"
            aria-label="Delete this conversation"
          >
            <TrashIcon />
          </button>
        </>
      )}
    </div>
  );
}

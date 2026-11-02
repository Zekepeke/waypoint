"use client";

import React, { useEffect, useRef } from "react";
import { Button, Textarea } from "@/components/ui";
import { ACCEPTED_FILES, MAX_FILES_PER_MESSAGE, type AssistantAttachment, type AssistantFileKind } from "@/lib/assistant";
import FileChip from "./FileChip";

export const MAX_QUESTION_CHARS = 2000;

/** A file the traveler picked for the next question: being sent and read, read (`attachment`), or refused. */
export type PendingFile = {
  key: string;
  filename: string;
  kind: AssistantFileKind | null;
  /** 0-1 while it's being sent; 1 while the backend reads it. */
  progress: number;
  attachment?: AssistantAttachment;
  error?: string;
};

export type ComposerProps = {
  draft: string;
  onDraftChange: (text: string) => void;
  onSend: () => void;
  /** An answer is on its way: the box stays editable, sending waits. */
  busy: boolean;
  /** Focus the box when this changes (the panel opening, another conversation, a suggestion picked). */
  focusKey: string;
  /** Files for the next question (Story 10), and adding or removing one. Without onAddFiles there's no + button. */
  files?: PendingFile[];
  onAddFiles?: (files: File[]) => void;
  onRemoveFile?: (key: string) => void;
};

export default function Composer({
  draft,
  onDraftChange,
  onSend,
  busy,
  focusKey,
  files = [],
  onAddFiles,
  onRemoveFile,
}: ComposerProps) {
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const pickerRef = useRef<HTMLInputElement>(null);
  const uploading = files.some((f) => !f.attachment && !f.error);
  const ready = files.some((f) => f.attachment);
  const canSend = !busy && !uploading && (draft.trim().length > 0 || ready);
  const full = files.filter((f) => !f.error).length >= MAX_FILES_PER_MESSAGE;
  const refused = files.filter((f) => f.error);

  useEffect(() => {
    boxRef.current?.focus();
  }, [focusKey]);

  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (canSend) onSend();
      }}
    >
      {files.length > 0 && (
        <div className="flex flex-wrap gap-1.5" aria-label="Files to share">
          {files.map((file) => (
            <FileChip
              key={file.key}
              filename={file.filename}
              kind={file.kind}
              progress={file.attachment || file.error ? null : file.progress}
              error={file.error ?? null}
              onRemove={onRemoveFile ? () => onRemoveFile(file.key) : undefined}
            />
          ))}
        </div>
      )}
      {refused.length > 0 && (
        <ul className="wp-helper wp-helper--error space-y-0.5" role="alert">
          {refused.map((file) => (
            <li key={file.key}>
              {file.filename}: {file.error}
            </li>
          ))}
        </ul>
      )}
      <div className="flex items-end gap-2">
        {onAddFiles && (
          <>
            <button
              type="button"
              className="wp-icon-button mb-1 shrink-0"
              aria-label="Share a file (image, PDF or calendar file)"
              title={full ? `Up to ${MAX_FILES_PER_MESSAGE} files a message` : "Share a booking, ticket, screenshot or calendar file"}
              disabled={full}
              onClick={() => pickerRef.current?.click()}
            >
              <svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
                <path d="M8 3v10M3 8h10" />
              </svg>
            </button>
            <input
              ref={pickerRef}
              type="file"
              className="hidden"
              accept={ACCEPTED_FILES}
              multiple
              data-testid="file-picker"
              onChange={(event) => {
                const picked = Array.from(event.target.files ?? []);
                event.target.value = ""; // the same file can be picked again after removing it
                if (picked.length) onAddFiles(picked);
              }}
            />
          </>
        )}
        <Textarea
          ref={boxRef}
          aria-label="Ask about this trip"
          wrapperClassName="flex-1 min-w-0"
          className="!min-h-[3.25rem] max-h-40 resize-none"
          rows={2}
          maxLength={MAX_QUESTION_CHARS}
          placeholder={ready ? "Ask about the file, or send it as is…" : "Ask about this trip…"}
          value={draft}
          onChange={(event) => onDraftChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              if (canSend) onSend();
            }
          }}
        />
        <Button type="submit" size="sm" loading={busy} disabled={!busy && !canSend}>
          Send
        </Button>
      </div>
    </form>
  );
}

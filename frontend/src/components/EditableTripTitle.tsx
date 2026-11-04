"use client";

import { useEffect, useRef, useState } from "react";

const MAX_TITLE_LENGTH = 100;

/** The trip's name, renamed in place: click it (or its pencil), type, Enter or click away to save, Esc to cancel. */
export default function EditableTripTitle({
  title,
  canEdit,
  onRename,
  textClassName = "font-display font-semibold leading-none",
  inputClassName = "w-[min(22rem,60vw)] font-display font-semibold leading-tight",
  editWith = "title",
  editing: controlledEditing,
  onEditingChange,
}: {
  title: string;
  canEdit: boolean;
  onRename?: (name: string) => Promise<void> | void;
  /** How the name reads (font, size); the editor matches it. */
  textClassName?: string;
  inputClassName?: string;
  /** What starts editing: the title itself (and its pencil), or only the pencil (when clicking the title
   * should do something else, like open the trip). Clicks on the pencil and the editor don't reach the parent. */
  editWith?: "title" | "pencil" | "external";
  /** "external": the pencil lives elsewhere; it starts editing by setting this (with `onEditingChange`). */
  editing?: boolean;
  onEditingChange?: (editing: boolean) => void;
}) {
  const [internalEditing, setInternalEditing] = useState(false);
  const editing = controlledEditing ?? internalEditing;
  const setEditing = (next: boolean) => {
    setInternalEditing(next);
    onEditingChange?.(next);
  };
  const [draft, setDraft] = useState(title);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (editing) inputRef.current?.select();
  }, [editing]);

  function start() {
    if (!canEdit || !onRename) return;
    setDraft(title);
    setError(null);
    setEditing(true);
  }

  async function save() {
    const name = draft.trim();
    if (!name) {
      setError("Give your trip a name.");
      return;
    }
    if (name === title) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      await onRename?.(name);
      setEditing(false);
      setError(null);
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Couldn't rename the trip. Please try again.");
    } finally {
      setSaving(false);
    }
  }

  if (editing) {
    return (
      <div className="relative min-w-0" onClick={(e) => e.stopPropagation()}>
        <input
          ref={inputRef}
          value={draft}
          maxLength={MAX_TITLE_LENGTH}
          disabled={saving}
          onChange={(e) => {
            setDraft(e.target.value);
            setError(null);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void save();
            } else if (e.key === "Escape") {
              setEditing(false);
              setError(null);
            }
          }}
          onBlur={() => {
            if (!saving) void save();
          }}
          aria-label="Trip name"
          aria-invalid={Boolean(error) || undefined}
          // Inline: theme.css is unlayered, so it beats Tailwind padding/min-height utilities on .wp-control.
          style={{ minHeight: 0, padding: "0.125rem 0.375rem", margin: "-0.125rem -0.375rem", font: "inherit" }}
          className={`${inputClassName} wp-control`}
        />
        {error && (
          <p role="alert" className="wp-helper wp-helper--error absolute left-0 top-full mt-1 whitespace-nowrap font-medium">
            {error}
          </p>
        )}
      </div>
    );
  }

  if (!canEdit || !onRename) {
    return <p className={`${textClassName} truncate`}>{title}</p>;
  }

  const pencil = (
    <svg
      width="13"
      height="13"
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
    >
      <path d="m13.5 3.5 3 3L7 16H4v-3L13.5 3.5Z" />
    </svg>
  );

  if (editWith === "external") {
    return <p className={`${textClassName} truncate`}>{title}</p>;
  }

  if (editWith === "pencil") {
    return (
      <span className="flex min-w-0 items-center gap-1.5">
        <span className={`${textClassName} truncate`}>{title}</span>
        <button
          type="button"
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            start();
          }}
          onKeyDown={(e) => e.stopPropagation()}
          title="Rename trip"
          aria-label={`Rename trip: ${title}`}
          className="wp-icon-button shrink-0"
        >
          {pencil}
        </button>
      </span>
    );
  }

  return (
    <button
      type="button"
      onClick={start}
      title="Rename trip"
      aria-label={`Rename trip: ${title}`}
      className="group flex min-w-0 items-center gap-1.5 bg-transparent border-0 p-0 cursor-text text-left"
    >
      <span className={`${textClassName} truncate group-hover:underline decoration-(color:--color-highlight) underline-offset-4`}>
        {title}
      </span>
      <svg
        width="13"
        height="13"
        viewBox="0 0 20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        className="shrink-0 text-(color:--color-text-secondary) opacity-60 group-hover:opacity-100 group-hover:text-(color:--color-accent) group-focus-visible:opacity-100 transition-opacity"
        aria-hidden="true"
      >
        <path d="m13.5 3.5 3 3L7 16H4v-3L13.5 3.5Z" />
      </svg>
    </button>
  );
}

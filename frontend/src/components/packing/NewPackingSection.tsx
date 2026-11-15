"use client";

import { useState, type FormEvent } from "react";

import { Button, Input } from "@/components/ui";

interface NewPackingSectionProps {
  /** Names already on the page (Everyone, members, the group's sections), to catch a repeat before asking the API. */
  takenNames: readonly string[];
  onCreate: (name: string) => Promise<boolean>;
}

/** "+ New section": a dashed button that opens into a name field, for a section of the group's own ("Camera gear"). */
export default function NewPackingSection({ takenNames, onCreate }: NewPackingSectionProps) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  function close() {
    setOpen(false);
    setName("");
    setError(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    const trimmed = name.trim().replace(/\s+/g, " ");
    if (!trimmed) return setError("Give the section a name.");
    if (trimmed.length > 40) return setError("Keep the name under 40 characters.");
    if (takenNames.some((taken) => taken.toLowerCase() === trimmed.toLowerCase())) {
      return setError("There's already a section with that name.");
    }
    setError(null);
    setSaving(true);
    const ok = await onCreate(trimmed);
    setSaving(false);
    if (ok) close();
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="flex items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-border bg-transparent px-4 py-4 text-sm font-semibold text-muted hover:text-ink hover:border-amber cursor-pointer transition-colors"
      >
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
          <path d="M8 3v10M3 8h10" strokeLinecap="round" />
        </svg>
        New section
      </button>
    );
  }

  return (
    <form
      onSubmit={submit}
      noValidate
      aria-label="New section"
      className="flex flex-wrap items-end gap-3 rounded-2xl border border-border bg-panel p-4 sm:p-5 shadow-xs"
    >
      <Input
        label="Section name"
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") close();
        }}
        placeholder="e.g. Camera gear, Car stuff, Beach bag"
        maxLength={40}
        error={error}
        autoFocus
        wrapperClassName="flex-1 min-w-[12rem]"
      />
      <div className="flex gap-2">
        <Button type="button" variant="secondary" onClick={close} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" loading={saving}>
          Create section
        </Button>
      </div>
    </form>
  );
}

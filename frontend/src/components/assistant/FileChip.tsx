"use client";

import React from "react";
import { cx } from "@/components/ui/cx";
import type { AssistantFileKind } from "@/lib/assistant";

/** A file being shared or already shared with a question: its kind, its name, and while it's being sent, how far
 * along it is or why it was refused. */
export type FileChipProps = {
  filename: string;
  kind: AssistantFileKind | null;
  /** 0-1 while it's uploading and being read. */
  progress?: number | null;
  error?: string | null;
  onRemove?: () => void;
};

function KindIcon({ kind }: { kind: AssistantFileKind | null }) {
  const common = { width: 13, height: 13, viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", strokeWidth: 1.6 };
  if (kind === "image") {
    return (
      <svg aria-hidden="true" {...common}>
        <rect x="2" y="3" width="12" height="10" rx="1.5" />
        <circle cx="6" cy="6.5" r="1.2" />
        <path d="m3 12 3.5-3.5 2.5 2.5 2-2 2 2" />
      </svg>
    );
  }
  if (kind === "calendar") {
    return (
      <svg aria-hidden="true" {...common}>
        <rect x="2.5" y="3.5" width="11" height="10" rx="1.5" />
        <path d="M2.5 6.5h11M5.5 2v3M10.5 2v3" />
      </svg>
    );
  }
  return (
    <svg aria-hidden="true" {...common}>
      <path d="M4 2h5l3 3v9H4z" />
      <path d="M9 2v3h3" />
    </svg>
  );
}

const KIND_LABEL: Record<AssistantFileKind, string> = { image: "Image", pdf: "PDF", calendar: "Calendar file" };

export default function FileChip({ filename, kind, progress = null, error = null, onRemove }: FileChipProps) {
  const uploading = progress !== null && !error;
  return (
    <span
      className={cx(
        "relative inline-flex max-w-full items-center gap-1.5 overflow-hidden rounded-lg border px-2 py-1 text-xs",
        error ? "border-(--color-error) bg-(--color-error-subtle) text-(--color-error)" : "border-border bg-panel text-ink",
      )}
      title={error ?? `${kind ? KIND_LABEL[kind] : "File"}: ${filename}`}
      data-testid="file-chip"
    >
      <KindIcon kind={kind} />
      <span className="min-w-0 truncate">{filename}</span>
      {uploading && (
        <span className="wp-meta shrink-0" aria-label={`Sending ${filename}`}>
          {progress < 1 ? `${Math.round(progress * 100)}%` : "Reading…"}
        </span>
      )}
      {onRemove && (
        <button
          type="button"
          onClick={onRemove}
          className="-mr-0.5 shrink-0 cursor-pointer border-0 bg-transparent p-0 leading-none text-muted hover:text-ink"
          aria-label={`Remove ${filename}`}
        >
          ×
        </button>
      )}
      {uploading && (
        <span
          aria-hidden="true"
          className="absolute bottom-0 left-0 h-0.5 bg-(--color-accent) transition-[width]"
          style={{ width: `${Math.max(progress, 0.05) * 100}%` }}
        />
      )}
    </span>
  );
}

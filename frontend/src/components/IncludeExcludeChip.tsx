"use client";

import type { IncludeExcludeState } from "@/lib/includeExclude";

export interface IncludeExcludeChipProps {
  label: string;
  /** Shown on hover over the name (a style's description). */
  hint?: string;
  state: IncludeExcludeState;
  /** Clicking the chip's name: include, then exclude, then off. */
  onCycle: () => void;
  onToggleInclude: () => void;
  onToggleExclude: () => void;
  disabled?: boolean;
}

const STATE_TEXT: Record<IncludeExcludeState, string> = {
  include: "included",
  exclude: "excluded",
  off: "no preference",
};

/**
 * A choice that can be included or excluded, as a pill like Browse Trips' style chips: its name cycles the state,
 * and the ✓ / ✕ beside it set one directly. Filled when included, struck through in red when excluded.
 */
export default function IncludeExcludeChip({
  label,
  hint,
  state,
  onCycle,
  onToggleInclude,
  onToggleExclude,
  disabled = false,
}: IncludeExcludeChipProps) {
  return (
    <span className="wp-choice" data-state={state} aria-disabled={disabled || undefined}>
      <button
        type="button"
        className="wp-choice-main"
        onClick={onCycle}
        disabled={disabled}
        title={hint}
        aria-label={`${label}: ${STATE_TEXT[state]}`}
      >
        <span className="wp-choice-label">{label}</span>
      </button>
      <button
        type="button"
        className="wp-choice-icon"
        onClick={onToggleInclude}
        disabled={disabled}
        aria-pressed={state === "include"}
        aria-label={`Include ${label}`}
        title={state === "include" ? `Remove ${label} from included` : `Include ${label}`}
      >
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M20 6L9 17l-5-5" />
        </svg>
      </button>
      <button
        type="button"
        className="wp-choice-icon"
        onClick={onToggleExclude}
        disabled={disabled}
        aria-pressed={state === "exclude"}
        aria-label={`Exclude ${label}`}
        title={state === "exclude" ? `Remove ${label} from excluded` : `Exclude ${label}`}
      >
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" aria-hidden="true">
          <path d="M18 6L6 18M6 6l12 12" />
        </svg>
      </button>
    </span>
  );
}

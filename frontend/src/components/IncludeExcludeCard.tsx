"use client";

import React from "react";
import type { IncludeExcludeState } from "@/lib/includeExclude";

export interface IncludeExcludeCardProps {
  label: string;
  description?: string;
  /** A small heading above the label (a style's category). */
  category?: string;
  state: IncludeExcludeState;
  /** Clicking the card: include, then exclude, then off. */
  onCycle: () => void;
  onToggleInclude: () => void;
  onToggleExclude: () => void;
  disabled?: boolean;
}

/** One choice that can be included or excluded, with ✓ / ✕ buttons for each and the card itself to cycle them. */
export default function IncludeExcludeCard({
  label,
  description,
  category,
  state,
  onCycle,
  onToggleInclude,
  onToggleExclude,
  disabled = false,
}: IncludeExcludeCardProps) {
  const isChecked = state === "include";
  const isExcluded = state === "exclude";
  return (
    <div
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-disabled={disabled || undefined}
      onClick={disabled ? undefined : onCycle}
      onKeyDown={(e) => {
        if (!disabled && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          onCycle();
        }
      }}
      aria-pressed={isChecked || isExcluded}
      aria-label={`${label}: ${isExcluded ? "excluded" : isChecked ? "included" : "no preference"}`}
      className={`wp-option select-none transition-all ${disabled ? "opacity-60 cursor-not-allowed" : "cursor-pointer"} ${
        isExcluded
          ? "wp-option--exclude border-rose-300 dark:border-rose-900/60 bg-rose-50/20 dark:bg-rose-950/10"
          : isChecked
          ? "border-(color:--color-accent) ring-1 ring-(color:--color-accent)/30 bg-(color:--color-accent)/5"
          : ""
      }`}
    >
      <div className="flex items-start justify-between gap-2 mb-1.5">
        {category ? (
          <span className="text-xs font-semibold uppercase tracking-wider text-(color:--color-text-secondary)">
            {category}
          </span>
        ) : (
          <h3
            className={`text-sm font-semibold ${
              isExcluded ? "text-(color:--color-error)" : isChecked ? "text-(color:--color-accent)" : "text-(color:--color-text-primary)"
            }`}
          >
            {label}
          </h3>
        )}
        <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            disabled={disabled}
            onClick={onToggleInclude}
            aria-label={`Include ${label}`}
            title={isChecked ? `Remove ${label} from included` : `Include ${label}`}
            className={`w-5 h-5 rounded flex items-center justify-center transition-colors cursor-pointer text-[10px] font-bold ${
              isChecked
                ? "bg-(color:--color-accent) text-(color:--color-on-accent) shadow-xs ring-1 ring-(color:--color-accent)"
                : "border border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-secondary) hover:text-(color:--color-accent) hover:border-(color:--color-accent)/70"
            }`}
          >
            <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
              <path d="M20 6L9 17l-5-5" />
            </svg>
          </button>
          <button
            type="button"
            disabled={disabled}
            onClick={onToggleExclude}
            aria-label={`Exclude ${label}`}
            title={isExcluded ? `Remove ${label} from excluded` : `Exclude ${label}`}
            className={`w-5 h-5 rounded flex items-center justify-center transition-colors cursor-pointer text-[10px] font-bold ${
              isExcluded
                ? "bg-(color:--color-error) text-(color:--color-on-accent) shadow-xs ring-1 ring-(color:--color-error)"
                : "border border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-secondary) hover:text-(color:--color-error) hover:border-(color:--color-error)/70"
            }`}
          >
            ✕
          </button>
        </div>
      </div>
      {category && (
        <h3
          className={`text-sm font-semibold mb-1 ${
            isExcluded ? "text-(color:--color-error)" : isChecked ? "text-(color:--color-accent)" : "text-(color:--color-text-primary)"
          }`}
        >
          {label}
        </h3>
      )}
      {description && <p className="text-xs text-(color:--color-text-secondary) line-clamp-2 leading-relaxed">{description}</p>}
    </div>
  );
}

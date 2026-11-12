"use client";

import { useEffect, useId, useRef, useState } from "react";

export interface DropdownOption {
  value: string;
  label: string;
  meta?: string;
}

interface DropdownProps {
  label: string;
  options: DropdownOption[];
  value: string;
  onChange: (value: string) => void;
  /** "field" is a labeled form control; "search" is a segment inside .wp-search. */
  variant?: "field" | "search";
  /** Smaller text for the options' `meta` (a price range beside a short label), so it takes less room. */
  smallMeta?: boolean;
}

export default function Dropdown({ label, options, value, onChange, variant = "field", smallMeta = false }: DropdownProps) {
  const metaClass = smallMeta ? "wp-meta wp-meta--small" : "wp-meta";
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const labelId = useId();
  const selected = options.find((o) => o.value === value) ?? options[0];

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open]);

  function choose(next: string) {
    onChange(next);
    setOpen(false);
    triggerRef.current?.focus();
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape" && open) {
      setOpen(false);
      triggerRef.current?.focus();
      return;
    }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    if (!open) {
      setOpen(true);
      return;
    }
    const items = Array.from(rootRef.current?.querySelectorAll<HTMLButtonElement>("[role=option]") ?? []);
    const i = items.indexOf(document.activeElement as HTMLButtonElement);
    const next = e.key === "ArrowDown" ? Math.min(i + 1, items.length - 1) : Math.max(i - 1, 0);
    items[next]?.focus();
  }

  const triggerClass = variant === "search" ? "wp-search-trigger" : "wp-control wp-select-trigger";

  const valueNode = (
    <span className="wp-select-value">
      {selected.label}
      {selected.meta && <span className={metaClass}>{selected.meta}</span>}
    </span>
  );

  const trigger = (
    <button
      type="button"
      ref={triggerRef}
      className={triggerClass}
      aria-haspopup="listbox"
      aria-expanded={open}
      aria-labelledby={labelId}
      onClick={() => setOpen((o) => !o)}
    >
      {variant === "search" ? (
        <span className="wp-search-text">
          <span className="wp-label wp-search-label" id={labelId}>{label}</span>
          {valueNode}
        </span>
      ) : (
        valueNode
      )}
      <svg className="wp-select-chevron" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M6 9l6 6 6-6" />
      </svg>
    </button>
  );

  const menu = open && (
    <div className="wp-dropdown wp-select-menu" role="listbox" aria-labelledby={labelId}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="option"
          aria-selected={o.value === selected.value}
          className="wp-dropdown-item wp-select-option"
          onClick={() => choose(o.value)}
        >
          <span>{o.label}</span>
          {o.meta && <span className={metaClass}>{o.meta}</span>}
        </button>
      ))}
    </div>
  );

  if (variant === "search") {
    return (
      <div className="wp-select wp-search-segment" ref={rootRef} onKeyDown={onKeyDown}>
        {trigger}
        {menu}
      </div>
    );
  }

  return (
    <div className="wp-field" ref={rootRef} onKeyDown={onKeyDown}>
      <span className="wp-label" id={labelId}>{label}</span>
      <div className="wp-select">
        {trigger}
        {menu}
      </div>
    </div>
  );
}

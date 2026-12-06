"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { PHONE_QUERY, useMediaQuery } from "@/lib/useMediaQuery";

export interface PhoneSheetProps {
  /** What the sheet is, for screen readers ("Trip assistant"). */
  label: string;
  /** Escape closes it, as the panel's own close button does. */
  onClose: () => void;
  children: ReactNode;
}

/**
 * A panel that is a card on wider screens and fills the screen on phones. On a phone the children move into a
 * full-screen sheet over the page (`.wp-sheet`, portalled to the body so no positioned ancestor can clip it), and the
 * page behind stops scrolling; elsewhere they render where they are, untouched. The children bring their own header
 * and close button; mark the element that should fill the sheet with `data-sheet-fill` when it isn't the outermost
 * one, and anything that has no use on a phone (resize handles) with `data-sheet-hide`.
 */
export default function PhoneSheet({ label, onClose, children }: PhoneSheetProps) {
  const phone = useMediaQuery(PHONE_QUERY);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });

  useEffect(() => {
    if (!phone) return;
    const { overflow } = document.body.style;
    document.body.style.overflow = "hidden";
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close.current();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = overflow;
      document.removeEventListener("keydown", onKey);
    };
  }, [phone]);

  if (!phone) return <>{children}</>;
  return createPortal(
    <div className="wp-sheet" role="dialog" aria-modal="true" aria-label={label}>
      {children}
    </div>,
    document.body,
  );
}

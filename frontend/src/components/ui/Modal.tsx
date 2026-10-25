"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";

import { cx } from "@/components/ui/cx";

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  /** Visible heading, also the dialog's accessible name. Omit for the bare-header mode and pass `ariaLabel`. */
  title?: ReactNode;
  /** Accessible name when there is no visible `title` (bare-header mode, e.g. a modal that opens with tabs). */
  ariaLabel?: string;
  description?: ReactNode;
  /** Action row under the body, usually Buttons. */
  footer?: ReactNode;
  /** A request is running: Escape, the backdrop and the close button do nothing. */
  busy?: boolean;
  size?: "md" | "wide";
  /** Close on a click outside the dialog. Defaults to true. */
  closeOnBackdrop?: boolean;
  /** Element to focus on open. Defaults to the first focusable element, then the dialog itself. */
  initialFocusRef?: RefObject<HTMLElement | null>;
  /** Extra class for `.wp-modal-body`. */
  bodyClassName?: string;
  children?: ReactNode;
}

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const noopSubscribe = () => () => {};

/** True once hydrated, so the portal target (`document.body`) exists. */
function useIsClient() {
  return useSyncExternalStore(noopSubscribe, () => true, () => false);
}

/**
 * Dialog over `.wp-modal-overlay` / `.wp-modal`. Portals to the body, closes on Escape and backdrop (unless `busy`),
 * traps Tab, moves focus in on open and back to the opener on close, and locks body scroll while open.
 * Prefer `initialFocusRef` over `autoFocus` inside.
 */
export default function Modal({
  open,
  onClose,
  title,
  ariaLabel,
  description,
  footer,
  busy = false,
  size = "md",
  closeOnBackdrop = true,
  initialFocusRef,
  bodyClassName,
  children,
}: ModalProps) {
  const isClient = useIsClient();
  const titleId = useId();
  const descriptionId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  const busyRef = useRef(busy);
  const initialFocusRefRef = useRef(initialFocusRef);
  const visible = open && isClient;

  // Remember who had focus at the moment the dialog appears, before anything inside it (autoFocus) takes it.
  const [wasVisible, setWasVisible] = useState(false);
  const [opener, setOpener] = useState<HTMLElement | null>(null);
  if (visible !== wasVisible) {
    setWasVisible(visible);
    setOpener(visible && document.activeElement instanceof HTMLElement ? document.activeElement : null);
  }

  useEffect(() => {
    onCloseRef.current = onClose;
    busyRef.current = busy;
    initialFocusRefRef.current = initialFocusRef;
  });

  // Focus in on open, back to the opener on close.
  useEffect(() => {
    if (!visible) return;
    const dialog = dialogRef.current;
    if (dialog && !dialog.contains(document.activeElement)) {
      const target = initialFocusRefRef.current?.current ?? dialog.querySelector<HTMLElement>(FOCUSABLE) ?? dialog;
      target.focus();
    }
    return () => {
      if (opener?.isConnected) opener.focus();
    };
  }, [visible, opener]);

  // Body scroll lock, without the layout shift from the vanishing scrollbar.
  useEffect(() => {
    if (!visible) return;
    const { overflow, paddingRight } = document.body.style;
    const scrollbar = window.innerWidth - document.documentElement.clientWidth;
    document.body.style.overflow = "hidden";
    if (scrollbar > 0) document.body.style.paddingRight = `${scrollbar}px`;
    return () => {
      document.body.style.overflow = overflow;
      document.body.style.paddingRight = paddingRight;
    };
  }, [visible]);

  // Escape works wherever focus is, so it is a document listener.
  useEffect(() => {
    if (!visible) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busyRef.current) onCloseRef.current();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [visible]);

  if (!visible) return null;

  function trapTab(e: ReactKeyboardEvent<HTMLDivElement>) {
    if (e.key !== "Tab") return;
    const dialog = dialogRef.current;
    if (!dialog) return;
    const items = [...dialog.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.offsetParent !== null);
    if (items.length === 0) {
      e.preventDefault();
      dialog.focus();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || active === dialog)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && active === last) {
      e.preventDefault();
      first.focus();
    }
  }

  return createPortal(
    <div
      className="wp-modal-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && closeOnBackdrop && !busy) onClose();
      }}
    >
      <div
        ref={dialogRef}
        className={cx("wp-modal", size === "wide" && "wp-modal--wide")}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        aria-label={title ? undefined : ariaLabel}
        aria-describedby={description ? descriptionId : undefined}
        aria-busy={busy || undefined}
        tabIndex={-1}
        onKeyDown={trapTab}
      >
        <button
          type="button"
          className="wp-icon-button wp-modal-close"
          onClick={onClose}
          disabled={busy}
          aria-label="Close"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
        {(title || description) && (
          <div className="wp-modal-header">
            {title && (
              <h2 id={titleId} className="wp-modal-title">
                {title}
              </h2>
            )}
            {description && (
              <p id={descriptionId} className="wp-modal-description">
                {description}
              </p>
            )}
          </div>
        )}
        <div className={cx("wp-modal-body", bodyClassName)}>{children}</div>
        {footer && <div className="wp-modal-footer">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

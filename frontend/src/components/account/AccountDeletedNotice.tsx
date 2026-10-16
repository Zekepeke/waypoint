"use client";

import { useEffect, useState } from "react";

import { ACCOUNT_DELETED_PARAM } from "@/components/account/DeleteAccountSection";

/** One-time banner after account deletion (the delete flow lands on /?accountDeleted=1). */
export default function AccountDeletedNotice() {
  const [show, setShow] = useState(false);

  useEffect(() => {
    const url = new URL(window.location.href);
    if (!url.searchParams.has(ACCOUNT_DELETED_PARAM)) return;
    url.searchParams.delete(ACCOUNT_DELETED_PARAM);
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    const timer = window.setTimeout(() => setShow(true), 0); // after hydration, so server and client markup match
    return () => window.clearTimeout(timer);
  }, []);

  if (!show) return null;
  return (
    <div
      role="status"
      className="wp-alert wp-alert--info"
      style={{ position: "fixed", top: "1rem", left: "50%", transform: "translateX(-50%)", zIndex: 60, display: "flex", gap: "1rem", alignItems: "center" }}
    >
      <span>Your account was deleted.</span>
      <button type="button" onClick={() => setShow(false)} aria-label="Dismiss" className="wp-button wp-button--ghost">
        Dismiss
      </button>
    </div>
  );
}

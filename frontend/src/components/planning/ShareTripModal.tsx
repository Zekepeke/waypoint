"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui";
import type { TripMember } from "@/lib/api";
import TripExportOptions, { type TripExportFormat } from "./TripExportOptions";

type ShareTab = "share" | "export";

const TABS: { id: ShareTab; label: string }[] = [
  { id: "share", label: "Share" },
  { id: "export", label: "Export" },
];

interface ShareTripModalProps {
  isOpen: boolean;
  onClose: () => void;
  tripId: string;
  tripName: string;
  /** @deprecated Members are managed in TripMembersPanel now; kept so existing callers still compile. */
  currentUserId?: string;
  /** @deprecated See currentUserId. */
  tripMembers?: Record<string, TripMember>;
  /** @deprecated See currentUserId. */
  onMembersUpdated?: (updatedMembers: Record<string, TripMember>) => void;
  /** Opens the members panel (the caller closes this modal). The "Manage members" button shows only when given. */
  onManageMembers?: () => void;
  onExport?: (format: TripExportFormat) => void | Promise<void>;
}

export default function ShareTripModal({
  isOpen,
  onClose,
  tripName,
  onManageMembers,
  onExport,
}: ShareTripModalProps) {
  const [copied, setCopied] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<ShareTab>("share");

  // Handle escape key
  useEffect(() => {
    if (!isOpen) return;
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const shareUrl = typeof window !== "undefined" ? window.location.href : "";

  function handleCopy() {
    if (typeof window !== "undefined" && navigator.clipboard) {
      navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-stone-900/50 backdrop-blur-xs animate-in fade-in duration-200"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-labelledby="share-modal-title"
    >
      <div
        className="w-full max-w-lg bg-panel rounded-2xl border border-border shadow-xl overflow-hidden flex flex-col max-h-[90vh]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between p-5 border-b border-border bg-surface-muted/40">
          <div>
            <h2 id="share-modal-title" className="text-lg font-bold font-display text-ink">
              Share Trip
            </h2>
            <p className="text-xs text-muted truncate max-w-xs sm:max-w-sm mt-0.5">
              {tripName || "Trip Itinerary"}
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-muted hover:text-ink hover:bg-surface-muted transition-colors cursor-pointer"
            aria-label="Close modal"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        </div>

        {/* Tabs */}
        <div className="flex gap-1 px-5 border-b border-border" role="tablist" aria-label="Share options">
          {TABS.map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                id={`share-tab-${tab.id}`}
                aria-selected={isActive}
                aria-controls="share-tab-panel"
                onClick={() => setActiveTab(tab.id)}
                className={`-mb-px px-3 py-2.5 text-xs font-semibold border-b-2 transition-colors cursor-pointer ${
                  isActive
                    ? "border-amber text-ink"
                    : "border-transparent text-muted hover:text-ink"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        {/* Scrollable Content */}
        <div
          id="share-tab-panel"
          role="tabpanel"
          aria-labelledby={`share-tab-${activeTab}`}
          className="p-5 space-y-6 overflow-y-auto"
        >
          {activeTab === "share" ? (
            <>
            {/* Copy Link Section */}
            <div className="space-y-2">
              <label className="text-xs font-semibold text-ink uppercase tracking-wider">
                Trip Link
              </label>
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  readOnly
                  value={shareUrl}
                  className="flex-1 px-3 py-2 text-xs bg-surface-muted border border-border rounded-xl text-ink font-mono truncate focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleCopy}
                  className={`px-4 py-2 text-xs font-semibold rounded-xl transition-all cursor-pointer inline-flex items-center gap-1.5 shrink-0 ${
                    copied
                      ? "bg-emerald-600 text-white"
                      : "bg-amber text-white hover:bg-amber-hover"
                  }`}
                >
                  {copied ? (
                    <>
                      <span>✓</span>
                      <span>Copied!</span>
                    </>
                  ) : (
                    <>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                        <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
                      </svg>
                      <span>Copy Link</span>
                    </>
                  )}
                </button>
              </div>
            </div>

            {onManageMembers && (
              <div className="space-y-2 pt-2 border-t border-border">
                <label className="text-xs font-semibold text-ink uppercase tracking-wider">
                  Collaborators
                </label>
                <div className="flex items-center justify-between gap-3">
                  <p className="text-[11px] text-muted">Invite people, see who is pending, or remove members.</p>
                  <Button variant="secondary" size="sm" onClick={onManageMembers}>
                    Manage members
                  </Button>
                </div>
              </div>
            )}
            </>
          ) : (
            <TripExportOptions onExport={onExport} />
          )}
        </div>

        {/* Footer */}
        <div className="p-4 border-t border-border bg-surface-muted/30 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 text-xs font-semibold rounded-xl border border-border bg-panel hover:bg-surface-muted text-ink transition-colors cursor-pointer"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}


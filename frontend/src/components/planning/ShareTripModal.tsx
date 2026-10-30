"use client";

import { useEffect, useRef, useState } from "react";
import {
  addTripMember,
  removeTripMember,
  searchUsers,
  updateTripVisibility,
  type TripMember,
  type UserSearchResult,
} from "@/lib/api";
import TripExportOptions, { type TripExportFormat } from "./TripExportOptions";

type ShareTab = "share" | "export";

const TABS: { id: ShareTab; label: string }[] = [
  { id: "share", label: "Share" },
  { id: "export", label: "Export" },
];

// Stable default: an inline `= {}` is a new object each render and would retrigger the members effect forever.
const NO_MEMBERS: Record<string, TripMember> = {};

interface ShareTripModalProps {
  isOpen: boolean;
  onClose: () => void;
  tripId: string;
  tripName: string;
  currentUserId?: string;
  tripMembers?: Record<string, TripMember>;
  onMembersUpdated?: (updatedMembers: Record<string, TripMember>) => void;
  onExport?: (format: TripExportFormat) => void | Promise<void>;
  /** Whether anyone with the link can view the trip (see PUT /trips/{id}/visibility). */
  tripIsPublic?: boolean;
  /** Whether the trip is listed in Browse Trips (isSharedOnHomepage); only a public trip can be. */
  tripIsListed?: boolean;
  onPublicUpdated?: (visibility: Visibility) => void;
}

interface Visibility {
  isPublic: boolean;
  isListed: boolean;
}

export default function ShareTripModal({
  isOpen,
  onClose,
  tripId,
  tripName,
  currentUserId,
  tripMembers = NO_MEMBERS,
  onMembersUpdated,
  onExport,
  tripIsPublic = false,
  tripIsListed = false,
  onPublicUpdated,
}: ShareTripModalProps) {
  const [members, setMembers] = useState<Record<string, TripMember>>(tripMembers);
  const [copied, setCopied] = useState<boolean>(false);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [isSearching, setIsSearching] = useState<boolean>(false);
  const [searchResults, setSearchResults] = useState<UserSearchResult[]>([]);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [loadingActionUid, setLoadingActionUid] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<ShareTab>("share");
  // The switch's value while a change is saving (shown optimistically); otherwise the trip's own value.
  const [pendingPublic, setPendingPublic] = useState<Visibility | null>(null);
  const [publicError, setPublicError] = useState<string | null>(null);
  const isPublic = pendingPublic?.isPublic ?? tripIsPublic;
  const isListed = pendingPublic?.isListed ?? (tripIsPublic && tripIsListed);
  const isSavingPublic = pendingPublic !== null;

  const debounceTimerRef = useRef<NodeJS.Timeout | null>(null);

  useEffect(() => {
    setMembers(tripMembers);
  }, [tripMembers]);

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

  // Debounced search
  useEffect(() => {
    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
    }

    const trimmed = searchQuery.trim();
    if (!trimmed) {
      setSearchResults([]);
      setIsSearching(false);
      setSearchError(null);
      return;
    }

    setIsSearching(true);
    setSearchError(null);

    debounceTimerRef.current = setTimeout(async () => {
      try {
        const results = await searchUsers(trimmed);
        setSearchResults(results);
      } catch (err) {
        console.warn("Failed to search users:", err);
        setSearchError("Unable to search users at this moment.");
      } finally {
        setIsSearching(false);
      }
    }, 300);

    return () => {
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
      }
    };
  }, [searchQuery]);

  if (!isOpen) return null;

  const currentMember = currentUserId ? members[currentUserId] : undefined;
  // If no members map yet, the creator on this page is the owner
  const isOwner = currentMember?.role === "owner" || Object.keys(members).length === 0;

  const shareUrl = typeof window !== "undefined" ? window.location.href : "";

  function handleCopy() {
    if (typeof window !== "undefined" && navigator.clipboard) {
      navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    }
  }

  async function handleAddUser(user: UserSearchResult) {
    setActionError(null);
    setActionNotice(null);
    setLoadingActionUid(user.uid);

    try {
      const updatedTrip = await addTripMember(tripId, {
        userId: user.uid,
        username: user.username,
        email: user.email,
        role: "editor",
      });
      setMembers(updatedTrip.tripMembers || {});
      onMembersUpdated?.(updatedTrip.tripMembers || {});
      setActionNotice(`Added @${user.username} as an editor!`);
      setTimeout(() => setActionNotice(null), 3000);
    } catch (err: unknown) {
      console.error("Failed to add user:", err);
      const msg = err instanceof Error ? err.message : "Failed to add member to trip.";
      setActionError(msg);
    } finally {
      setLoadingActionUid(null);
    }
  }

  async function handleRemoveUser(memberUid: string, memberUsername?: string) {
    setActionError(null);
    setActionNotice(null);
    setLoadingActionUid(memberUid);

    try {
      const updatedTrip = await removeTripMember(tripId, memberUid);
      setMembers(updatedTrip.tripMembers || {});
      onMembersUpdated?.(updatedTrip.tripMembers || {});
      setActionNotice(
        memberUid === currentUserId
          ? "You left the trip."
          : `Removed ${memberUsername ? `@${memberUsername}` : "member"} from trip.`
      );
      setTimeout(() => setActionNotice(null), 3000);
      if (memberUid === currentUserId) {
        onClose();
      }
    } catch (err: unknown) {
      console.error("Failed to remove user:", err);
      const msg = err instanceof Error ? err.message : "Failed to remove member from trip.";
      setActionError(msg);
    } finally {
      setLoadingActionUid(null);
    }
  }

  async function saveVisibility(next: Visibility) {
    setPublicError(null);
    setPendingPublic(next);
    try {
      const updatedTrip = await updateTripVisibility(tripId, next.isPublic, next.isListed);
      onPublicUpdated?.({
        isPublic: Boolean(updatedTrip.isPublic),
        isListed: Boolean(updatedTrip.isSharedOnHomepage),
      });
    } catch (err: unknown) {
      console.error("Failed to change trip visibility:", err);
      setPublicError(err instanceof Error ? err.message : "Couldn't change who can view this trip.");
    } finally {
      setPendingPublic(null); // back to the trip's value: the saved one, or the old one if the save failed
    }
  }

  const memberEntries = Object.entries(members);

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
            {/* Notifications */}
            {actionNotice && (
              <div className="p-3 text-xs bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 rounded-xl flex items-center gap-2">
                <span>✓</span>
                <span>{actionNotice}</span>
              </div>
            )}

            {actionError && (
              <div className="p-3 text-xs bg-rose-500/10 border border-rose-500/30 text-rose-700 rounded-xl flex items-center gap-2">
                <span>⚠️</span>
                <span>{actionError}</span>
              </div>
            )}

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

              {/* Public link: anyone with the link can view the trip, read-only */}
              <div className="flex items-center justify-between gap-3 p-2.5 rounded-xl border border-border bg-surface-muted/30">
                <div className="min-w-0">
                  <p id="public-link-label" className="text-xs font-semibold text-ink">
                    Anyone with the link can view
                  </p>
                  <p className="text-[11px] text-muted">
                    {!isOwner
                      ? "Only the trip owner can change this"
                      : isPublic
                        ? "Viewers can't edit, and don't need an account"
                        : "Only trip members can open this trip"}
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={isPublic}
                  aria-labelledby="public-link-label"
                  disabled={!isOwner || !tripId || isSavingPublic}
                  // Making it private also unlists it (the backend does the same).
                  onClick={() => saveVisibility({ isPublic: !isPublic, isListed: isPublic ? false : isListed })}
                  className={`relative w-10 h-6 rounded-full transition-colors shrink-0 cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 ${
                    isPublic ? "bg-amber" : "bg-stone-300"
                  }`}
                >
                  <span
                    className={`absolute top-1 left-1 w-4 h-4 rounded-full bg-white shadow-2xs transition-transform ${
                      isPublic ? "translate-x-4" : ""
                    }`}
                  />
                </button>
              </div>

              {/* Browse Trips listing: only for public trips */}
              <div className="flex items-center justify-between gap-3 p-2.5 rounded-xl border border-border bg-surface-muted/30">
                <div className="min-w-0">
                  <p id="browse-listing-label" className="text-xs font-semibold text-ink">
                    List in Browse Trips
                  </p>
                  <p className="text-[11px] text-muted">
                    {!isOwner
                      ? "Only the trip owner can change this"
                      : !isPublic
                        ? "Make the trip public first"
                        : isListed
                          ? "Anyone browsing Waypoint can find this trip"
                          : "Only people you send the link to can find it"}
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={isListed}
                  aria-labelledby="browse-listing-label"
                  disabled={!isOwner || !tripId || !isPublic || isSavingPublic}
                  onClick={() => saveVisibility({ isPublic: true, isListed: !isListed })}
                  className={`relative w-10 h-6 rounded-full transition-colors shrink-0 cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 ${
                    isListed ? "bg-amber" : "bg-stone-300"
                  }`}
                >
                  <span
                    className={`absolute top-1 left-1 w-4 h-4 rounded-full bg-white shadow-2xs transition-transform ${
                      isListed ? "translate-x-4" : ""
                    }`}
                  />
                </button>
              </div>
              {publicError && <p className="text-xs text-rose-600 py-1">{publicError}</p>}
            </div>

            {/* Search & Add People Section (Owners only or editors) */}
            <div className="space-y-2 pt-2 border-t border-border">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-ink uppercase tracking-wider">
                  Invite Collaborators
                </label>
                <span className="text-[11px] text-muted">Editors can modify the itinerary</span>
              </div>

              <div className="relative">
                <input
                  type="text"
                  placeholder="Search by username or email..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="w-full pl-9 pr-4 py-2 text-xs bg-surface-muted/60 border border-border rounded-xl text-ink placeholder-muted focus:outline-none focus:border-amber focus:ring-1 focus:ring-amber"
                />
                <svg
                  className="absolute left-3 top-2.5 w-4 h-4 text-muted"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                >
                  <circle cx="11" cy="11" r="8" strokeWidth="2" />
                  <path d="m21 21-4.35-4.35" strokeWidth="2" strokeLinecap="round" />
                </svg>
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => setSearchQuery("")}
                    className="absolute right-3 top-2.5 text-muted hover:text-ink text-xs"
                  >
                    ✕
                  </button>
                )}
              </div>

              {/* Search Feedback & Results */}
              {isSearching && (
                <p className="text-xs text-muted py-2 flex items-center gap-1.5">
                  <span className="inline-block w-3 h-3 border-2 border-amber border-t-transparent rounded-full animate-spin" />
                  <span>Searching users...</span>
                </p>
              )}

              {searchError && (
                <p className="text-xs text-rose-600 py-1">{searchError}</p>
              )}

              {!isSearching && searchQuery.trim().length > 0 && searchResults.length === 0 && (
                <div className="p-4 text-center rounded-xl bg-surface-muted/30 border border-dashed border-border text-xs text-muted">
                  No users found matching &quot;{searchQuery}&quot;
                </div>
              )}

              {searchResults.length > 0 && (
                <div className="space-y-1.5 max-h-48 overflow-y-auto rounded-xl border border-border bg-panel p-2 shadow-inner">
                  {searchResults.map((user) => {
                    const isAlreadyMember = user.uid in members;
                    const isCurrent = user.uid === currentUserId;
                    const isActionLoading = loadingActionUid === user.uid;

                    return (
                      <div
                        key={user.uid}
                        className="flex items-center justify-between p-2 rounded-lg hover:bg-surface-muted/60 transition-colors gap-3"
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <div className="w-8 h-8 rounded-full bg-amber/15 text-amber font-bold text-xs flex items-center justify-center shrink-0">
                            {user.username.slice(0, 1).toUpperCase()}
                          </div>
                          <div className="min-w-0">
                            <p className="text-xs font-semibold text-ink truncate">
                              @{user.username} {isCurrent && <span className="text-muted font-normal">(You)</span>}
                            </p>
                            <p className="text-[11px] text-muted truncate">{user.email}</p>
                          </div>
                        </div>

                        <div>
                          {isAlreadyMember ? (
                            <span className="px-2.5 py-1 text-[10px] font-semibold rounded-lg bg-surface-muted text-muted border border-border shrink-0">
                              Already Added
                            </span>
                          ) : isCurrent ? null : (
                            <button
                              type="button"
                              disabled={isActionLoading || !isOwner}
                              onClick={() => handleAddUser(user)}
                              className="px-3 py-1.5 text-xs font-semibold rounded-lg bg-amber hover:bg-amber-hover text-white transition-all disabled:opacity-50 cursor-pointer inline-flex items-center gap-1 shrink-0 shadow-2xs"
                              title={isOwner ? "Add user as editor" : "Only owner can invite new members"}
                            >
                              {isActionLoading ? (
                                <span className="inline-block w-3 h-3 border-2 border-white border-t-transparent rounded-full animate-spin" />
                              ) : (
                                <span>+ Add</span>
                              )}
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Members List */}
            <div className="space-y-3 pt-2 border-t border-border">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-ink uppercase tracking-wider">
                  Trip Members ({memberEntries.length})
                </label>
                <span className="text-[11px] text-muted">
                  {isOwner ? "You are the trip owner" : "Collaborator view"}
                </span>
              </div>

              <div className="space-y-2">
                {memberEntries.length === 0 ? (
                  <p className="text-xs text-muted italic">No collaborators added yet.</p>
                ) : (
                  memberEntries.map(([uid, member]) => {
                    const isCurrent = uid === currentUserId;
                    const isMemberOwner = member.role === "owner";
                    const isActionLoading = loadingActionUid === uid;

                    return (
                      <div
                        key={uid}
                        className="flex items-center justify-between p-2.5 rounded-xl border border-border bg-surface-muted/30 gap-3"
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <div
                            className={`w-8 h-8 rounded-full font-bold text-xs flex items-center justify-center shrink-0 ${
                              isMemberOwner
                                ? "bg-amber text-white shadow-2xs"
                                : "bg-stone-200 text-stone-700"
                            }`}
                          >
                            {(member.username || uid).slice(0, 1).toUpperCase()}
                          </div>
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <p className="text-xs font-semibold text-ink truncate">
                                {member.username ? `@${member.username}` : uid}
                              </p>
                              {isCurrent && (
                                <span className="text-[10px] text-muted font-normal">(You)</span>
                              )}
                            </div>
                            {member.email && (
                              <p className="text-[11px] text-muted truncate">{member.email}</p>
                            )}
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <span
                            className={`px-2 py-0.5 text-[10px] font-bold uppercase rounded-md tracking-wider ${
                              isMemberOwner
                                ? "bg-amber/15 text-amber border border-amber/30"
                                : "bg-emerald-500/10 text-emerald-800 border border-emerald-500/20"
                            }`}
                          >
                            {member.role || "collaborator"}
                          </span>

                          {/* Remove button: Owner can remove non-owners; non-owner can leave */}
                          {isOwner && !isMemberOwner && (
                            <button
                              type="button"
                              disabled={isActionLoading}
                              onClick={() => handleRemoveUser(uid, member.username)}
                              className="p-1 rounded text-stone-400 hover:text-rose-600 hover:bg-rose-50 transition-colors cursor-pointer"
                              title="Remove member"
                              aria-label={`Remove ${member.username || uid}`}
                            >
                              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                                <path
                                  strokeLinecap="round"
                                  strokeLinejoin="round"
                                  strokeWidth={2}
                                  d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"
                                />
                              </svg>
                            </button>
                          )}

                          {!isOwner && isCurrent && (
                            <button
                              type="button"
                              disabled={isActionLoading}
                              onClick={() => handleRemoveUser(uid, member.username)}
                              className="px-2 py-1 text-[11px] text-rose-700 hover:bg-rose-50 rounded-lg border border-rose-200 transition-colors cursor-pointer"
                            >
                              Leave
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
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


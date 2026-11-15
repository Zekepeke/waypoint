"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import type { DropdownOption } from "@/components/Dropdown";
import NewPackingSection from "@/components/packing/NewPackingSection";
import PackingItemForm from "@/components/packing/PackingItemForm";
import PackingProgress from "@/components/packing/PackingProgress";
import PackingSection from "@/components/packing/PackingSection";
import TripUnavailable, { type TripUnavailableReason } from "@/components/TripUnavailable";
import { Button, Modal, Toast } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { ApiError, getTrip, getTripMembers, type TripResponse } from "@/lib/api";
import {
  EVERYONE,
  forMembers,
  groupByAssignee,
  packedProgress,
  type AssigneeSection,
  type CategoryGroup,
  type PackingItem,
  type PackingMember,
} from "@/lib/packing";
import { routes } from "@/lib/routes";
import { usePackingList } from "@/lib/usePackingList";

function tripDays(trip: TripResponse | null): number | null {
  if (!trip?.startDate || !trip.endDate) return null;
  const start = Date.parse(trip.startDate.slice(0, 10));
  const end = Date.parse(trip.endDate.slice(0, 10));
  return Number.isNaN(start) || Number.isNaN(end) ? null : Math.round((end - start) / 86_400_000) + 1;
}

function unavailableReason(err: unknown): TripUnavailableReason {
  if (err instanceof ApiError && err.status === 403) return "private";
  if (err instanceof ApiError && err.status === 404) return "missing";
  return "load-failed";
}

function PackingPageContent() {
  const router = useRouter();
  const tripId = useSearchParams().get("id");
  const { firebaseUser } = useAuth();
  const myUid = firebaseUser?.uid ?? null;

  const [trip, setTrip] = useState<TripResponse | null>(null);
  const [members, setMembers] = useState<PackingMember[]>([]);
  const [tripError, setTripError] = useState<unknown>(null);
  const [tripLoading, setTripLoading] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);
  const [editing, setEditing] = useState<PackingItem | null>(null);
  // A section, or one category of a section, waiting on "are you sure?".
  const [deleting, setDeleting] = useState<
    { title: string; count: number; run: () => Promise<boolean>; done: string } | null
  >(null);
  const [deletingBusy, setDeletingBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const packing = usePackingList(tripId, myUid, Boolean(tripId && myUid));

  useEffect(() => {
    if (!tripId || !myUid) return;
    let cancelled = false;
    void (async () => {
      setTripLoading(true);
      setTripError(null);
      try {
        const [loadedTrip, loadedMembers] = await Promise.all([getTrip(tripId), getTripMembers(tripId)]);
        if (cancelled) return;
        setTrip(loadedTrip);
        setMembers(loadedMembers.members.map((m) => ({ uid: m.uid, username: m.username })));
      } catch (err) {
        if (!cancelled) setTripError(err);
      } finally {
        if (!cancelled) setTripLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [tripId, myUid, reloadKey]);

  const memberIds = useMemo(() => members.map((m) => m.uid), [members]);
  const customSections = useMemo(() => packing.list?.sections ?? [], [packing.list]);
  const items = useMemo(
    () => forMembers(packing.list?.items ?? [], memberIds, customSections.map((c) => c.id)),
    [packing.list, memberIds, customSections],
  );
  const sections = useMemo(
    () => groupByAssignee(items, members, myUid, customSections),
    [items, members, myUid, customSections],
  );
  const progress = useMemo(() => packedProgress(items, memberIds, myUid), [items, memberIds, myUid]);

  const assigneeOptions: DropdownOption[] = useMemo(
    () => [
      { value: "", label: "Not assigned" },
      { value: EVERYONE, label: "Everyone" },
      ...[...members]
        .sort((a, b) => Number(b.uid === myUid) - Number(a.uid === myUid))
        .map((m) => ({ value: m.uid, label: m.uid === myUid ? "Me" : m.username ?? "Trip member" })),
      ...customSections.map((c) => ({ value: c.id, label: c.name })),
    ],
    [members, myUid, customSections],
  );
  const takenSectionNames = useMemo(
    () => ["Everyone", "You", "Me", "Not assigned", "Not assigned yet", ...sections.map((s) => s.label)],
    [sections],
  );

  const backToPlanner = useCallback(() => {
    router.push(tripId ? `/trip-planning?id=${encodeURIComponent(tripId)}` : routes.myTrips);
  }, [router, tripId]);

  async function generate() {
    const result = await packing.generate();
    if (!result) return;
    if (result.added === 0 && result.updated === 0 && result.removed === 0) {
      setToast("Your list already has everything we'd suggest.");
    } else {
      const parts = [
        result.added > 0 && `added ${result.added} suggestion${result.added === 1 ? "" : "s"}`,
        result.updated > 0 && `updated ${result.updated}`,
        result.removed > 0 && `removed ${result.removed} no longer needed`,
      ].filter(Boolean);
      const text = parts.join(", ");
      setToast(text.charAt(0).toUpperCase() + text.slice(1) + ".");
    }
  }

  async function removeItem(item: PackingItem) {
    if (await packing.remove(item.id)) setToast(`Removed ${item.name}.`);
  }

  async function createSection(name: string) {
    const ok = await packing.addSection(name);
    if (ok) setToast(`Made the ${name} section. Add to it, or move items into it from the list.`);
    return ok;
  }

  const itemCount = (n: number) => `${n} item${n === 1 ? "" : "s"}`;

  function askDeleteSection(section: AssigneeSection) {
    setDeleting({
      title: `Delete ${section.label}?`,
      count: section.count,
      run: () => packing.removeSection(section.key),
      done: `Deleted ${section.label}${section.count ? ` and its ${itemCount(section.count)}` : ""}.`,
    });
  }

  function askDeleteCategory(section: AssigneeSection, group: CategoryGroup) {
    const where = section.isMe ? "your list" : section.label;
    setDeleting({
      title: `Delete ${group.category} from ${where}?`,
      count: group.items.length,
      run: () => packing.removeMany(group.items.map((i) => i.id)),
      done: `Deleted ${group.category} (${itemCount(group.items.length)}) from ${where}.`,
    });
  }

  async function confirmDelete() {
    if (!deleting) return;
    const pending = deleting;
    setDeletingBusy(true);
    const ok = await pending.run();
    setDeletingBusy(false);
    setDeleting(null);
    if (ok) setToast(pending.done);
  }

  if (!tripId) {
    return (
      <TripUnavailable reason="missing" signedIn={Boolean(myUid)} loginHref={routes.login}
        onRetry={() => undefined} onBack={() => router.push(routes.myTrips)} />
    );
  }

  const loadError = tripError ?? packing.loadError;
  if (loadError && !tripLoading && !packing.loading) {
    return (
      <TripUnavailable
        reason={unavailableReason(loadError)}
        signedIn={Boolean(myUid)}
        loginHref={`${routes.login}?next=${encodeURIComponent(routes.tripPacking(tripId))}`}
        onRetry={() => {
          setReloadKey((k) => k + 1);
          packing.reload();
        }}
        onBack={() => router.push(routes.myTrips)}
      />
    );
  }

  const loading = tripLoading || packing.loading;
  const days = tripDays(trip);
  const hasItems = items.length > 0;
  const neverGenerated = !packing.list?.generatedAt;

  return (
    <div className="min-h-screen bg-ground font-body text-ink flex flex-col">
      <header className="sticky top-(--nav-height) z-30 min-h-16 py-2 shrink-0 border-b border-border bg-panel/95 backdrop-blur-md px-4 sm:px-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={backToPlanner}
            className="flex items-center gap-1.5 text-xs font-semibold text-muted hover:text-ink bg-transparent cursor-pointer border border-border/80 hover:border-amber rounded-lg px-2.5 py-1.5 transition-colors"
            aria-label="Back to planner"
          >
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              <path d="M11 3L5 8l6 5" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span>Back to Map Planner</span>
          </button>
          <div className="h-4 w-px bg-border/80 hidden sm:block" />
          <div className="min-w-0">
            <h1 className="font-display text-base font-bold text-ink leading-none truncate">{trip?.name ?? "Packing list"}</h1>
            <p className="text-[11px] text-muted mt-0.5 truncate">
              Packing List{days ? ` • ${days} ${days === 1 ? "Day" : "Days"}` : ""}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          {packing.live && members.length > 1 && (
            <span className="flex items-center gap-1.5 text-[11px] font-semibold text-muted" title="Changes from the rest of the group show up here as they happen">
              <span className="h-2 w-2 rounded-full bg-amber animate-pulse" aria-hidden="true" />
              Live
            </span>
          )}
          {hasItems && (
            <Button variant="secondary" size="sm" onClick={generate} loading={packing.generating}>
              Refresh suggestions
            </Button>
          )}
        </div>
      </header>

      <main className="flex-1 max-w-4xl w-full mx-auto p-4 sm:p-6 md:p-8 flex flex-col gap-6">
        {packing.actionError && (
          <div role="alert" className="flex items-start justify-between gap-3 rounded-xl border border-(--color-error) bg-(--color-error-subtle) px-4 py-3 text-sm text-ink">
            <div>
              <p>{packing.actionError}</p>
              {packing.actionErrorCode === "NO_ITINERARY" && (
                <button type="button" onClick={backToPlanner}
                  className="mt-1 text-xs font-semibold text-amber underline bg-transparent border-0 p-0 cursor-pointer">
                  Go plan the itinerary
                </button>
              )}
            </div>
            <button type="button" onClick={packing.clearActionError} aria-label="Dismiss"
              className="text-muted hover:text-ink bg-transparent border-0 cursor-pointer">
              ✕
            </button>
          </div>
        )}

        {loading ? (
          <div className="flex flex-col gap-4" aria-busy="true" aria-label="Loading packing list">
            {[0, 1, 2].map((i) => (
              <div key={i} className="bg-panel rounded-xl border border-border animate-pulse p-5">
                <div className="h-4 w-40 rounded bg-surface-muted" />
                <div className="mt-4 h-3 w-full rounded bg-surface-muted" />
                <div className="mt-2 h-3 w-2/3 rounded bg-surface-muted" />
              </div>
            ))}
          </div>
        ) : !hasItems && neverGenerated && customSections.length === 0 ? (
          <section className="rounded-xl border-2 border-dashed border-border bg-panel p-8 text-center flex flex-col items-center gap-3">
            <h2 className="font-display text-xl font-bold text-ink">Pack for this trip</h2>
            <p className="text-sm text-muted max-w-md">
              Get a suggested packing list built from your itinerary: the forecast for each day, the places you&apos;re
              visiting, how long you&apos;re away and how you&apos;re getting there. Then add your own items and split up
              who&apos;s bringing what.
            </p>
            <Button onClick={generate} loading={packing.generating}>Suggest a packing list</Button>
          </section>
        ) : (
          <>
            {packing.list?.stale && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-(--color-sun-subtle) px-4 py-3">
                <p className="text-sm text-ink">The trip has changed since these suggestions were made.</p>
                <Button size="sm" onClick={generate} loading={packing.generating}>Refresh suggestions</Button>
              </div>
            )}
            <PackingProgress mine={progress.mine} group={progress.group} memberCount={members.length} />
            <section className="rounded-xl border border-border bg-panel p-4 sm:p-5" aria-label="Add an item">
              <PackingItemForm inline assigneeOptions={assigneeOptions} submitLabel="Add item" onSubmit={packing.add} />
            </section>
            {sections.map((section) => (
              <PackingSection
                key={section.key}
                section={section}
                myUid={myUid}
                assigneeOptions={assigneeOptions}
                members={members}
                onToggle={(item, packed) => void packing.setPacked(item.id, packed)}
                onAssign={(item, assignee) => void packing.update(item.id, { assignee })}
                onEdit={setEditing}
                onRemove={(item) => void removeItem(item)}
                onAdd={packing.add}
                onDelete={() => askDeleteSection(section)}
                onDeleteCategory={(group) => askDeleteCategory(section, group)}
              />
            ))}
            <NewPackingSection takenNames={takenSectionNames} onCreate={createSection} />
          </>
        )}
      </main>

      <Modal open={editing !== null} onClose={() => setEditing(null)} title="Edit item">
        {editing && (
          <PackingItemForm
            key={editing.id}
            assigneeOptions={assigneeOptions}
            initial={{ name: editing.name, category: editing.category, quantity: editing.quantity, assignee: editing.assignee }}
            submitLabel="Save"
            onCancel={() => setEditing(null)}
            onSubmit={async (changes) => {
              const ok = await packing.update(editing.id, changes);
              if (ok) setEditing(null);
              return ok;
            }}
          />
        )}
      </Modal>

      <Modal
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title={deleting?.title ?? "Delete?"}
        busy={deletingBusy}
        footer={
          <>
            <Button variant="secondary" onClick={() => setDeleting(null)} disabled={deletingBusy}>
              Cancel
            </Button>
            <Button variant="danger" onClick={() => void confirmDelete()} loading={deletingBusy}>
              Delete
            </Button>
          </>
        }
      >
        {deleting && (
          <p className="text-sm text-muted">
            {deleting.count === 0
              ? "It's empty, so nothing else goes with it."
              : `This removes ${deleting.count === 1 ? "its 1 item" : `its ${deleting.count} items`} from the list for everyone on the trip.`}
            {deleting.count > 0 && " Removed suggestions won't be suggested again."}
          </p>
        )}
      </Modal>

      <Toast message={toast} onClose={() => setToast(null)} />
    </div>
  );
}

export default function PackingPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-ground flex items-center justify-center">
          <div className="flex items-center gap-3 text-sm text-muted">
            <span className="w-5 h-5 rounded-full border-2 border-amber border-t-transparent animate-spin" />
            <span>Loading packing list...</span>
          </div>
        </div>
      }
    >
      <PackingPageContent />
    </Suspense>
  );
}

"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import AddExpenseModal from "@/components/budget/AddExpenseModal";
import BalancesCard from "@/components/budget/BalancesCard";
import BudgetOverview from "@/components/budget/BudgetOverview";
import ExpenseList from "@/components/budget/ExpenseList";
import RoomsCard from "@/components/budget/RoomsCard";
import TripUnavailable, { type TripUnavailableReason } from "@/components/TripUnavailable";
import { Button, Toast } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { ApiError, getTrip, getTripPlan, type TripResponse } from "@/lib/api";
import {
  expensePlaces,
  markPaid,
  saveRooms,
  undoPaid,
  type Expense,
  type ExpensePlace,
  type Payment,
  type Settlement,
} from "@/lib/budget";
import { routes } from "@/lib/routes";
import { useGroupBudget } from "@/lib/useGroupBudget";

function tripDays(trip: TripResponse | null): number {
  if (!trip?.startDate || !trip.endDate) return 0;
  const start = Date.parse(trip.startDate.slice(0, 10));
  const end = Date.parse(trip.endDate.slice(0, 10));
  return Number.isNaN(start) || Number.isNaN(end) ? 0 : Math.round((end - start) / 86_400_000) + 1;
}

function unavailableReason(err: unknown): TripUnavailableReason {
  if (err instanceof ApiError && err.status === 403) return "private";
  if (err instanceof ApiError && err.status === 404) return "missing";
  return "load-failed";
}

type Editor = { key: number; expense: Expense | null } | null;

function BudgetPageContent() {
  const router = useRouter();
  const tripId = useSearchParams().get("id");
  const { firebaseUser } = useAuth();
  const myUid = firebaseUser?.uid ?? null;

  const [trip, setTrip] = useState<TripResponse | null>(null);
  const [places, setPlaces] = useState<ExpensePlace[]>([]);
  const [tripError, setTripError] = useState<unknown>(null);
  const [editor, setEditor] = useState<Editor>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [dayFilter, setDayFilter] = useState<number | null>(null);

  const group = useGroupBudget(tripId, Boolean(tripId && myUid));
  const { budget, reload } = group;

  useEffect(() => {
    if (!tripId || !myUid) return;
    let cancelled = false;
    void (async () => {
      try {
        const loaded = await getTrip(tripId);
        if (!cancelled) setTrip(loaded);
      } catch (err) {
        if (!cancelled) setTripError(err);
      }
      try {  // the places to log at; the page works without them
        const plan = await getTripPlan(tripId);
        if (!cancelled) setPlaces(expensePlaces(plan.days ?? []));
      } catch {
        /* no plan yet */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [tripId, myUid]);

  const backToPlanner = useCallback(() => {
    router.push(tripId ? `/trip-planning?id=${encodeURIComponent(tripId)}` : routes.myTrips);
  }, [router, tripId]);

  const myRole = (myUid && trip?.tripMembers?.[myUid]?.role) || null;
  const canArrangeRooms = myRole === "owner" || myRole === "editor";
  const days = tripDays(trip);
  const shown = useMemo(
    () => (budget?.expenses ?? []).filter((e) => dayFilter == null || e.day === dayFilter),
    [budget, dayFilter],
  );

  const onSaveRooms = useCallback(async (rooms: { id: string; name: string; memberIds: string[] }[]) => {
    if (!tripId || !trip) return false;
    try {
      const est = await saveRooms(tripId, rooms, trip.version ?? 0);
      setTrip((t) => (t && est.tripVersion != null ? { ...t, version: est.tripVersion } : t));
      setToast("Rooms saved.");
      reload();
      return true;
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setTrip(await getTrip(tripId).catch(() => trip));
        setToast("Someone changed the trip just now. Check the rooms and save again.");
      } else {
        setToast(err instanceof ApiError ? err.message : "The rooms couldn't be saved. Try again.");
      }
      return false;
    }
  }, [tripId, trip, reload]);

  const onMarkPaid = useCallback(async (p: Payment, method: Settlement["method"]) => {
    if (!tripId) return false;
    try {
      await markPaid(tripId, { fromUid: p.fromUid, toUid: p.toUid, amountCents: p.amountCents, method });
      setToast("Marked as paid.");
      reload();
      return true;
    } catch (err) {
      setToast(err instanceof ApiError ? err.message : "That couldn't be marked paid. Try again.");
      return false;
    }
  }, [tripId, reload]);

  const onUndo = useCallback(async (s: Settlement) => {
    if (!tripId) return false;
    try {
      await undoPaid(tripId, s.id);
      setToast("Payment undone.");
      reload();
      return true;
    } catch (err) {
      setToast(err instanceof ApiError ? err.message : "That couldn't be undone. Try again.");
      return false;
    }
  }, [tripId, reload]);

  if (!tripId) {
    return (
      <TripUnavailable reason="missing" signedIn={Boolean(myUid)} loginHref={routes.login}
        onRetry={() => undefined} onBack={() => router.push(routes.myTrips)} />
    );
  }

  const loadError = tripError ?? group.error;
  if (loadError && !budget) {
    return (
      <TripUnavailable
        reason={unavailableReason(loadError)}
        signedIn={Boolean(myUid)}
        loginHref={`${routes.login}?next=${encodeURIComponent(routes.tripBudget(tripId))}`}
        onRetry={reload}
        onBack={() => router.push(routes.myTrips)}
      />
    );
  }

  const solo = (budget?.members.length ?? 0) < 2;

  return (
    <div className="min-h-screen bg-ground font-body text-ink flex flex-col">
      <header className="sticky top-(--nav-height) z-30 min-h-16 py-2 shrink-0 border-b border-border bg-panel/95 backdrop-blur-md px-4 sm:px-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button type="button" onClick={backToPlanner} aria-label="Back to planner"
            className="flex items-center gap-1.5 text-xs font-semibold text-muted hover:text-ink bg-transparent cursor-pointer border border-border/80 hover:border-amber rounded-lg px-2.5 py-1.5 transition-colors">
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              <path d="M11 3L5 8l6 5" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span>Back to Map Planner</span>
          </button>
          <div className="h-4 w-px bg-border/80 hidden sm:block" />
          <div className="min-w-0">
            <h1 className="font-display text-base font-bold leading-none truncate">{trip?.name ?? budget?.tripName ?? "Budget"}</h1>
            <p className="text-[11px] text-muted mt-0.5 truncate">
              Budget{budget ? ` • ${budget.members.length} ${budget.members.length === 1 ? "traveler" : "travelers"}` : ""}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          {group.live && !solo && (
            <span className="flex items-center gap-1.5 text-[11px] font-semibold text-muted"
              title="Expenses and payments from the rest of the group show up here as they happen">
              <span className="h-2 w-2 rounded-full bg-amber animate-pulse" aria-hidden="true" />
              Live
            </span>
          )}
          {budget && !solo && (
            <Button size="sm" onClick={() => setEditor({ key: Date.now(), expense: null })}>Add expense</Button>
          )}
        </div>
      </header>

      <main className="flex-1 max-w-5xl w-full mx-auto p-4 sm:p-6 md:p-8 flex flex-col gap-6">
        {!budget || !myUid ? (
          <div className="flex flex-col gap-4" aria-busy="true" aria-label="Loading the budget">
            {[0, 1, 2].map((i) => (
              <div key={i} className="bg-panel rounded-xl border border-border animate-pulse p-5">
                <div className="h-4 w-40 rounded bg-surface-muted" />
                <div className="mt-4 h-3 w-full rounded bg-surface-muted" />
              </div>
            ))}
          </div>
        ) : (
          <>
            <BudgetOverview budget={budget} myUid={myUid} />
            {solo ? (
              <section className="rounded-xl border-2 border-dashed border-border bg-panel p-6 text-center">
                <h2 className="font-display text-lg font-bold">Splitting costs with friends?</h2>
                <p className="text-sm text-muted mt-1">
                  Invite people to the trip from the planner&apos;s Members button. Then you can share rooms, log what
                  each of you paid, split it however you like and pay each other back with Venmo or PayPal.
                </p>
              </section>
            ) : (
              <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
                <div className="flex flex-col gap-6 min-w-0">
                  <section aria-labelledby="expenses-heading" className="bg-panel rounded-xl border border-border p-5">
                    <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
                      <h2 id="expenses-heading" className="font-display text-lg font-bold">Expenses</h2>
                      {days > 0 && budget.expenses.some((e) => e.day) && (
                        <select className="wp-control w-auto py-1 text-xs" value={dayFilter ?? ""} aria-label="Show a day's expenses"
                          onChange={(e) => setDayFilter(e.target.value ? Number(e.target.value) : null)}>
                          <option value="">Every day</option>
                          {Array.from({ length: days }, (_, i) => <option key={i} value={i + 1}>Day {i + 1}</option>)}
                        </select>
                      )}
                    </div>
                    <ExpenseList budget={budget} myUid={myUid} expenses={shown}
                      onOpen={(expense) => setEditor({ key: Date.now(), expense })} />
                  </section>
                  <RoomsCard budget={budget} myUid={myUid} canEdit={canArrangeRooms} onSave={onSaveRooms} />
                </div>
                <BalancesCard budget={budget} myUid={myUid} onMarkPaid={onMarkPaid} onUndo={onUndo} onCopied={setToast} />
              </div>
            )}
            {!budget.members.find((m) => m.userId === myUid)?.venmo && !budget.members.find((m) => m.userId === myUid)?.paypal && !solo && (
              <p className="text-xs text-muted">
                So the group can pay you back in a tap, add your Venmo or PayPal in{" "}
                <a className="text-amber underline" href={`${routes.profile}?tab=payments`}>your profile</a>.
              </p>
            )}
          </>
        )}
      </main>

      {editor && budget && myUid && (
        <AddExpenseModal key={editor.key} open onClose={() => setEditor(null)} tripId={tripId} budget={budget}
          myUid={myUid} places={places} tripDays={days} expense={editor.expense}
          onSaved={(message) => { setToast(message); reload(); }} />
      )}
      <Toast message={toast} onClose={() => setToast(null)} />
    </div>
  );
}

export default function BudgetPage() {
  return (
    <Suspense fallback={null}>
      <BudgetPageContent />
    </Suspense>
  );
}

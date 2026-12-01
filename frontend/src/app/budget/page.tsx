"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import AddExpenseModal from "@/components/budget/AddExpenseModal";
import BalancesCard from "@/components/budget/BalancesCard";
import BudgetOverview from "@/components/budget/BudgetOverview";
import ExpenseList from "@/components/budget/ExpenseList";
import RoomsCard from "@/components/budget/RoomsCard";
import "@/components/budget/budget.css";
import { AvatarStack, Glyph, MemberOrder, WALLET } from "@/components/budget/visuals";
import TripPageHero, { TripBackLink } from "@/components/trip/TripPageHero";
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
import { readSharedTripWorkspace } from "@/lib/tripPlanCache";
import { useGroupBudget } from "@/lib/useGroupBudget";

function tripDays(trip: TripResponse | null): number {
  if (!trip?.startDate || !trip.endDate) return 0;
  const start = Date.parse(trip.startDate.slice(0, 10));
  const end = Date.parse(trip.endDate.slice(0, 10));
  return Number.isNaN(start) || Number.isNaN(end) ? 0 : Math.round((end - start) / 86_400_000) + 1;
}

function formatDates(startIso: string, endIso: string): string {
  const fmt = (iso: string, withYear: boolean) => new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("en-US",
    { month: "short", day: "numeric", ...(withYear ? { year: "numeric" } : {}) });
  return `${fmt(startIso, false)} – ${fmt(endIso, true)}`;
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

  // Opened from the planner, the trip (its photo, name, dates) and its plan's places are already in this tab's
  // workspace cache: the page shows them at once, and the fetches below bring them up to date.
  const [trip, setTrip] = useState<TripResponse | null>(() => readSharedTripWorkspace(tripId)?.trip ?? null);
  const [places, setPlaces] = useState<ExpensePlace[]>(() => {
    const cached = readSharedTripWorkspace(tripId)?.rawPlanDays;
    return cached?.length ? expensePlaces(cached) : [];
  });
  const [tripError, setTripError] = useState<unknown>(null);
  const [editor, setEditor] = useState<Editor>(null);
  const [toast, setToast] = useState<string | null>(null);

  const group = useGroupBudget(tripId, Boolean(tripId && myUid));
  const { budget, reload } = group;

  useEffect(() => {
    if (!tripId || !myUid) return;
    let cancelled = false;
    // Both at once: neither waits on the other.
    getTrip(tripId).then(
      (loaded) => { if (!cancelled) setTrip(loaded); },
      (err) => { if (!cancelled) setTripError(err); },
    );
    getTripPlan(tripId).then(  // the places to log at; the page works without them
      (plan) => { if (!cancelled) setPlaces(expensePlaces(plan.days ?? [])); },
      () => { /* no plan yet */ },
    );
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
  const people = (budget?.members ?? []).map((m) => ({ uid: m.userId, name: m.username ?? "?" }));
  const dates = trip?.startDate && trip.endDate ? formatDates(trip.startDate, trip.endDate) : null;
  const handlesMissing = budget && myUid && !solo
    && !budget.members.find((m) => m.userId === myUid)?.venmo && !budget.members.find((m) => m.userId === myUid)?.paypal;
  const addExpense = () => setEditor({ key: Date.now(), expense: null });

  return (
    <div className="min-h-screen bg-ground font-body text-ink">
      <MemberOrder.Provider value={people.map((p) => p.uid)}>
      <main className="wp-trip-page">
        <TripBackLink onClick={backToPlanner} />

        {/* The trip's photo, its name and who's going, as the landing page opens */}
        <TripPageHero
          imageUrl={trip?.imageUrl}
          eyebrow="Group budget"
          title={trip?.name ?? budget?.tripName ?? "Budget"}
          meta={
            <>
              {people.length > 0 && <AvatarStack people={people} size={32} />}
              <span>
                {people.length} {people.length === 1 ? "traveler" : "travelers"}
                {dates ? ` · ${dates}` : ""}
                {trip?.destinationSummary ? ` · ${trip.destinationSummary}` : ""}
              </span>
            </>
          }
          actions={budget && !solo ? (
            <button type="button" onClick={addExpense} className="wp-trip-hero-action">
              <span aria-hidden="true">+</span> Add an expense
            </button>
          ) : null}
        />

        {!budget || !myUid ? (
          <div className="flex flex-col gap-4" aria-busy="true" aria-label="Loading the budget">
            <div className="grid gap-3 grid-cols-2 lg:grid-cols-4">
              {[0, 1, 2, 3].map((i) => <div key={i} className="wp-trip-skeleton h-32" />)}
            </div>
            <div className="wp-trip-skeleton h-56" />
          </div>
        ) : (
          <>
            <BudgetOverview budget={budget} myUid={myUid} />
            {solo ? (
              <section className="wp-trip-card border-dashed text-center py-10 flex flex-col items-center gap-3">
                <AvatarStack people={[...people, { uid: "friend-1", name: "+" }, { uid: "friend-2", name: "+" }]} size={40} />
                <h2 className="font-display text-xl font-semibold">Splitting costs with friends?</h2>
                <p className="text-sm text-muted max-w-md">
                  Invite people from the planner&apos;s Members button. Then share rooms, log what each of you paid,
                  split it however you like and pay each other back with Venmo or PayPal.
                </p>
                <Button variant="secondary" onClick={backToPlanner}>Go invite people</Button>
              </section>
            ) : (
              <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] items-start">
                <div className="flex flex-col gap-6 min-w-0">
                  <ExpenseList budget={budget} myUid={myUid} onAdd={addExpense}
                    onOpen={(expense) => setEditor({ key: Date.now(), expense })} />
                  <RoomsCard budget={budget} myUid={myUid} canEdit={canArrangeRooms} onSave={onSaveRooms} />
                </div>
                <div className="flex flex-col gap-4 lg:sticky lg:top-[calc(var(--nav-height)+1.5rem)]">
                  <BalancesCard budget={budget} myUid={myUid} onMarkPaid={onMarkPaid} onUndo={onUndo} onCopied={setToast} />
                  {handlesMissing && (
                    <a href={`${routes.profile}?tab=payments`}
                      className="wp-lift wp-trip-card flex items-center gap-3 no-underline text-ink">
                      <span className="wp-stat-icon" style={{ background: "var(--palette-sun-100)", color: "var(--palette-sun-900)" }}><Glyph d={WALLET} size={17} /></span>
                      <span className="flex-1 text-sm">
                        <strong className="block">Get paid back in a tap</strong>
                        <span className="text-muted">Add your Venmo or PayPal to your profile.</span>
                      </span>
                      <span aria-hidden="true">→</span>
                    </a>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </main>
      </MemberOrder.Provider>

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

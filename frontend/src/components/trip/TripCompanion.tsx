"use client";

import dynamic from "next/dynamic";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";

import { formatUsd } from "@/components/itinerary/BudgetTracker";
import type { TripLocation } from "@/components/planning/types";
import PlaceImage from "@/components/PlaceImage";
import FullTripMap from "@/components/preview/FullTripMap";
import AddActivityPhoto from "@/components/trip/AddActivityPhoto";
import DirectionsMenu, { DirectionsButtons } from "@/components/trip/DirectionsMenu";
import MapPlaceCard from "@/components/trip/MapPlaceCard";
import PlaceReview from "@/components/trip/PlaceReview";
import PlaceReviews from "@/components/trip/PlaceReviews";
import TravelIcon from "@/components/trip/TravelIcon";
import WriteAboutButton from "@/components/trip/WriteAboutButton";
import LogExpenseButton from "@/components/budget/LogExpenseButton";
import { expensesAt, type Expense } from "@/lib/budget";
import { Button, Modal } from "@/components/ui";
import type { AlbumPhoto, JournalEntry, PlanActivityWeather, PlanDayWeather, TripPlanResponse, TripResponse, TripRouteResult } from "@/lib/api";
import { buildTripLogistics, placeAroundVisits, type CalendarLogisticsItem } from "@/lib/calendarLogistics";
import { plannedTravelMinutes, travelBetween, travelText } from "@/lib/stopTravel";
import type { PersonalPlan } from "@/lib/personalPlans";
import {
  activityKey, checkId, personalStops, withPendingChecks, type Checkoff, type CheckoffScope, type PendingCheck,
  type PlaceReviews as Reviews, type TravelState,
} from "@/lib/travel";
import { getNormalizedCoords } from "@/lib/mapCache";
import { adaptPlanToTripLocations } from "@/lib/tripAdapter";
import { entriesForLocation, photosForLocation } from "@/lib/albumPhoto";

// The planner's map (Mapbox GL), loaded with the page's Plan tab.
const TripMap = dynamic(() => import("@/components/TripMap"), {
  ssr: false,
  loading: () => <div className="h-full w-full bg-(--color-surface-muted)" aria-hidden="true" />,
});

export interface TripCompanionProps {
  trip: TripResponse;
  plan: TripPlanResponse;
  route?: TripRouteResult | null;
  /** The traveler's date and time now (tests pass a fixed one). */
  now?: Date;
  /** The trip's uploaded album photos to preview on pins and cards. */
  photos?: AlbumPhoto[];
  /** Journal entries to show as notebook paper pages on pins and cards. */
  journal?: JournalEntry[];
  /** Open a photo full-size. */
  onOpenPhoto?: (photo: AlbumPhoto) => void;
  /** Open a journal entry in full notebook spread. */
  onOpenJournal?: (entry: JournalEntry) => void;
  /** A photo of an activity added to the album from its card (the page's Photos tab shows it). */
  onPhotoAdded?: (photo: AlbumPhoto) => void;
  /** Told the day being looked at (first today's, or the first day): what the page adds photos and entries to. */
  onDayChange?: (day: number) => void;
  /** Write a journal entry about an activity, from its card on the map. */
  onWriteAbout?: (place: TripLocation) => void;
  /** The group's expenses (Story S3-6): what was spent at each place shows on its card, and each place can log one,
   * like writing about it. */
  expenses?: Expense[];
  onLogExpense?: (place: TripLocation) => void;
  onOpenExpense?: (expense: Expense) => void;
  /** An ended trip: shown as it was, with nothing to add to it (no photos or entries from its cards). */
  readOnly?: boolean;
  /** Traveling mode (Story 5): the trip's current day, its finished days and what's checked off. Each day is then a
   * checklist; without it the schedule is only to look at. */
  travel?: TravelState | null;
  /** Check off one of the current day's activities, or undo it. */
  onSetDone?: (day: number, key: string, scope: CheckoffScope, done: boolean) => Promise<void>;
  /** Finish the current day: it's locked, and the trip moves on to the next (or is completed after its last). */
  onFinishDay?: (day: number) => Promise<void>;
  /** The member's own plans of the trip's days (Story 14): a day with one can be switched to it, and checked off
   * for them alone. */
  myPlans?: PersonalPlan[];
  /** The trip's place reviews (Story 5): each place's average and its reviews, shown with it. */
  reviews?: Reviews | null;
  /** The signed-in member: their own review can be edited or deleted. */
  myUid?: string | null;
  /** Their username, shown on what they check off before the backend has answered ("Done 2:14 PM · by ryan"). */
  myUsername?: string | null;
  /** Write or edit the member's review of a place they've checked off. Asked for right after checking one off. */
  onSaveReview?: (key: string, stars: number, text: string) => Promise<void>;
  onDeleteReview?: (key: string) => Promise<void>;
}

type DayState = "finished" | "current" | "upcoming" | null;

const pad = (n: number) => String(n).padStart(2, "0");
const isoDay = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const minutes = (time?: string | null) => {
  const [h, m] = (time ?? "").split(":").map(Number);
  return Number.isFinite(h) ? h * 60 + (m || 0) : null;
};

function clock(time?: string | null): string {
  const t = minutes(time);
  if (t == null) return "";
  const h = Math.floor(t / 60);
  return `${((h + 11) % 12) + 1}:${pad(t % 60)} ${h >= 12 ? "PM" : "AM"}`;
}

/** "HH:MM" of an ISO time, in the traveler's own time zone (for clock()). */
function timeOf(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function LockIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="5" y="11" width="14" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </svg>
  );
}

/** The day's date for its chip: "Mon, Jun 1". */
function dayDate(startDate: string, day: number): string {
  const date = new Date(`${startDate.slice(0, 10)}T00:00:00`);
  date.setDate(date.getDate() + day - 1);
  return date.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

/**
 * A finished trip, to use while on it: its days as a calendar (today first, while it's on), each day's schedule,
 * what's on now and next, directions to each stop (in the maps app the traveler picks: DirectionsMenu), and the day on
 * a map: a pin's place in a card when it's picked, where the traveler is when they ask, and the whole map larger in a
 * pop-up (the trip preview's).
 */
export default function TripCompanion({
  trip, plan, route, now: fixedNow, photos, journal, onOpenPhoto, onOpenJournal, onPhotoAdded, onDayChange, onWriteAbout, readOnly = false,
  expenses, onLogExpense, onOpenExpense,
  travel = null, onSetDone, onFinishDay, myPlans = [], reviews = null, myUid = null, myUsername = null,
  onSaveReview, onDeleteReview,
}: TripCompanionProps) {
  const { locations, days } = useMemo(() => adaptPlanToTripLocations(plan, trip), [plan, trip]);
  const [now, setNow] = useState(() => fixedNow ?? new Date());
  useEffect(() => {
    if (fixedNow) return;
    const timer = window.setInterval(() => setNow(new Date()), 60_000); // now/next move on with the clock
    return () => window.clearInterval(timer);
  }, [fixedNow]);

  // Today's day of the trip while it's on (its days as dated); none before or after it.
  const today = useMemo(() => {
    const at = isoDay(now);
    const index = days.findIndex((d) => d.planDate?.slice(0, 10) === at);
    return index >= 0 ? days[index].dayNumber : null;
  }, [days, now]);
  // Opens on the day the travelers are on (a started trip), else today when its dates match today's, else its first.
  const travelingDay = (travel?.status ?? trip.status) === "traveling" ? (travel?.currentDay ?? trip.currentDay ?? null) : null;
  const [day, setDay] = useState<number>(() => travelingDay ?? today ?? days[0]?.dayNumber ?? 1);
  useEffect(() => {
    onDayChange?.(day);
  }, [day, onDayChange]);
  // When the trip moves on to its next day (this member finished one, or someone else did), the checklist follows.
  const shownTravelDay = useRef(travelingDay);
  useEffect(() => {
    if (travelingDay != null && travelingDay !== shownTravelDay.current) setDay(travelingDay);
    shownTravelDay.current = travelingDay;
  }, [travelingDay]);
  const [picked, setPicked] = useState<string | null>(null);
  // An ended trip can be seen whole, as the planner's All Days: every day's stops, and the whole route on the map.
  const [allDays, setAllDays] = useState(false);
  const showAll = allDays && readOnly;
  // Where the traveler is shows on the map from the start (the browser asks them once); "Hide where I am" stops it.
  const [locating, setLocating] = useState(() => typeof navigator !== "undefined" && navigator.geolocation != null);
  // Turned on by the traveler themselves (not just on by default): only then is a failure worth saying.
  const [asked, setAsked] = useState(false);
  const [me, setMe] = useState<{ lat: number; lng: number; accuracy: number } | null>(null);
  const [locationError, setLocationError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);

  // Where the traveler is, while it's shown: watched, and stopped when they turn it off or leave.
  useEffect(() => {
    const geo = locating ? navigator.geolocation : null;
    if (!geo) return;
    const watch = geo.watchPosition(
      (p) => setMe({ lat: p.coords.latitude, lng: p.coords.longitude, accuracy: p.coords.accuracy }),
      () => {
        // On by default and refused (or unavailable): quietly off, the button there to try again.
        if (asked) setLocationError("Your location couldn't be found. Check that this site may use it.");
        setLocating(false);
      },
      { enableHighAccuracy: true, maximumAge: 15_000 },
    );
    return () => geo.clearWatch(watch);
  }, [locating, asked]);

  const current = days.find((d) => d.dayNumber === day);
  // The member's own plan of this day, when they made one: the day can be switched to it (Group plan / My plan).
  const planDate = current?.planDate?.slice(0, 10) ?? "";
  const myPlan = myPlans.find((p) => p.dayId === planDate && p.activities.length > 0) ?? null;
  const [planView, setPlanView] = useState<CheckoffScope>("group");
  const scope: CheckoffScope = planView === "mine" && myPlan ? "mine" : "group";
  // The day's stops, and every stop for the map: with the member's own plan in place of the group's for this day.
  const shownLocations = useMemo(
    () => (scope === "mine" && myPlan
      ? [...locations.filter((l) => l.dayNumber !== day), ...personalStops(myPlan.activities, day, myPlan.dayId)]
      : locations),
    [scope, myPlan, locations, day],
  );
  const stops = useMemo(
    () => shownLocations.filter((l) => l.dayNumber === day)
      .sort((a, b) => (minutes(a.startTime) ?? 0) - (minutes(b.startTime) ?? 0)),
    [shownLocations, day],
  );

  // Traveling mode: where each day is, and what's checked off on this one (in the plan shown).
  const dayState = (n: number): DayState => {
    if (!travel) return null;
    if (travel.completedDays[String(n)]) return "finished";
    if (travel.status !== "traveling") return null;
    const on = travel.currentDay ?? 1;
    return n === on ? "current" : n > on ? "upcoming" : null;
  };
  const state = dayState(day);
  // Check-offs show the moment they're made: each is laid over the backend's answer until every one in flight has
  // been answered (the page then has the state they made), or taken back if one fails.
  const [optimistic, setOptimistic] = useState<Map<string, PendingCheck & { seq: number }>>(() => new Map());
  const inFlight = useRef(0);
  const seq = useRef(0);
  const checks = useMemo(() => {
    const map = new Map<string, Checkoff>();
    for (const c of withPendingChecks(travel?.checkoffs ?? [], optimistic.values())) {
      if (c.day === day && c.scope === scope) map.set(c.activityKey, c);
    }
    return map;
  }, [travel, optimistic, day, scope]);
  const doneCount = stops.filter((s) => checks.has(activityKey(s))).length;
  const canCheck = state === "current" && Boolean(onSetDone) && !readOnly;
  // The place just checked off, asked about: stars and a review (Skip to leave it).
  const [reviewing, setReviewing] = useState<string | null>(null);
  const reviewedByMe = (key: string) => Boolean(reviews?.reviews.some((r) => r.activityKey === key && r.uid === myUid));
  const [travelError, setTravelError] = useState<string | null>(null);
  const [confirmingFinish, setConfirmingFinish] = useState(false);
  const [finishingDay, setFinishingDay] = useState(false);
  const lastDay = travel ? day >= travel.totalDays : false;

  function toggle(stop: TripLocation, done: boolean) {
    if (!onSetDone) return;
    const key = activityKey(stop);
    const id = checkId(scope, day, key);
    const mine = ++seq.current;
    const checkoff: Checkoff | null = done ? {
      scope, day, activityKey: key, name: stop.name, checkedAt: new Date().toISOString(),
      checkedBy: myUid ?? "", checkedByUsername: myUsername,
    } : null;
    setOptimistic((m) => new Map(m).set(id, { scope, day, activityKey: key, checkoff, seq: mine }));
    setTravelError(null);
    if (done) setReviewing(onSaveReview && !reviewedByMe(key) ? key : null);
    else setReviewing((r) => (r === key ? null : r));
    inFlight.current += 1;
    onSetDone(day, key, scope, done)
      .catch((err: unknown) => {
        setOptimistic((m) => {
          if (m.get(id)?.seq !== mine) return m; // changed again since: that one decides
          const next = new Map(m);
          next.delete(id);
          return next;
        });
        if (done) setReviewing((r) => (r === key ? null : r));
        setTravelError(err instanceof Error && err.message ? err.message : "That didn't save. Try again.");
      })
      .finally(() => {
        inFlight.current -= 1;
        if (inFlight.current === 0) setOptimistic(new Map());
      });
  }

  async function finishDay() {
    if (!onFinishDay) return;
    setFinishingDay(true);
    setTravelError(null);
    try {
      await onFinishDay(day);
      setConfirmingFinish(false);
    } catch (err) {
      setTravelError(err instanceof Error && err.message ? err.message : "We couldn't finish the day. Try again.");
      setConfirmingFinish(false);
    } finally {
      setFinishingDay(false);
    }
  }

  // The trip's flights, long drives and nights (with the hotels picked while planning), by date: the calendar's.
  const logistics = useMemo(() => buildTripLogistics({
    dates: (plan.days ?? []).map((d) => d.date?.slice(0, 10)).filter(Boolean),
    tripType: trip.tripType,
    homeFlight: trip.flightRoute?.hasFlight ? trip.flightRoute.flight ?? null : null,
    originName: trip.startingCity,
    destinationName: trip.primaryDestination ?? trip.destinationSummary,
    sideTripFlights: trip.sideTripFlights ?? null,
    planDays: plan.days,
    hotelsEnabled: trip.preferences?.suggestHotels !== false,
    stays: trip.stayHotels ?? null,
    hotelOptions: trip.hotelOptions ?? null,
    pinnedItems: trip.pinnedItems ?? null,
  }), [plan, trip]);
  // Placed by the times of the stops shown (the member's own plan when that's the one shown).
  const dayLogistics = placeAroundVisits(logistics.get(current?.planDate?.slice(0, 10) ?? "") ?? [],
                                         stops.map((s) => s.startTime));
  const morning = dayLogistics.filter((i) => i.when === "start");
  const evening = dayLogistics.filter((i) => i.when === "end");
  const planned = useMemo(() => plannedTravelMinutes(plan), [plan]);

  // On today's schedule: what's on now (started, not yet over) and what's next.
  const nowMin = now.getHours() * 60 + now.getMinutes();
  const onNow = day === today
    ? stops.find((s) => (minutes(s.startTime) ?? 1e9) <= nowMin && nowMin < (minutes(s.endTime) ?? -1)) ?? null
    : null;
  const next = day === today ? stops.find((s) => (minutes(s.startTime) ?? -1) > nowMin) ?? null : null;
  const selected = shownLocations.find((l) => l.id === picked) ?? null;

  return (
    <div className="wp-companion">
      {/* The trip's days, as a calendar strip: today marked while the trip is on */}
      <div className="wp-companion-days" role="tablist" aria-label="Days of the trip">
        {readOnly && (
          <button
            type="button"
            role="tab"
            aria-selected={showAll}
            className="wp-companion-day"
            onClick={() => {
              setAllDays(true);
              setPicked(null);
            }}
          >
            <span className="wp-companion-day-number">All days</span>
            <span className="wp-companion-day-date">{days.length} {days.length === 1 ? "day" : "days"}</span>
          </button>
        )}
        {days.map((d) => {
          const chip = dayState(d.dayNumber);
          return (
          <button
            key={d.dayNumber}
            type="button"
            role="tab"
            aria-selected={!showAll && day === d.dayNumber}
            className="wp-companion-day"
            data-state={chip ?? undefined}
            onClick={() => {
              setAllDays(false);
              setDay(d.dayNumber);
              setPicked(null);
              setConfirmingFinish(false);
            }}
          >
            <span className="wp-companion-day-number">
              {travel ? `Day ${d.dayNumber}` : d.dayNumber === today ? "Today" : `Day ${d.dayNumber}`}
              {chip === "finished" && <span className="wp-companion-day-mark" aria-label=", finished"> ✓</span>}
            </span>
            <span className="wp-companion-day-date">
              {chip === "current" ? "Current day" : dayDate(trip.startDate, d.dayNumber)}
            </span>
          </button>
          );
        })}
      </div>

      <div className="wp-companion-body">
        {showAll ? (
          <section className="wp-companion-schedule wp-companion-all" aria-label="The whole trip">
            {days.map((d) => {
              const dayStops = locations.filter((l) => l.dayNumber === d.dayNumber)
                .sort((a, b) => (minutes(a.startTime) ?? 0) - (minutes(b.startTime) ?? 0));
              const done = new Set((travel?.checkoffs ?? []).filter((c) => c.day === d.dayNumber).map((c) => c.activityKey));
              return (
                <div key={d.dayNumber} className="wp-companion-all-day">
                  <h3 className="wp-companion-all-title">
                    <button type="button" onClick={() => { setAllDays(false); setDay(d.dayNumber); setPicked(null); }}>
                      Day {d.dayNumber}
                    </button>
                    <span className="wp-companion-muted">{dayDate(trip.startDate, d.dayNumber)}</span>
                  </h3>
                  {dayStops.length === 0 ? (
                    <p className="wp-body-sm wp-companion-muted">Nothing planned.</p>
                  ) : (
                    <ol className="wp-companion-stops">
                      {dayStops.map((s) => (
                        <li key={s.id} className="wp-companion-stop" data-picked={picked === s.id || undefined}
                          data-done={done.has(activityKey(s)) || undefined}>
                          <button type="button" className="wp-companion-stop-main" onClick={() => setPicked(s.id)}
                            aria-label={`Show ${s.name} on the map`}>
                            <span className="wp-companion-time">{clock(s.startTime)}</span>
                            <span className="min-w-0">
                              <span className="wp-companion-stop-name">
                                {s.name}
                                {done.has(activityKey(s)) && <span className="wp-companion-all-done" aria-label=", done"> ✓</span>}
                              </span>
                              {s.category && (
                                <span className="wp-companion-muted wp-companion-stop-meta">{s.category.replace(/_/g, " ")}</span>
                              )}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              );
            })}
          </section>
        ) : (
        <section className="wp-companion-schedule" aria-label={`Day ${day} schedule`}>
          {(onNow || next) && (
            <div className="wp-companion-now" role="status">
              {onNow && (
                <p><span className="wp-companion-now-label">Now</span> {onNow.name}
                  {onNow.endTime && <span className="wp-companion-muted"> · until {clock(onNow.endTime)}</span>}</p>
              )}
              {next && (
                <p><span className="wp-companion-now-label">Next</span> {next.name}
                  <span className="wp-companion-muted"> · {clock(next.startTime)}</span>
                  <DirectionsMenu place={next} />
                </p>
              )}
            </div>
          )}

          <h3 className="wp-companion-title">
            {current?.dayTitle || `Day ${day}`}
          </h3>
          {myPlan && (
            // The group's plan of the day, or the member's own (only they see what they check off on it).
            <div className="wp-segmented wp-companion-plan-switch" role="group" aria-label="Whose plan">
              <button type="button" className="wp-segment" aria-pressed={scope === "group"}
                onClick={() => setPlanView("group")}>Group plan</button>
              <button type="button" className="wp-segment" aria-pressed={scope === "mine"}
                onClick={() => setPlanView("mine")}>My plan</button>
            </div>
          )}
          {state && stops.length > 0 && (
            <div className="wp-companion-checklist-bar">
              <p className="wp-companion-progress" role="status">
                <span className="wp-companion-progress-count">{doneCount} of {stops.length} done</span>
                {state === "finished" && <span className="wp-companion-lock"><LockIcon /> Finished · locked</span>}
                {state === "upcoming" && <span className="wp-companion-muted">Opens once Day {travel?.currentDay ?? 1} is finished</span>}
              </p>
              <span className="wp-companion-progress-track" aria-hidden="true">
                <span className="wp-companion-progress-fill" style={{ width: `${Math.round((doneCount / stops.length) * 100)}%` }} />
              </span>
            </div>
          )}
          {state === "finished" && stops.length === 0 && (
            <p className="wp-companion-lock"><LockIcon /> Finished · locked</p>
          )}
          {travelError && <p className="wp-caption" role="alert" style={{ color: "var(--color-error)" }}>{travelError}</p>}
          <DayWeather weather={plan.days?.find((d) => d.date?.slice(0, 10) === current?.planDate?.slice(0, 10))?.weather}
            nowHour={day === today ? now.getHours() : null} />
          {morning.length > 0 && <TravelRows items={morning} label="Before the day's plans" />}
          {stops.length === 0 ? (
            dayLogistics.length === 0 && <p className="wp-body-sm wp-companion-muted">
              {current?.kind === "departure" ? "Heading home today."
                : current?.kind === "transit"
                  ? (plan.days?.find((d) => d.date?.slice(0, 10) === current?.planDate?.slice(0, 10))?.driveMinutes
                    ? "A day on the road." : "Getting there: nothing is planned until you land.")
                  : "Nothing planned: a free day."}
            </p>
          ) : (
            <ol className="wp-companion-stops">
              {stops.map((s, i) => {
                const live = onNow?.id === s.id;
                const key = activityKey(s);
                const check = checks.get(key);
                const leg = i > 0 ? travelBetween(stops[i - 1], s, planned) : null;
                return (
                  <Fragment key={s.id}>
                  {leg && (
                    <li className="wp-companion-leg" aria-label={`${travelText(leg)} to ${s.name}`}>
                      <TravelIcon kind={leg.mode} />{travelText(leg)}
                    </li>
                  )}
                  <li className="wp-companion-stop" data-now={live || undefined} data-picked={picked === s.id || undefined}
                    data-done={check ? true : undefined}>
                    {state && (
                      <input type="checkbox" className="wp-companion-check" checked={Boolean(check)}
                        disabled={!canCheck}
                        aria-label={`${s.name} done`}
                        title={canCheck ? undefined : state === "finished" ? "This day is finished" : "Not this day yet"}
                        onChange={(e) => toggle(s, e.target.checked)} />
                    )}
                    <button type="button" className="wp-companion-stop-main" onClick={() => setPicked(s.id)}
                      aria-label={`Show ${s.name} on the map`}>
                      <span className="wp-companion-time">
                        {clock(s.startTime)}
                        <StopWeather weather={s.weather} />
                      </span>
                      <span className="wp-companion-stop-body">
                        <PlaceImage name={s.name} lat={getNormalizedCoords(s)?.lat} lng={getNormalizedCoords(s)?.lng}
                          imageUrl={s.imageUrl} stored={s} showCredit={false} priority={i < 4}
                          className="wp-companion-stop-photo" />
                        <span className="min-w-0">
                        <span className="wp-companion-stop-name">{s.name}</span>
                        <span className="wp-companion-muted wp-companion-stop-meta">
                          {[s.category?.replace(/_/g, " "),
                            s.endTime ? `until ${clock(s.endTime)}` : null,
                            s.estimatedCostUsd != null ? (s.estimatedCostUsd > 0 ? formatUsd(s.estimatedCostUsd) : "Free") : null,
                          ].filter(Boolean).join(" · ")}
                        </span>
                        {s.address && <span className="wp-companion-muted wp-companion-stop-meta">{s.address}</span>}
                        {check && (
                          <span className="wp-companion-done">
                            Done {clock(timeOf(check.checkedAt))}
                            {scope === "group" && check.checkedByUsername ? ` · by ${check.checkedByUsername}` : ""}
                          </span>
                        )}
                        </span>
                      </span>
                    </button>
                    {/* Add to the album and the journal right from the checklist (directions are on the map's card) */}
                    {!readOnly && (
                      <span className="wp-companion-stop-actions">
                        <AddActivityPhoto tripId={trip.id} place={s} onAdded={onPhotoAdded} />
                        {onWriteAbout && <WriteAboutButton place={s} onWrite={onWriteAbout} />}
                        {onLogExpense && <LogExpenseButton place={s} onLog={onLogExpense} />}
                      </span>
                    )}
                  </li>
                  {/* Its reviews, and asking for the member's own once it's checked off */}
                  {(reviews || reviewing === key) && (
                    <li className="wp-companion-review-row">
                      {reviewing === key && onSaveReview ? (
                        <PlaceReview placeName={s.name}
                          onSave={async (stars, text) => { await onSaveReview(key, stars, text); setReviewing(null); }}
                          onCancel={() => setReviewing(null)} />
                      ) : (
                        <PlaceReviews placeKey={key} placeName={s.name} reviews={reviews} myUid={myUid}
                          onSave={onSaveReview} onDelete={onDeleteReview} canReview={Boolean(check)} />
                      )}
                    </li>
                  )}
                  </Fragment>
                );
              })}
            </ol>
          )}
          {evening.length > 0 && <TravelRows items={evening} label="After the day's plans" />}
          {state === "current" && onFinishDay && !readOnly && (
            <div className="wp-companion-finish">
              <Button size="sm" onClick={() => { setTravelError(null); setConfirmingFinish(true); }}>
                {lastDay ? "Finish the trip" : `Finish Day ${day}`}
              </Button>
            </div>
          )}
        </section>
        )}

        <section className="wp-companion-map" aria-label={showAll ? "Map of the whole trip" : `Map of day ${day}`}>
          <div className="wp-companion-map-canvas">
            <TripMap
              locations={shownLocations}
              selectedLocation={selected}
              onSelectLocation={(l) => setPicked(l.id)}
              selectedDay={showAll ? null : day}
              tripId={trip.id}
              albumPhotos={photos}
              journalEntries={journal}
              onOpenPhoto={onOpenPhoto}
              onOpenJournal={onOpenJournal}
              tripType={trip.tripType}
              routePoints={route?.points ?? null}
              routeDistance={route?.distanceText}
              routeDuration={route?.durationText}
              startCityName={trip.startingCity}
              destinationCityName={trip.primaryDestination}
              selfPosition={me}
            />
            {/* A picked pin's (or stop's) place, over the map */}
            {selected && (
              <MapPlaceCard
                place={selected}
                tripId={trip.id}
                photos={photosForLocation(photos, selected)}
                journalEntries={entriesForLocation(journal, selected)}
                onOpenPhoto={onOpenPhoto}
                onOpenJournal={onOpenJournal}
                expenses={expensesAt(expenses, selected)}
                onOpenExpense={onOpenExpense}
                onClose={() => setPicked(null)}
                actions={(
                  <>
                    <DirectionsButtons place={selected} />
                    {reviews && (
                      <PlaceReviews key={selected.id} placeKey={activityKey(selected)} placeName={selected.name}
                        reviews={reviews} myUid={myUid} onSave={onSaveReview} onDelete={onDeleteReview}
                        canReview={checks.has(activityKey(selected))} />
                    )}
                  </>
                )}
                photoAction={readOnly ? undefined : (
                  <>
                    <AddActivityPhoto key={selected.id} tripId={trip.id} place={selected} onAdded={onPhotoAdded} />
                    {onWriteAbout && <WriteAboutButton place={selected} onWrite={onWriteAbout} />}
                    {onLogExpense && <LogExpenseButton place={selected} onLog={onLogExpense} />}
                  </>
                )} />
            )}
          </div>
          <div className="wp-companion-map-bar">
            <button type="button" className="wp-companion-locate" aria-pressed={locating}
              onClick={() => {
                setLocationError(null);
                if (locating) {
                  setLocating(false);
                  setMe(null);
                } else if (navigator.geolocation == null) {
                  setLocationError("This browser can't share where you are.");
                } else {
                  setAsked(true);
                  setLocating(true);
                }
              }}>
              {locating ? "Hide where I am" : "Show where I am"}
            </button>
            {locationError && <span className="wp-caption" role="alert" style={{ color: "var(--color-error)" }}>{locationError}</span>}
            {/* The whole map larger, in the trip preview's pop-up, on this day */}
            <button type="button" className="wp-companion-expand" onClick={() => setExpanded(true)}
              aria-label="Expand the map">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
                strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
              </svg>
              Expand
            </button>
          </div>
        </section>
      </div>

      {confirmingFinish && (
        <Modal open busy={finishingDay} onClose={() => !finishingDay && setConfirmingFinish(false)}
          title={lastDay ? "Finish the trip?" : `Finish Day ${day}?`}
          description={lastDay ? "This is the trip's last day: finishing it completes the trip." : "The trip moves on to the next day."}
          footer={
            <>
              <Button variant="secondary" onClick={() => setConfirmingFinish(false)} disabled={finishingDay}>Not yet</Button>
              <Button onClick={() => void finishDay()} loading={finishingDay}>{lastDay ? "Finish the trip" : "Finish day"}</Button>
            </>
          }>
          <p className="wp-body">
            {stops.length - doneCount > 0
              ? `${stops.length - doneCount} of the day's ${stops.length} ${stops.length === 1 ? "activity" : "activities"} ${stops.length - doneCount === 1 ? "isn't" : "aren't"} checked off. `
              : "Everything on the day is checked off. "}
            A finished day is locked for everyone on the trip: its check-offs can&apos;t be changed after.
          </p>
        </Modal>
      )}

      {expanded && (
        <FullTripMap trip={trip} plan={plan} route={route} initialDay={day} withDirections
          photos={photos} journal={journal} onOpenPhoto={onOpenPhoto} onOpenJournal={onOpenJournal}
          onPhotoAdded={onPhotoAdded} onClose={() => setExpanded(false)}
          expenses={expenses}
          onOpenExpense={onOpenExpense ? (expense) => {
            setExpanded(false); // the form opens over the page, not over the map
            onOpenExpense(expense);
          } : undefined}
          onLogExpense={onLogExpense ? (place) => {
            setExpanded(false);
            onLogExpense(place);
          } : undefined}
          onWriteAbout={onWriteAbout ? (place) => {
            setExpanded(false); // the journal opens over the page, not over the map
            onWriteAbout(place);
          } : undefined} />
      )}
    </div>
  );
}

const KIND_LABEL: Record<CalendarLogisticsItem["kind"], string> = {
  flight: "Flight", drive: "Drive", checkin: "Check in", night: "Overnight", checkout: "Check out",
};

/** A day's flights, drives and hotel nights: before its visits (a morning flight, checking out) or after them. */
function TravelRows({ items, label }: { items: CalendarLogisticsItem[]; label: string }) {
  return (
    <ul className="wp-companion-travel" aria-label={label}>
      {items.map((item) => (
        <li key={item.id} className="wp-companion-travel-item" data-kind={item.kind}>
          <span className="wp-companion-travel-icon"><TravelIcon kind={item.kind} /></span>
          <span className="min-w-0">
            <span className="wp-companion-travel-kind">{KIND_LABEL[item.kind]}</span>
            <span className="wp-companion-stop-name">{item.title}</span>
            <span className="wp-companion-muted wp-companion-travel-meta">
              {[item.time ? `${clock(item.time)}${item.endTime ? ` – ${clock(item.endTime)}` : ""}` : null,
                item.durationText, item.detail].filter(Boolean).join(" · ")}
            </span>
          </span>
        </li>
      ))}
    </ul>
  );
}

const unitOf = (u?: string | null) => (u === "C" || u?.toLowerCase() === "celsius" ? "C" : "F");
/** The hour of "2026-06-01T09:00" or "09:00". */
const hourOf = (time?: string | null) => {
  const m = time?.match(/(\d{2}):\d{2}/);
  return m ? Number(m[1]) : null;
};
const hourLabel = (h: number) => `${((h + 11) % 12) + 1} ${h >= 12 ? "PM" : "AM"}`;

/**
 * The day's weather: a line for the whole day (what it'll be like, its high and low, the chance of rain, sunrise to
 * sunset), then hour by hour across its waking hours, the hour it is now marked while the day is today.
 */
function DayWeather({ weather, nowHour }: { weather?: PlanDayWeather | null; nowHour: number | null }) {
  if (!weather || (weather.maxTemperature == null && weather.minTemperature == null && !weather.condition)) return null;
  const unit = unitOf(weather.temperatureUnit);
  const deg = (t?: number | null) => (t == null ? null : `${Math.round(t)}°${unit}`);
  const temps = [deg(weather.maxTemperature), deg(weather.minTemperature)].filter(Boolean).join(" / ");
  const sun = (t?: string | null) => clock(t?.match(/\d{2}:\d{2}/)?.[0]);
  const all = (weather.hourlyForecast ?? []).filter((p) => hourOf(p.time) != null);
  // Waking hours (6 AM to 10 PM) when the whole day is there.
  const waking = all.filter((p) => { const h = hourOf(p.time)!; return h >= 6 && h <= 22; });
  const hours = all.length > 12 && waking.length > 0 ? waking : all;
  return (
    <div className="wp-companion-weather-box">
      <p className="wp-companion-weather" aria-label="The day's weather">
        <WeatherIcon condition={weather.condition ?? ""} />
        <span>
          {[weather.condition, temps || null,
            weather.precipitationLikelihood != null ? `${Math.round(weather.precipitationLikelihood)}% chance of rain` : null,
            weather.sunrise && weather.sunset ? `${sun(weather.sunrise)} – ${sun(weather.sunset)} daylight` : null,
          ].filter(Boolean).join(" · ")}
          {weather.isHistoricalAverage && <span className="wp-companion-muted"> (typical for the time of year)</span>}
        </span>
      </p>
      {hours.length > 0 && (
        <ol className="wp-companion-hours" aria-label="Hour by hour">
          {hours.map((p) => {
            const h = hourOf(p.time)!;
            const rain = p.precipitationLikelihood != null ? Math.round(p.precipitationLikelihood) : null;
            return (
              <li key={p.time} className="wp-companion-hour" data-now={h === nowHour || undefined}
                aria-label={[h === nowHour ? "Now" : hourLabel(h), p.condition, deg(p.temperature),
                  rain ? `${rain}% rain` : null].filter(Boolean).join(", ")}>
                <span className="wp-companion-hour-time">{h === nowHour ? "Now" : hourLabel(h)}</span>
                <WeatherIcon condition={p.condition ?? ""} />
                <span className="wp-companion-hour-temp">{p.temperature != null ? `${Math.round(p.temperature)}°` : "–"}</span>
                <span className="wp-companion-hour-rain">{rain != null && rain > 0 ? `${rain}%` : "\u00a0"}</span>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

/** An activity's weather when it's on: its icon and temperature, and the chance of rain when it's worth knowing. */
function StopWeather({ weather }: { weather?: PlanActivityWeather | null }) {
  if (!weather || weather.temperature == null) return null;
  const rain = weather.precipitationLikelihood != null ? Math.round(weather.precipitationLikelihood) : null;
  const text = `${Math.round(weather.temperature)}°${unitOf(weather.temperatureUnit)}`;
  return (
    <span className="wp-companion-stop-weather"
      aria-label={[`${weather.condition ?? "Weather"}, ${text}`, rain != null && rain >= 30 ? `${rain}% chance of rain` : null]
        .filter(Boolean).join(", ")}>
      <WeatherIcon condition={weather.condition ?? ""} />
      {text}
      {rain != null && rain >= 30 && <span className="wp-companion-stop-rain">{rain}%</span>}
    </span>
  );
}

/** A simple line icon for the weather: sun, cloud, rain or snow. */
function WeatherIcon({ condition }: { condition: string }) {
  const c = condition.toLowerCase();
  const path = /snow/.test(c)
    ? "M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9"
    : /rain|drizzle|shower|storm|thunder/.test(c)
    ? "M7 15a4 4 0 1 1 1-7.9A5 5 0 0 1 18 9a3 3 0 0 1 0 6zM9 18l-1 3M13 18l-1 3M17 18l-1 3"
    : /cloud|overcast|fog/.test(c)
    ? "M7 18a4 4 0 1 1 1-7.9A5 5 0 0 1 18 12a3 3 0 0 1 0 6z"
    : "M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10zM12 1v2M12 21v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M1 12h2M21 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4";
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="flex-none">
      <path d={path} />
    </svg>
  );
}

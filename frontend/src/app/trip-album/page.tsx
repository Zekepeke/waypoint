"use client";

import Link from "next/link";
import TripPageHero from "@/components/trip/TripPageHero";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";

import type { TripLocation } from "@/components/planning/types";
import AddExpenseModal from "@/components/budget/AddExpenseModal";
import TripMembersPanel from "@/components/planning/TripMembersPanel";
import TripCompanion from "@/components/trip/TripCompanion";
import TripReviewsPanel from "@/components/trip/TripReviewsPanel";
import TripWrapUp, { type WrapUpRatings } from "@/components/trip/TripWrapUp";
import { Button, Modal, Toast } from "@/components/ui";
import { expensePlaces, presetFromPlace, type Expense, type ExpensePreset } from "@/lib/budget";
import { useGroupBudget } from "@/lib/useGroupBudget";
import { useAuth } from "@/context/AuthContext";
import {
  ApiError,
  addAlbumPhoto,
  addJournalEntry,
  deleteAlbumPhoto,
  deleteJournalEntry,
  downloadTripMemories,
  saveFinalJournalEntry,
  getTripAlbum,
  getTripJournal,
  endTrip,
  finishTravelDay,
  getTripWorkspace,
  setTripFinished,
  type AlbumLocation,
  type AlbumPhoto,
  type JournalEntry,
  type TripWorkspace,
} from "@/lib/api";
import {
  albumImage,
  albumPlaces,
  dayOfTrip,
  nearestPlace,
  onDay,
  orderOn,
  prepareAlbumPhoto,
  type AlbumPlace,
  type PreparedAlbumPhoto,
} from "@/lib/albumPhoto";
import { fetchPersonalPlans, type PersonalPlan } from "@/lib/personalPlans";
import { shortPlaces } from "@/lib/placeNames";
import {
  deletePlaceReview,
  getPlaceReviews,
  getTravelState,
  getTripReviews,
  ratablePlaces,
  savePlaceReview,
  saveTripReview,
  setActivityDone,
  type CheckoffScope,
  type PlaceReviews,
  type TravelState,
  type TripReviews,
} from "@/lib/travel";
import { ACCEPT_ATTRIBUTE, TripPhotoError } from "@/lib/tripPhoto";

/**
 * A started trip, for the people on it (Story 5): its days one at a time as a checklist (Today), and its shared photo
 * album and journal. Photos are checked, compressed, and their day and place filled in from the photo when it says;
 * each is tagged with its day and place, and everyone's are shown by day.
 */

const CUSTOM = "__custom";
/** How often the album asks for everyone's new photos and entries while it's on screen. */
const LIVE_MS = 20_000;

interface Staged {
  key: string;
  fileName: string;
  status: "preparing" | "ready" | "uploading" | "failed";
  error?: string;
  photo?: PreparedAlbumPhoto;
  day: number | null;
  /** A place's key, CUSTOM for a typed name, or "" for none. */
  place: string;
  customName: string;
  caption: string;
  /** What came from the photo itself, to say so. */
  filled: { day: boolean; place: boolean };
}

function dayLabel(startDate: string, day: number): string {
  const date = new Date(`${startDate.slice(0, 10)}T00:00:00`);
  date.setDate(date.getDate() + day - 1);
  return `Day ${day} · ${date.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}`;
}

function dateRange(start: string, end: string): string {
  const fmt = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
  return start.slice(0, 10) === end.slice(0, 10) ? fmt(start) : `${fmt(start)} – ${fmt(end)}`;
}

function tripLength(trip: { startDate: string; endDate: string }): number {
  const ms = Date.parse(trip.endDate) - Date.parse(trip.startDate);
  return Number.isFinite(ms) ? Math.max(1, Math.round(ms / 86_400_000) + 1) : 1;
}



function AlbumImage({ tripId, photo, size, className, alt }: {
  tripId: string; photo: AlbumPhoto; size: "thumb" | "full"; className?: string; alt: string;
}) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    albumImage(tripId, photo.id, size).then(
      (url) => live && setSrc(url),
      () => live && setFailed(true),
    );
    return () => {
      live = false;
    };
  }, [tripId, photo.id, size]);
  if (failed) return <div className={`wp-album-missing ${className ?? ""}`}>Couldn&apos;t load this photo</div>;
  if (!src) return <div className={`wp-skeleton ${className ?? ""}`} aria-hidden="true" />;
  // A blob of the member's own album: not something next/image can optimize.
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={src} alt={alt} className={className} />;
}

/**
 * Who added a photo, as their profile circle over the album's tile: their photo, else their username's first letter.
 * Drawn by the page over the tile, so it's never part of the photo itself (downloads and the slideshow are without it).
 */
function AddedBy({ photo, member }: { photo: AlbumPhoto; member?: { username?: string; photoUrl?: string | null } }) {
  const name = member?.username || photo.uploadedByUsername || "";
  const title = name ? `Added by @${name}` : "Added by someone on the trip";
  return member?.photoUrl ? (
    // eslint-disable-next-line @next/next/no-img-element -- profile photos come from any host
    <img className="wp-avatar wp-album-tile-by" src={member.photoUrl} alt="" title={title} aria-hidden="true"
      referrerPolicy="no-referrer" />
  ) : (
    <span className="wp-avatar wp-album-tile-by" title={title} aria-hidden="true">{(name || "?").charAt(0).toUpperCase()}</span>
  );
}

/** The trip's places to tag a photo or entry with: with a day picked, only that day's (and the destinations). */
function PlaceSelect({ places, value, onChange, id, day = null }: {
  places: AlbumPlace[]; value: string; onChange: (v: string) => void; id: string;
  /** The day picked first: its places only. Null: every day's. */
  day?: number | null;
}) {
  const byDay = new Map<number, AlbumPlace[]>();
  const stops: AlbumPlace[] = [];
  for (const p of places.filter((place) => onDay(place, day))) {
    if (p.day == null) stops.push(p);
    else {
      const shownOn = day ?? p.day; // under the picked day, else under its first
      byDay.set(shownOn, [...(byDay.get(shownOn) ?? []), p]);
    }
  }
  // Each day's places in the order the day visits them.
  for (const [d, list] of byDay) list.sort((a, b) => orderOn(a, d) - orderOn(b, d));
  return (
    <select id={id} className="wp-control" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">No place</option>
      {[...byDay.entries()].map(([day, list]) => (
        <optgroup key={day} label={`Day ${day}`}>
          {list.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
        </optgroup>
      ))}
      {stops.length > 0 && (
        <optgroup label="Destinations">
          {stops.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
        </optgroup>
      )}
      <option value={CUSTOM}>Somewhere else…</option>
    </select>
  );
}

interface Group {
  key: string;
  label: string;
  photos: AlbumPhoto[];
  /** Journal entries about the same day or place, shown above its photos. */
  entries: JournalEntry[];
}

const FAR = "9999";
/** Within a group: by day, then when taken, then when added. */
const inOrder = (list: AlbumPhoto[]) =>
  [...list].sort((a, b) =>
    (a.day ?? 1e4) - (b.day ?? 1e4) || (a.takenAt ?? FAR).localeCompare(b.takenAt ?? FAR)
    || a.createdAt.localeCompare(b.createdAt));
const entriesInOrder = (list: JournalEntry[]) =>
  [...list].sort((a, b) => (a.day ?? 1e4) - (b.day ?? 1e4) || a.createdAt.localeCompare(b.createdAt));

/**
 * One group per day of the trip that has photos or journal entries, in order, then the ones without a day, then the
 * members' final entries about the whole trip.
 */
function byDay(photos: AlbumPhoto[], entries: JournalEntry[], days: number, startDate: string): Group[] {
  return [
    ...Array.from({ length: days }, (_, i) => ({ key: `d${i + 1}`, label: dayLabel(startDate, i + 1),
      photos: inOrder(photos.filter((p) => p.day === i + 1)),
      entries: entriesInOrder(entries.filter((e) => e.day === i + 1)) })),
    { key: "none", label: "Other moments", photos: inOrder(photos.filter((p) => p.day == null)),
      entries: entriesInOrder(entries.filter((e) => e.day == null && !e.isFinal)) },
    { key: "final", label: "Final thoughts", photos: [], entries: entriesInOrder(entries.filter((e) => e.isFinal)) },
  ].filter((g) => g.photos.length + g.entries.length > 0);
}


/** A place's name as photos and entries are grouped and filtered by ("" for none). */
const placeName = (l: { location: AlbumLocation | null }) => l.location?.name.trim() || "";

/**
 * The photos a journal entry goes with: about an activity (it has a place), the photos from that place on its day;
 * about a day (no place), all of that day's photos. An entry with no day has none (unless it names a place: then
 * that place's, any day).
 */
function photosFor(entry: JournalEntry, photos: AlbumPhoto[]): AlbumPhoto[] {
  const place = placeName(entry);
  if (entry.day == null) return place ? inOrder(photos.filter((p) => placeName(p) === place)) : [];
  return inOrder(photos.filter((p) => p.day === entry.day && (!place || placeName(p) === place)));
}

/** Today's day of the trip while it's on (a journal entry is most likely about today); null otherwise. */
function todayOfTrip(startDate: string, days: number): number | null {
  const start = new Date(`${startDate.slice(0, 10)}T00:00:00`);
  const now = new Date();
  const day = Math.floor((new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() - start.getTime()) / 86_400_000) + 1;
  return day >= 1 && day <= days ? day : null;
}

/**
 * How far through the trip the travelers are, as a bar (Story 5): the days they've finished, of all of them, and the
 * day they're on. Completed once its last day is finished (or the owner ended it early).
 */
function TripProgress({ days, currentDay, finished, completed }: {
  days: number; currentDay: number; finished: number; completed: boolean;
}) {
  const label = completed ? "Trip complete" : `Day ${currentDay} of ${days}`;
  const left = days - currentDay;
  const share = completed ? 1 : Math.min(1, finished / days);
  return (
    <div className="wp-trip-progress">
      <div className="wp-trip-progress-label">
        <span>{label}</span>
        {!completed && (
          <span className="wp-trip-progress-left">
            {finished} of {days} {days === 1 ? "day" : "days"} finished · {left === 0 ? "Last day" : `${left} to go`}
          </span>
        )}
      </div>
      <div className="wp-trip-progress-track" role="progressbar" aria-label="How far into the trip"
        aria-valuemin={0} aria-valuemax={days} aria-valuenow={completed ? days : finished} aria-valuetext={label}>
        <span className="wp-trip-progress-fill" style={{ width: `${Math.round(share * 100)}%` }} />
        {Array.from({ length: Math.max(0, days - 1) }, (_, i) => (
          <span key={i} className="wp-trip-progress-tick" style={{ left: `${((i + 1) / days) * 100}%` }} aria-hidden="true" />
        ))}
      </div>
    </div>
  );
}

/** The round + button at the bottom left, and what it opens to: add photos, or write a journal entry. */
function AddMenu({ open, onToggle, onPhotos, onJournal, disabled }: {
  open: boolean;
  onToggle: (open: boolean) => void;
  onPhotos: () => void;
  onJournal: () => void;
  disabled: boolean;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) onToggle(false);
    };
    const escape = (e: KeyboardEvent) => e.key === "Escape" && onToggle(false);
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", escape);
    };
  }, [open, onToggle]);
  return (
    <div ref={box} className="wp-fab" data-open={open || undefined}>
      {open && (
        <div className="wp-fab-menu" role="menu" aria-label="Add to the album">
          <button type="button" role="menuitem" className="wp-fab-option" onClick={onPhotos} disabled={disabled}>
            <svg className="wp-fab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M4 8h3l2-3h6l2 3h3v11H4z" />
              <circle cx="12" cy="13" r="3.5" />
            </svg>
            Add photos
          </button>
          <button type="button" role="menuitem" className="wp-fab-option" onClick={onJournal}>
            <svg className="wp-fab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
              strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M15.5 4.5l4 4L9 19H5v-4z" />
              <path d="M13.5 6.5l4 4" />
            </svg>
            Write a journal entry
          </button>
        </div>
      )}
      <button type="button" className="wp-fab-button" aria-expanded={open} aria-haspopup="menu"
        aria-label={open ? "Close" : "Add to the album"} onClick={() => onToggle(!open)}>
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"
          strokeLinecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
      </button>
    </div>
  );
}

function AlbumContent() {
  const tripId = useSearchParams().get("id");
  const { firebaseUser, profile } = useAuth();
  const uid = firebaseUser?.uid ?? null;
  const [workspace, setWorkspace] = useState<TripWorkspace | null>(null);
  const [photos, setPhotos] = useState<AlbumPhoto[] | null>(null);
  const [remaining, setRemaining] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [staged, setStaged] = useState<Staged[]>([]);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [opened, setOpened] = useState<AlbumPhoto | null>(null);
  // How the album is laid out: by the trip's days, or by where the photos were taken.
  // Narrowing the album: one day, one place, or both (null: all of them).
  const [dayFilter, setDayFilter] = useState<number | "none" | null>(null);
  const [placeFilter, setPlaceFilter] = useState<string | null>(null);
  // The trip's schedule and map first (what's used on the trip), its photos a tab away.
  const [view, setView] = useState<"plan" | "photos" | "journal" | "reviews">("plan");
  // A journal entry opened: on its page, with the photos of its day (and place) beside it.
  const [openedEntry, setOpenedEntry] = useState<JournalEntry | null>(null);
  // The day the Plan tab shows (today's while the trip is on, else the first): what's added there is about it.
  const [planDay, setPlanDay] = useState<number | null>(null);
  // The journal, and what's being added: the + button's menu, then photos or an entry, each in a pop-up.
  const [journal, setJournal] = useState<JournalEntry[]>([]);
  const [menuOpen, setMenuOpen] = useState(false);
  const [addingPhotos, setAddingPhotos] = useState(false);
  const [writing, setWriting] = useState(false);
  const [draft, setDraft] = useState({ text: "", day: null as number | null, place: "", customName: "", isShared: true });
  const [visibilityFilter, setVisibilityFilter] = useState<"all" | "shared" | "personal">("all");
  const [saving, setSaving] = useState(false);
  const [draftError, setDraftError] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [copied, setCopied] = useState(false);
  // Traveling mode: the trip's current day and what's checked off, and the member's own plans of its days.
  const [travel, setTravel] = useState<TravelState | null>(null);
  const [myPlans, setMyPlans] = useState<PersonalPlan[]>([]);
  const [reviews, setReviews] = useState<PlaceReviews | null>(null);
  // Each member's rating of the whole trip: given in the wrap-up, before the trip is ended.
  const [tripReviews, setTripReviews] = useState<TripReviews | null>(null);
  // The wrap-up open: ending the trip early (the owner), finishing its last day, or rating it on its own.
  const [wrapUp, setWrapUp] = useState<"end" | "finish" | "rate" | null>(null);
  const [downloading, setDownloading] = useState<"album" | "journal" | "memories" | null>(null);
  // The finished trip's banner download fails beside its button (the tabs' own show under the tabs).
  const [memoriesError, setMemoriesError] = useState<string | null>(null);
  // Who's on the trip: inviting and removing people goes on while the trip is on, as while it's planned.
  const [membersOpen, setMembersOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const counter = useRef(0);

  useEffect(() => {
    if (!tripId || !uid) return;
    let live = true;
    Promise.all([getTripWorkspace(tripId), getTripAlbum(tripId), getTripJournal(tripId).catch(() => ({ entries: [] })),
      getTravelState(tripId).catch(() => null), fetchPersonalPlans(tripId).catch(() => []),
      getPlaceReviews(tripId).catch(() => null), getTripReviews(tripId).catch(() => null)])
      .then(([w, album, notes, state, plans, placeReviews, ratings]) => {
        if (!live) return;
        setWorkspace(w);
        setPhotos(album.photos);
        setRemaining(album.remaining);
        setJournal(notes.entries);
        setTravel(state);
        setMyPlans(plans);
        setReviews(placeReviews);
        setTripReviews(ratings);
      })
      .catch((err: unknown) => {
        if (!live) return;
        setError(err instanceof ApiError && err.status === 403
          ? "Only the people on this trip can see its photo album."
          : err instanceof ApiError && err.status === 404 ? "This trip doesn't exist any more."
          : "We couldn't load the album right now. Try again in a moment.");
      });
    return () => {
      live = false;
    };
  }, [tripId, uid]);

  // The checklist shows a check-off at once and sends it in the background, so several can be in flight together.
  // Each answer is the whole state, and one answered early may not have the others yet: the state is taken once the
  // last is answered (asked for again when they overlapped, so every one is in it).
  const checksInFlight = useRef(0);
  const checksOverlapped = useRef(false);
  const checkFailed = useRef(false);
  const checkEdits = useRef(0);
  async function setDone(day: number, key: string, scope: CheckoffScope, done: boolean) {
    if (!tripId) return;
    if (checksInFlight.current > 0) checksOverlapped.current = true;
    checksInFlight.current += 1;
    checkEdits.current += 1;
    let answer: TravelState | null = null;
    let failure: unknown = null;
    try {
      answer = await setActivityDone(tripId, day, key, scope, done);
    } catch (err) {
      failure = err;
      checkFailed.current = true;
    }
    try {
      if (checksInFlight.current === 1) {
        const stale = checksOverlapped.current || checkFailed.current;
        const state = stale ? await getTravelState(tripId).catch(() => answer) : answer;
        if (state) setTravel(state);
      }
    } finally {
      checksInFlight.current -= 1;
      if (checksInFlight.current === 0) {
        checksOverlapped.current = false;
        checkFailed.current = false;
      }
    }
    if (failure) throw failure;
  }
  // Live: everyone's new photos and entries show up without a reload. Asked for again every LIVE_MS while the page is
  // on screen, and at once when it's come back to (another tab, the phone unlocked); never while it's hidden.
  const finished = Boolean(workspace?.trip.finishedAt);
  useEffect(() => {
    if (!tripId || !finished) return;
    let live = true;
    const refresh = () => {
      if (document.visibilityState !== "visible") return;
      const edits = checkEdits.current;
      Promise.all([getTripAlbum(tripId), getTripJournal(tripId), getTravelState(tripId), getPlaceReviews(tripId),
        getTripReviews(tripId).catch(() => null)])
        .then(([album, notes, state, placeReviews, ratings]) => {
          if (!live) return;
          setPhotos(album.photos);
          setRemaining(album.remaining);
          setJournal(notes.entries);
          // Other members' check-offs, and the day they've moved the trip on to; not when the member checked something
          // off meanwhile (this answer may be from before it).
          if (checkEdits.current === edits && checksInFlight.current === 0) setTravel(state);
          setReviews(placeReviews);
          if (ratings) setTripReviews(ratings);
        })
        .catch(() => {}); // tried again on the next tick
    };
    const timer = window.setInterval(refresh, LIVE_MS);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      live = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [tripId, finished]);

  const trip = workspace?.trip ?? null;
  const places = useMemo(
    () => (workspace ? albumPlaces(workspace.plan.days, workspace.plan.stops) : []),
    [workspace],
  );
  const days = trip ? tripLength(trip) : 0;
  // The places the wrap-up asks members to rate: every place on the group's plan, once each.
  const toRate = useMemo(
    () => (workspace ? ratablePlaces(workspace.plan.days, workspace.trip.startDate) : []),
    [workspace],
  );
  // The group budget (Story S3-6): what was spent at each place shows on its card, and a place can log an expense,
  // the way it can be written about. Members only.
  const isMember = Boolean(uid && trip?.tripMembers?.[uid]);
  const groupBudget = useGroupBudget(tripId, isMember);
  const [expenseEditor, setExpenseEditor] = useState<
    { key: number; expense: Expense | null; preset: ExpensePreset | null } | null
  >(null);
  const [expenseNotice, setExpenseNotice] = useState<string | null>(null);
  const placesToLog = useMemo(() => (workspace ? expensePlaces(workspace.plan.days) : []), [workspace]);
  // A day's entries in the order of its activities, the ones about no activity of that day last.
  const entryOrder = (e: JournalEntry) =>
    orderOn(places.find((p) => (e.location?.placeId && p.placeId === e.location.placeId) || p.name === e.location?.name),
      e.day);

  // Write about one of the trip's activities (from its card on the map): its day and place already picked.
  const writeAbout = useCallback((activity: TripLocation) => {
    const key = activity.placeId || activity.name;
    setDraft({ text: "", day: activity.dayNumber ?? null, place: places.some((p) => p.key === key) ? key : "", customName: "", isShared: true });
    setDraftError(null);
    setWriting(true);
  }, [places]);
  const isOwner = Boolean(trip && uid && trip.tripMembers?.[uid]?.role === "owner");
  const router = useRouter();
  const [reopening, setReopening] = useState(false);
  // Completed: its last day finished, or ended early by the owner (here, or by someone else since it was opened).
  const ended = Boolean(trip?.endedAt) || travel?.status === "completed" || trip?.status === "completed";

  // Check off one of the current day's activities, or undo it: the answer is the trip's whole travel state.
  // Review a place the member checked off (or edit their review), and delete their own.
  const saveReview = useCallback(async (key: string, stars: number, text: string) => {
    if (!tripId) return;
    setReviews(await savePlaceReview(tripId, key, stars, text));
  }, [tripId]);
  const deleteReview = useCallback(async (key: string) => {
    if (!tripId) return;
    setReviews(await deletePlaceReview(tripId, key));
  }, [tripId]);
  // Finish the current day: it's locked and the trip moves on to the next, or is completed after its last. When
  // someone else got there first (409), catch up with where the trip is, then say so.
  const finishTravelDayNow = useCallback(async (day: number) => {
    if (!tripId) return;
    try {
      const updated = await finishTravelDay(tripId, day);
      setWorkspace((w) => (w ? { ...w, trip: updated } : w));
      setTravel((t) => (t ? {
        ...t, status: updated.status ?? t.status, currentDay: updated.currentDay ?? t.currentDay,
        completedDays: updated.completedDays ?? t.completedDays, version: updated.version ?? t.version,
      } : t));
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        const [w, state] = await Promise.all([getTripWorkspace(tripId), getTravelState(tripId)]).catch(() => [null, null]);
        if (w) setWorkspace(w);
        if (state) setTravel(state);
        throw new Error(err.code === "DAY_NOT_CURRENT"
          ? "Someone on the trip already finished that day. Here's where the trip is now."
          : err.message);
      }
      throw err;
    }
  }, [tripId]);
  // Finishing the last day ends the trip: the member wraps it up first (rates it, and its places if they like), and
  // the wrap-up finishes the day. Other days finish at once.
  const lastDay = travel?.totalDays ?? days;
  const finishDay = useCallback(async (day: number) => {
    if (day >= lastDay) {
      setWrapUp("finish");
      return;
    }
    await finishTravelDayNow(day);
  }, [lastDay, finishTravelDayNow]);
  // Save the member's ratings from the wrap-up: the trip's, then the places they set (each keeps its written review).
  // The member's final journal entry about the trip, if they've written one (the wrap-up starts from it).
  const myFinalEntry = useMemo(() => journal.find((e) => e.isFinal && e.createdBy === uid) ?? null, [journal, uid]);
  const saveRatings = useCallback(async ({ trip: rating, places: rated, finalEntry }: WrapUpRatings) => {
    if (!tripId) return;
    setTripReviews(await saveTripReview(tripId, rating.stars, rating.text, rating.favoriteKey));
    // The final entry goes in the journal, after every day's: written, rewritten, or taken out when cleared.
    if (finalEntry.text) {
      const unchanged = myFinalEntry?.text === finalEntry.text && (myFinalEntry.isShared !== false) === finalEntry.isShared;
      if (!unchanged) {
        const saved = await saveFinalJournalEntry(tripId, finalEntry.text, finalEntry.isShared);
        setJournal((list) => [...list.filter((e) => e.id !== saved.id), saved]);
      }
    } else if (myFinalEntry) {
      await deleteJournalEntry(tripId, myFinalEntry.id);
      setJournal((list) => list.filter((e) => e.id !== myFinalEntry.id));
    }
    if (rated.length > 0) {
      const textOf = (key: string) => reviews?.reviews.find((r) => r.activityKey === key && r.uid === uid)?.text ?? "";
      await Promise.all(rated.map((p) => savePlaceReview(tripId, p.key, p.stars, textOf(p.key))));
      setReviews(await getPlaceReviews(tripId));
    }
  }, [tripId, reviews, uid, myFinalEntry]);
  async function download(what: "album" | "journal" | "memories") {
    if (!tripId) return;
    setDownloading(what);
    setError(null);
    setMemoriesError(null);
    try {
      await downloadTripMemories(tripId, what);
    } catch {
      if (what === "memories") setMemoriesError("We couldn't download the trip's photos and journal. Try again.");
      else setError(what === "album" ? "We couldn't download the photos. Try again." : "We couldn't download the journal. Try again.");
    } finally {
      setDownloading(null);
    }
  }
  const handleShare = async () => {
    const url = typeof window !== "undefined" ? window.location.href : "";
    if (navigator.share) {
      try {
        await navigator.share({
          title: `${trip?.name ?? "Trip"} • Waypoint Album`,
          text: `Check out our trip photos and memories for ${trip?.name ?? "our trip"} on Waypoint!`,
          url,
        });
        return;
      } catch {
        // Fall back to copy
      }
    }
    if (url) {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 3000);
    }
  };

  // A member ends the trip for good, once they've rated it: locked for everyone on it, then on to its review.
  async function finishForGood() {
    if (!tripId) return;
    try {
      const updated = await endTrip(tripId);
      setWorkspace((w) => (w ? { ...w, trip: updated } : w));
      setMenuOpen(false);
      router.push(`/trip-review?id=${encodeURIComponent(tripId)}`);
    } catch (err) {
      throw new Error(err instanceof ApiError ? err.message : "We couldn't end the trip. Try again.");
    }
  }
  // The owner takes the trip back to planning: everyone on it gets the planner again.
  async function backToPlanning() {
    if (!tripId) return;
    setReopening(true);
    try {
      await setTripFinished(tripId, false);
      router.push(`/trip-planning?id=${encodeURIComponent(tripId)}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We couldn't take the trip back to planning. Try again.");
      setReopening(false);
    }
  }

  // Free the previews' memory when they're no longer shown.
  const previews = useRef(new Set<string>());
  useEffect(() => () => previews.current.forEach((url) => URL.revokeObjectURL(url)), []);

  const update = (key: string, change: Partial<Staged>) =>
    setStaged((list) => list.map((s) => (s.key === key ? { ...s, ...change } : s)));

  async function addFiles(files: FileList | File[]) {
    if (!trip) return;
    const fresh: Staged[] = Array.from(files).map((file) => ({
      key: `p${++counter.current}`, fileName: file.name, status: "preparing", day: null, place: "", customName: "",
      caption: "", filled: { day: false, place: false },
    }));
    setStaged((list) => [...list, ...fresh]);
    // One at a time: decoding several large photos at once can run a phone out of memory.
    for (const [i, file] of Array.from(files).entries()) {
      const key = fresh[i].key;
      try {
        const photo = await prepareAlbumPhoto(file);
        previews.current.add(photo.previewUrl);
        // Find nearest place from photo GPS metadata across all trip places.
        const near = nearestPlace(places, photo.gps);
        // The photo's own date from EXIF, matched against the trip's date range.
        const fromPhoto = dayOfTrip(trip, photo.takenAt);

        // When a location is found in photo metadata, set the date to match the day the user
        // has that found location in the plan, even if the photo's date is unmatched or not available.
        let day: number | null = null;
        let dayFilled = false;
        if (near && near.day != null) {
          if (fromPhoto != null && near.days?.includes(fromPhoto)) {
            day = fromPhoto;
          } else {
            day = near.day;
          }
          dayFilled = true;
        } else if (fromPhoto != null) {
          day = fromPhoto;
          dayFilled = true;
        } else if (view === "plan" && planDay != null) {
          day = planDay;
        }

        update(key, {
          status: "ready", photo, day, place: near?.key ?? "", filled: { day: dayFilled, place: near != null },
        });
      } catch (err) {
        update(key, {
          status: "failed",
          error: err instanceof TripPhotoError ? err.message : "We couldn't read that photo. Try another one.",
        });
      }
    }
  }

  function discard(key: string) {
    setStaged((list) => {
      const gone = list.find((s) => s.key === key);
      if (gone?.photo) {
        URL.revokeObjectURL(gone.photo.previewUrl);
        previews.current.delete(gone.photo.previewUrl);
      }
      return list.filter((s) => s.key !== key);
    });
  }

  function locationOf(s: Staged): AlbumLocation | null {
    if (s.place === CUSTOM) {
      const name = s.customName.trim();
      return name ? { name, lat: s.photo?.gps?.lat ?? null, lng: s.photo?.gps?.lng ?? null } : null;
    }
    const place = places.find((p) => p.key === s.place);
    return place ? { name: place.name, placeId: place.placeId ?? null, lat: place.lat ?? null, lng: place.lng ?? null } : null;
  }

  async function uploadAll() {
    if (!tripId) return;
    setUploading(true);
    for (const s of staged.filter((x) => x.status === "ready" && x.photo)) {
      update(s.key, { status: "uploading", error: undefined });
      try {
        const added = await addAlbumPhoto(tripId, (s.photo as PreparedAlbumPhoto).blob, {
          day: s.day, takenAt: s.photo?.takenAt ?? null, location: locationOf(s), caption: s.caption,
        });
        setPhotos((list) => [...(list ?? []), added]);
        setRemaining((n) => Math.max(0, n - 1));
        discard(s.key);
      } catch (err) {
        update(s.key, { status: "ready", error: err instanceof ApiError ? err.message : "Upload failed. Try again." });
      }
    }
    setUploading(false);
    // Everything uploaded: the pop-up closes (anything that failed stays, with why).
    setStaged((list) => {
      if (list.length === 0) setAddingPhotos(false);
      return list;
    });
  }

  async function saveEntry() {
    if (!tripId) return;
    const where = draft.place === CUSTOM
      ? (draft.customName.trim() ? { name: draft.customName.trim() } : null)
      : (() => {
          const place = places.find((p) => p.key === draft.place);
          return place ? { name: place.name, placeId: place.placeId ?? null, lat: place.lat ?? null, lng: place.lng ?? null } : null;
        })();
    setSaving(true);
    setDraftError(null);
    try {
      const entry = await addJournalEntry(tripId, { text: draft.text.trim(), day: draft.day, location: where, isShared: draft.isShared });
      setJournal((list) => [...list, entry]);
      setWriting(false);
      setDraft({ text: "", day: null, place: "", customName: "", isShared: true });
    } catch (err) {
      setDraftError(err instanceof ApiError ? err.message : "That entry couldn't be saved. Try again.");
    } finally {
      setSaving(false);
    }
  }

  async function removeEntry(entry: JournalEntry) {
    if (!tripId) return;
    try {
      await deleteJournalEntry(tripId, entry.id);
      setJournal((list) => list.filter((e) => e.id !== entry.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We couldn't remove that entry. Try again.");
    }
  }

  async function remove(photo: AlbumPhoto) {
    if (!tripId) return;
    setRemoving(true);
    try {
      await deleteAlbumPhoto(tripId, photo.id);
      setPhotos((list) => (list ?? []).filter((p) => p.id !== photo.id));
      setRemaining((n) => n + 1);
      setOpened(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We couldn't remove that photo. Try again.");
    } finally {
      setRemoving(false);
    }
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files.length) void addFiles(e.dataTransfer.files);
  };

  if (!tripId) return <main className="wp-container wp-section"><p className="wp-body">No trip to show.</p></main>;
  if (error && !trip) {
    return (
      <main className="wp-container wp-section">
        <div className="wp-state" role="alert">
          <p className="wp-body">{error}</p>
          <div className="mt-6"><Button variant="secondary" href="/trips">Back to My Trips</Button></div>
        </div>
      </main>
    );
  }
  if (!trip || photos === null) {
    return (
      <main className="wp-container wp-section" aria-busy="true" aria-label="Loading the album">
        <div className="wp-skeleton h-10 w-1/2" />
        <div className="wp-skeleton mt-6 h-40 w-full" />
      </main>
    );
  }

  const ready = staged.filter((s) => s.status === "ready").length;
  // The filters first (a day, a place, or both), then the groups.
  const keep = (l: { day: number | null; location: AlbumLocation | null; isShared?: boolean }) =>
    (dayFilter == null || (dayFilter === "none" ? l.day == null : l.day === dayFilter))
    && (placeFilter == null || (placeFilter === "" ? !placeName(l) : placeName(l) === placeFilter))
    && (visibilityFilter === "all" || (visibilityFilter === "shared" ? l.isShared !== false : l.isShared === false));
  const shownPhotos = photos.filter(keep);
  const shownEntries = journal.filter(keep);
  const filtering = dayFilter != null || placeFilter != null || (view === "journal" && visibilityFilter !== "all");
  const placeOptions = [...new Set([...photos, ...journal].map(placeName).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const groups = view === "journal" ? byDay([], shownEntries, days, trip.startDate) : byDay(shownPhotos, [], days, trip.startDate);
  const photoTile = (p: AlbumPhoto) => (
    <li key={p.id}>
      <button type="button" className="wp-album-tile" onClick={() => setOpened(p)}
        aria-label={`Open photo${p.location ? ` at ${p.location.name}` : ""}${p.caption ? `: ${p.caption}` : ""}`}>
        <AlbumImage tripId={tripId} photo={p} size="thumb" className="wp-album-thumb" alt="" />
        <AddedBy photo={p} member={trip.tripMembers?.[p.uploadedBy]} />
        {p.location?.name && <span className="wp-album-tile-place">{p.location.name}</span>}
      </button>
    </li>
  );

  // Adding photos or a journal entry: from the buttons beside the tabs, or the + menu. While the trip is on.
  const canAdd = Boolean(trip.finishedAt) && !ended;
  const openPhotos = () => {
    setMenuOpen(false);
    setAddingPhotos(true);
  };
  const openJournal = () => {
    setMenuOpen(false);
    // About the day being looked at on the Plan tab; on the other tabs, today's while the trip is on.
    setDraft((d) => ({ ...d, day: d.day ?? (view === "plan" ? planDay : null) ?? (ended ? null : trip.currentDay) ?? todayOfTrip(trip.startDate, days) }));
    setWriting(true);
  };

  return (
    <main className="wp-container wp-section">
      {/* The trip itself, its planning done: what it is, its days at a glance, then everyone's photos. Opens as the
          trip's other pages do (TripPageHero). */}
      <div className="mb-8 flex flex-col gap-6">
        <Link href="/trips" className="wp-trip-back">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
            <path d="M11 3L5 8l6 5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          My Trips
        </Link>
        <TripPageHero
          imageUrl={trip.imageUrl}
          eyebrow={ended ? "Trip album" : trip.finishedAt ? "On the trip" : "Trip album"}
          title={trip.name}
          meta={<span>{dateRange(trip.startDate, trip.endDate)} · {shortPlaces(trip.destinationSummary)}</span>}
          actions={isMember && trip.finishedAt && !ended ? (
            <>
              {isOwner && (
                <button type="button" className="wp-trip-hero-ghost" onClick={() => void backToPlanning()}
                  disabled={reopening} aria-busy={reopening || undefined}>
                  Back to planning
                </button>
              )}
              <button type="button" className="wp-trip-hero-ghost" onClick={() => setMembersOpen(true)}>
                Members
              </button>
              <button type="button" className="wp-trip-hero-ghost" onClick={() => setWrapUp("end")}>
                End trip early
              </button>
            </>
          ) : null}
        />
      </div>
      {trip.finishedAt && (
        <TripProgress days={travel?.totalDays ?? days} completed={ended}
          currentDay={travel?.currentDay ?? trip.currentDay ?? 1}
          finished={Object.keys(travel?.completedDays ?? trip.completedDays ?? {}).length} />
      )}
      {ended && (
        <div className="my-6 space-y-4">
          <div className="wp-trip-ended" role="status">
            {/* Full width, so the buttons sit at the box's right edge rather than beside the heading. */}
            <div className="flex w-full flex-wrap items-center justify-between gap-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="wp-trip-card-title">Trip Concluded</span>
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-end gap-2 ml-auto">
                <Button size="sm" href={`/trip-wrapped?id=${encodeURIComponent(tripId)}`}>
                  Open Trip Wrapped
                </Button>
                <Button size="sm" variant="secondary" href={`/trip-slideshow?id=${encodeURIComponent(tripId)}`}>
                  Photo slideshow
                </Button>
                <Button size="sm" variant="secondary" onClick={handleShare}>
                  {copied ? "Link copied" : "Share trip"}
                </Button>
                <Button size="sm" variant="secondary" loading={downloading === "memories"} disabled={downloading != null}
                  onClick={() => void download("memories")}
                  title="Every photo, and the journal entries you can see, in a folder named after the trip (.zip)">
                  Download photos &amp; journal
                </Button>
              </div>
              {memoriesError && (
                <p className="wp-caption w-full text-right" role="alert" style={{ color: "var(--color-error)" }}>{memoriesError}</p>
              )}
            </div>
          </div>

          {/* The trip in numbers, as the Budget page's tiles */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div className="wp-stat">
              <span className="wp-stat-label">Duration</span>
              <span className="wp-stat-value">{days}<span className="text-sm font-normal text-muted"> {days === 1 ? "day" : "days"}</span></span>
            </div>
            <div className="wp-stat">
              <span className="wp-stat-label">Stops visited</span>
              <span className="wp-stat-value">{travel?.checkoffs?.length ?? 0}<span className="text-sm font-normal text-muted"> checked off</span></span>
            </div>
            <div className="wp-stat">
              <span className="wp-stat-label">Album</span>
              <span className="wp-stat-value">{photos.length}<span className="text-sm font-normal text-muted"> {photos.length === 1 ? "photo" : "photos"}</span></span>
            </div>
            <div className="wp-stat">
              <span className="wp-stat-label">Place reviews</span>
              <span className="wp-stat-value">{(reviews?.reviews?.length ?? 0) > 0
                  ? <>{(reviews!.reviews.reduce((sum, r) => sum + r.stars, 0) / reviews!.reviews.length).toFixed(1)}<span className="text-sm font-normal text-muted"> ★ from {reviews!.reviews.length}</span></>
                  : <span className="text-muted">—</span>}</span>
            </div>
          </div>
        </div>
      )}

      {!trip.finishedAt ? (
        // Opened directly while the trip is still being planned: the trip and its album open once it's started.
        <div className="wp-state">
          <p className="wp-body">The trip and its photo album open once the trip is started.</p>
          <div className="mt-6">
            <Button href={`/trip-planning?id=${encodeURIComponent(tripId)}`}>Go to the planner</Button>
          </div>
        </div>
      ) : (
      <>
      {/* While on the trip: the day's checklist, schedule and map (Today); and everyone's photos and journal */}
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
      <div id="trip-album-tabs" className="wp-segmented" role="tablist" aria-label="Trip">
        <button type="button" role="tab" className="wp-segment" aria-selected={view === "plan"} onClick={() => setView("plan")}>
          {ended ? "Days & Map" : "Today"}
        </button>
        <button type="button" role="tab" className="wp-segment" aria-selected={view === "photos"} onClick={() => setView("photos")}>
          Photos{photos.length > 0 ? ` (${photos.length})` : ""}
        </button>
        <button type="button" role="tab" className="wp-segment" aria-selected={view === "journal"} onClick={() => setView("journal")}>
          Journal{journal.length > 0 ? ` (${journal.length})` : ""}
        </button>
        <button type="button" role="tab" className="wp-segment" aria-selected={view === "reviews"} onClick={() => setView("reviews")}>
          Reviews{(reviews?.reviews?.length ?? 0) > 0 ? ` (${reviews!.reviews.length})` : ""}
        </button>
      </div>
      {/* Adding to the album, on every tab: on the tabs' line, to the right */}
      {canAdd && (
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" onClick={openPhotos} disabled={remaining === 0}
            title={remaining === 0 ? "The album is full" : undefined}>
            Add photos
          </Button>
          <Button size="sm" variant="secondary" onClick={openJournal}>Add journal entry</Button>
        </div>
      )}
      </div>

      {view === "plan" ? (
        workspace && (
          <TripCompanion trip={trip} plan={workspace.plan} route={workspace.route} onDayChange={setPlanDay}
            photos={photos ?? []}
            journal={journal}
            onOpenPhoto={(p) => setOpened(p)}
            onOpenJournal={(e) => setOpenedEntry(e)}
            readOnly={ended}
            travel={travel} onSetDone={setDone} onFinishDay={finishDay} myPlans={myPlans}
            reviews={reviews} myUid={uid} myUsername={profile?.username ?? null}
            onSaveReview={ended ? undefined : saveReview} onDeleteReview={ended ? undefined : deleteReview}
            onWriteAbout={writeAbout}
            expenses={groupBudget.budget?.expenses}
            onLogExpense={isMember && groupBudget.budget
              ? (place) => setExpenseEditor({ key: Date.now(), expense: null, preset: presetFromPlace(place) })
              : undefined}
            onOpenExpense={(expense) => setExpenseEditor({ key: Date.now(), expense, preset: null })}
            onPhotoAdded={(added) => {
              setPhotos((list) => [...(list ?? []), added]);
              setRemaining((n) => Math.max(0, n - 1));
            }} />
        )
      ) : view === "reviews" ? (
        <TripReviewsPanel reviews={reviews} tripReviews={tripReviews} myUid={uid}
          onRate={isMember && !ended ? () => setWrapUp("rate") : undefined} />
      ) : (
      <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="wp-body-sm" style={{ color: "var(--color-text-secondary)" }}>
          {view === "photos"
            ? `${photos.length} ${photos.length === 1 ? "photo" : "photos"} from everyone on the trip`
            : `${journal.length} journal ${journal.length === 1 ? "entry" : "entries"} from everyone on the trip`}
        </p>
        {(view === "photos" ? photos.length : journal.length) > 0 && (
          <Button size="sm" variant="secondary" loading={downloading === (view === "photos" ? "album" : "journal")}
            disabled={downloading != null} onClick={() => void download(view === "photos" ? "album" : "journal")}
            title={view === "photos" ? "Every photo at full size, in a .zip" : "Each entry you can see as a Word document (.docx), in a .zip"}>
            {view === "photos" ? "Download all photos" : "Download journal (.docx)"}
          </Button>
        )}
      </div>

      {error && <p className="wp-caption mb-6" role="alert" style={{ color: "var(--color-error)" }}>{error}</p>}

      {(view === "photos" ? photos.length : journal.length) > 0 && (
        <div className="wp-album-filters mb-6" role="group" aria-label="Filter the album">
          <label className="grid gap-1">
            <span className="wp-label">Day</span>
            <select className="wp-control" value={dayFilter ?? ""}
              onChange={(e) => setDayFilter(e.target.value === "" ? null : e.target.value === "none" ? "none" : Number(e.target.value))}>
              <option value="">All days</option>
              {Array.from({ length: days }, (_, i) => (
                <option key={i} value={i + 1}>{dayLabel(trip.startDate, i + 1)}</option>
              ))}
              <option value="none">No day given</option>
            </select>
          </label>
          <label className="grid gap-1">
            <span className="wp-label">Place</span>
            <select className="wp-control" value={placeFilter ?? "__all"}
              onChange={(e) => setPlaceFilter(e.target.value === "__all" ? null : e.target.value)}>
              <option value="__all">All places</option>
              {placeOptions.map((name) => <option key={name} value={name}>{name}</option>)}
              <option value="">No place given</option>
            </select>
          </label>
          {view === "journal" && (
            <label className="grid gap-1">
              <span className="wp-label">Visibility</span>
              <select className="wp-control" value={visibilityFilter}
                onChange={(e) => setVisibilityFilter(e.target.value as "all" | "shared" | "personal")}>
                <option value="all">All entries</option>
                <option value="shared">Shared with group</option>
                <option value="personal">Personal only</option>
              </select>
            </label>
          )}
          {filtering && (
            <Button variant="secondary" size="sm" onClick={() => {
              setDayFilter(null);
              setPlaceFilter(null);
              setVisibilityFilter("all");
            }}>
              Clear filters
            </Button>
          )}
        </div>
      )}

      {groups.length === 0 ? (
        <div className="wp-state">
          <p className="wp-body">
            {filtering ? "Nothing from that day or place yet."
              : view === "photos" ? "No photos yet. Add the first with the + button."
              : "No journal entries yet. Write the first with the + button."}
          </p>
        </div>
      ) : (
        <div className="space-y-10">
          {groups.map((g) => (
            <section key={g.key} aria-labelledby={`album-${g.key}`}>
              <h2 id={`album-${g.key}`} className="wp-album-title mb-4">{g.label}</h2>
              {view === "photos" ? (
                <ul className="wp-album-grid">{g.photos.map(photoTile)}</ul>
              ) : (
                // Each entry: a page from the journal; opened, it shows the photos of its day (and place) too.
                <ul className="wp-journal-list">
                  {[...g.entries].sort((a, b) => entryOrder(a) - entryOrder(b) || a.createdAt.localeCompare(b.createdAt)).map((e) => {
                    const matched = photosFor(e, photos).length;
                    return (
                      <li key={e.id}>
                        <button type="button" className="wp-journal-card" onClick={() => setOpenedEntry(e)}
                          aria-label={`Open journal entry${e.location ? ` at ${e.location.name}` : ""}`}>
                          <span className="wp-journal-card-text">{e.text}</span>
                          <span className="wp-journal-meta flex items-center justify-between gap-2 flex-wrap">
                            <span>
                              {[e.createdByUsername ? `@${e.createdByUsername}` : null, e.location?.name,
                                matched > 0 ? `${matched} ${matched === 1 ? "photo" : "photos"}` : null]
                                .filter(Boolean).join(" · ")}
                            </span>
                            {e.isShared === false ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 text-amber-800 dark:text-amber-200 px-2 py-0.5 text-[10px] font-bold tracking-wide uppercase">
                                <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                  <rect width="18" height="11" x="3" y="11" rx="2" ry="2" />
                                  <path d="M7 11V7a5 5 0 0 1 10 0v4" />
                                </svg>
                                Personal
                              </span>
                            ) : (
                              <span className="text-[10px] text-muted">Shared</span>
                            )}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          ))}
        </div>
      )}
      </>
      )}
      </>
      )}

      {/* Adding to the album: a round + button, bottom left, that opens to photos or a journal entry */}
      {canAdd && (
        <AddMenu open={menuOpen} onToggle={setMenuOpen} disabled={remaining === 0}
          onPhotos={openPhotos} onJournal={openJournal} />
      )}

      {addingPhotos && (
        <Modal open size="wide" title="Add photos" busy={uploading}
          onClose={() => setAddingPhotos(false)}>
        <div className="wp-album-add">
        <label
          className="wp-album-drop"
          data-dragging={dragging || undefined}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPT_ATTRIBUTE}
            multiple
            className="sr-only"
            aria-label="Choose photos to add"
            disabled={remaining === 0}
            onChange={(e) => {
              if (e.target.files?.length) void addFiles(e.target.files);
              e.target.value = "";
            }}
          />
          <span className="wp-body font-semibold">Drop photos here, or choose them</span>
          <span className="wp-caption" style={{ color: "var(--color-text-secondary)" }}>
            JPEG, PNG, WebP or HEIC, up to 20 MB each. They&apos;re made smaller before uploading.
          </span>
        </label>

        {staged.length > 0 && (
          <ul className="wp-album-staged">
            {staged.map((s) => (
              <li key={s.key} className="wp-album-staged-item" aria-busy={s.status === "preparing" || s.status === "uploading"}>
                {s.photo ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={s.photo.previewUrl} alt={`Preview of ${s.fileName}`} className="wp-album-staged-photo" />
                ) : (
                  <div className={`wp-album-staged-photo ${s.status === "preparing" ? "wp-skeleton" : "wp-album-missing"}`} />
                )}
                <div className="grid min-w-0 flex-1 gap-2">
                  <div className="flex items-start justify-between gap-3">
                    <p className="wp-body-sm truncate font-semibold" title={s.fileName}>{s.fileName}</p>
                    <button type="button" className="wp-album-x" onClick={() => discard(s.key)}
                      aria-label={`Don't add ${s.fileName}`} disabled={s.status === "uploading"}>✕</button>
                  </div>
                  {s.status === "preparing" && <p className="wp-caption">Checking and compressing…</p>}
                  {s.status === "failed" && <p className="wp-caption" role="alert" style={{ color: "var(--color-error)" }}>{s.error}</p>}
                  {(s.status === "ready" || s.status === "uploading") && (
                    <>
                      <div className="grid gap-2 sm:grid-cols-2">
                        <label className="grid gap-1">
                          <span className="wp-label">Day{s.filled.day && <span className="wp-album-hint"> · from the photo</span>}</span>
                          <select className="wp-control" value={s.day ?? ""}
                            onChange={(e) => {
                              const day = e.target.value ? Number(e.target.value) : null;
                              // A place not planned on the new day can't stay picked.
                              const place = places.find((p) => p.key === s.place);
                              update(s.key, { day, ...(place && !onDay(place, day) ? { place: "" } : {}) });
                            }}>
                            <option value="">No day</option>
                            {Array.from({ length: days }, (_, i) => (
                              <option key={i} value={i + 1}>{dayLabel(trip.startDate, i + 1)}</option>
                            ))}
                          </select>
                        </label>
                        <label className="grid gap-1">
                          <span className="wp-label">Place{s.filled.place && <span className="wp-album-hint"> · from the photo</span>}</span>
                          <PlaceSelect id={`place-${s.key}`} places={places} value={s.place} day={s.day}
                            onChange={(place) => {
                              const picked = places.find((p) => p.key === place);
                              const newDay = s.day ?? picked?.day ?? null;
                              update(s.key, { place, ...(newDay != null ? { day: newDay } : {}) });
                            }} />
                        </label>
                      </div>
                      {s.place === CUSTOM && (
                        <input className="wp-control" placeholder="Where was it taken?" maxLength={120}
                          aria-label="Where it was taken" value={s.customName}
                          onChange={(e) => update(s.key, { customName: e.target.value })} />
                      )}
                      <input className="wp-control" placeholder="Add a caption (optional)" maxLength={300}
                        aria-label="Caption" value={s.caption} onChange={(e) => update(s.key, { caption: e.target.value })} />
                      {s.error && <p className="wp-caption" role="alert" style={{ color: "var(--color-error)" }}>{s.error}</p>}
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}

        {staged.length > 0 && (
          <div className="flex flex-wrap items-center justify-end gap-3">
            <span className="wp-caption" style={{ color: "var(--color-text-secondary)" }}>
              {remaining} more {remaining === 1 ? "photo fits" : "photos fit"} in the album
            </span>
            <Button onClick={uploadAll} loading={uploading} disabled={uploading || ready === 0 || ready > remaining}>
              Upload {ready} {ready === 1 ? "photo" : "photos"}
            </Button>
          </div>
        )}
      </div>
        </Modal>
      )}

      {writing && (
        <Modal open size="wide" title="Write a journal entry" busy={saving} onClose={() => setWriting(false)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setWriting(false)} disabled={saving}>Cancel</Button>
              <Button onClick={() => void saveEntry()} loading={saving} disabled={!draft.text.trim()}>Save entry</Button>
            </>
          }>
          <div className="grid gap-3">
            {/* Written on the same ruled page an entry is read on */}
            <div className="wp-paper wp-paper--writing">
              {draft.day && <p className="wp-paper-date">{dayLabel(trip.startDate, draft.day)}</p>}
              <textarea className="wp-paper-input wp-journal-input" rows={12} maxLength={2000} autoFocus
                placeholder="What happened today? What do you want to remember?" aria-label="Journal entry"
                value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="grid gap-1">
                <span className="wp-label">Day</span>
                <select className="wp-control" value={draft.day ?? ""}
                  onChange={(e) => {
                    const day = e.target.value ? Number(e.target.value) : null;
                    // A place not planned on the new day can't stay picked.
                    const place = places.find((p) => p.key === draft.place);
                    setDraft({ ...draft, day, ...(place && !onDay(place, day) ? { place: "" } : {}) });
                  }}>
                  <option value="">No day</option>
                  {Array.from({ length: days }, (_, i) => (
                    <option key={i} value={i + 1}>{dayLabel(trip.startDate, i + 1)}</option>
                  ))}
                </select>
              </label>
              <label className="grid gap-1">
                <span className="wp-label">Place</span>
                <PlaceSelect id="journal-place" places={places} value={draft.place} day={draft.day}
                  onChange={(place) => setDraft({ ...draft, place })} />
              </label>
            </div>
            {draft.place === CUSTOM && (
              <input className="wp-control" placeholder="Where?" maxLength={120} aria-label="Where it was"
                value={draft.customName} onChange={(e) => setDraft({ ...draft, customName: e.target.value })} />
            )}
            <fieldset className="grid gap-1.5 border-0 p-0 m-0">
              <legend className="wp-label mb-1">Visibility</legend>
              <div className="flex flex-wrap items-center gap-4">
                <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: "var(--color-text)" }}>
                  <input
                    type="radio"
                    name="journal-visibility"
                    value="shared"
                    checked={draft.isShared}
                    onChange={() => setDraft({ ...draft, isShared: true })}
                  />
                  <span>Shared with group</span>
                </label>
                <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: "var(--color-text)" }}>
                  <input
                    type="radio"
                    name="journal-visibility"
                    value="personal"
                    checked={!draft.isShared}
                    onChange={() => setDraft({ ...draft, isShared: false })}
                  />
                  <span>Personal only (only you)</span>
                </label>
              </div>
            </fieldset>
            {draftError && <p className="wp-helper wp-helper--error" role="alert">{draftError}</p>}
          </div>
        </Modal>
      )}

      {openedEntry && (() => {
        const e = openedEntry;
        const with_ = photosFor(e, photos);
        return (
          <Modal open size="wide" onClose={() => setOpenedEntry(null)}
            title={e.location?.name ?? (e.day ? `Day ${e.day}` : "Journal entry")}
            description={[
              e.day ? dayLabel(trip.startDate, e.day) : null,
              e.createdByUsername ? `Written by @${e.createdByUsername}` : null,
              e.isShared === false ? "🔒 Personal (only you)" : "👥 Shared with group",
            ].filter(Boolean).join(" · ")}
            footer={!ended && (e.createdBy === uid || isOwner) ? (
              <Button variant="danger" onClick={() => {
                setOpenedEntry(null);
                void removeEntry(e);
              }}>Remove entry</Button>
            ) : undefined}>
            <div className="wp-journal-spread" data-with-photos={with_.length > 0 || undefined}>
              {/* The entry on a sheet of paper */}
              <article className="wp-paper" aria-label="Journal entry">
                {e.day && <p className="wp-paper-date">{dayLabel(trip.startDate, e.day)}</p>}
                <p className="wp-paper-text">{e.text}</p>
                {e.createdByUsername && <p className="wp-paper-sign">— @{e.createdByUsername}</p>}
              </article>
              {with_.length > 0 && (
                <ul className="wp-journal-photos" aria-label={e.location ? `Photos at ${e.location.name}` : "Photos from that day"}>
                  {with_.map((p) => (
                    <li key={p.id}>
                      <button type="button" className="wp-album-tile" onClick={() => {
                        setOpenedEntry(null);
                        setOpened(p);
                      }} aria-label={`Open photo${p.location ? ` at ${p.location.name}` : ""}`}>
                        <AlbumImage tripId={tripId} photo={p} size="thumb" className="wp-album-thumb" alt="" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </Modal>
        );
      })()}

      {opened && (
        <Modal
          open
          size="wide"
          onClose={() => setOpened(null)}
          busy={removing}
          title={opened.location?.name ?? (opened.day ? `Day ${opened.day}` : "Photo")}
          description={[
            opened.day ? dayLabel(trip.startDate, opened.day) : null,
            opened.uploadedByUsername ? `Added by @${opened.uploadedByUsername}` : null,
          ].filter(Boolean).join(" · ")}
          footer={
            !ended && (opened.uploadedBy === uid || isOwner) ? (
              <Button variant="danger" onClick={() => void remove(opened)} loading={removing}>Remove photo</Button>
            ) : undefined
          }
        >
          <AlbumImage tripId={tripId} photo={opened} size="full" className="wp-album-full"
            alt={opened.caption ?? opened.location?.name ?? "A photo from the trip"} />
          {opened.caption && <p className="wp-body mt-3">{opened.caption}</p>}
        </Modal>
      )}

      {/* While the trip is on: invite people, remove them (the owner), or leave. Not once it has ended. */}
      {membersOpen && !ended && tripId && (
        <Modal open onClose={() => setMembersOpen(false)} title="Members" size="wide">
          <TripMembersPanel tripId={tripId} currentUserId={uid ?? undefined}
            onChanged={() => {
              void getTripWorkspace(tripId).then((w) => setWorkspace(w)).catch(() => {});
            }}
            onLeft={() => {
              setMembersOpen(false);
              router.push("/trips");
            }} />
        </Modal>
      )}

      {wrapUp && (
        <Modal open size="wide" onClose={() => setWrapUp(null)}
          title={wrapUp === "end" ? "Wrap up and end the trip early?" : wrapUp === "finish" ? "Wrap up the trip" : "Rate the trip"}
          description={wrapUp === "rate"
            ? "Your ratings of the trip and its places. The group's scores pick its favorite."
            : wrapUp === "finish"
              ? "Rate the trip before it ends, and its places if you like: the group's scores pick its favorite in Trip Wrapped."
              : undefined}>
          <TripWrapUp places={toRate} placeReviews={reviews} tripReviews={tripReviews} myUid={uid} finalEntry={myFinalEntry}
            onCancel={() => setWrapUp(null)}
            submitLabel={wrapUp === "end" ? "Rate and end trip" : wrapUp === "finish" ? "Rate and finish the trip" : "Save ratings"}
            intro={wrapUp === "end" ? (
              <p className="wp-body">This cannot be undone.</p>
            ) : wrapUp === "finish" ? (
              <p className="wp-body">This is the trip&apos;s last day: finishing it completes the trip for everyone on it.</p>
            ) : undefined}
            onSave={async (ratings) => {
              await saveRatings(ratings);
              if (wrapUp === "end") await finishForGood();
              else if (wrapUp === "finish") await finishTravelDayNow(lastDay);
              setWrapUp(null);
            }} />
        </Modal>
      )}

      {expenseEditor && groupBudget.budget && uid && tripId && (
        <AddExpenseModal key={expenseEditor.key} open onClose={() => setExpenseEditor(null)} tripId={tripId}
          budget={groupBudget.budget} myUid={uid} places={placesToLog} tripDays={days}
          expense={expenseEditor.expense} preset={expenseEditor.preset}
          onSaved={(message) => { setExpenseNotice(message); groupBudget.reload(); }} />
      )}
      <Toast message={expenseNotice} onClose={() => setExpenseNotice(null)} />

      {copied && (
        <div
          role="status"
          className="wp-toast fixed bottom-6 right-6 z-50 px-4 py-3 text-sm font-semibold"
        >
          <span>Trip link copied. Share it with friends.</span>
        </div>
      )}
    </main>
  );
}

export default function TripAlbumPage() {
  return (
    <Suspense fallback={null}>
      <AlbumContent />
    </Suspense>
  );
}

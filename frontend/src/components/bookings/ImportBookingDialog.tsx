"use client";

import { useEffect, useId, useRef, useState, type DragEvent, type ReactNode } from "react";

import { Button, Input, Modal, Textarea } from "@/components/ui";
import {
  ApiError,
  isTripConflict,
  readBookingFile,
  readBookingText,
  searchMustVisitPlaces,
  type BookingCreate,
  type BookingsRead,
  type BookingType,
  type BookingVenue,
  type MustVisitOption,
  type MustVisitOutside,
  type MustVisitTripContext,
  type PinnedItemAdded,
} from "@/lib/api";
import {
  ACCEPTED_BOOKING_FILES,
  BOOKING_LABELS,
  BOOKING_TYPES,
  MAX_PASTED_CHARS,
  bookingFileProblem,
  isLocated,
  spansDays,
  toCreate,
  toDraft,
  validateDraft,
  type BookingDraft,
  type BookingErrors,
} from "@/lib/bookings";
import { summarizeAdded } from "@/lib/pinnedEvents";
import { formatPlanDate, formatTimeRange } from "@/lib/tripAdapter";

export interface ImportBookingDialogProps {
  open: boolean;
  onClose: () => void;
  tripId: string;
  /** The trip's first and last days, YYYY-MM-DD: a booking has to start on one of them. */
  tripStart: string;
  tripEnd: string;
  /** For finding a booking's place when the confirmation's name didn't match one (the must-visit search). Null while
   * the trip is loading. */
  searchContext: MustVisitTripContext | null;
  /** Save one checked booking (the page saves pending edits first). Throws an ApiError to keep it in the review. */
  onSave: (booking: BookingCreate) => Promise<PinnedItemAdded>;
  /** At least one booking was saved: the page shows the new plan. */
  onSaved: () => void;
}

export const NOTHING_FOUND_MESSAGE =
  "We couldn't find a flight, hotel, restaurant or tour booking in this confirmation. Nothing was added to your plan.";
export const READ_FAILED_MESSAGE = "We couldn't read this confirmation. Nothing was added to your plan.";
export const CONFLICT_MESSAGE = "This trip changed while you were importing. Showing the latest version: try saving again.";

type Source = "file" | "text";
type Saved = { title: string; when: string; changes: string[] };
type Step =
  | { name: "choose" }
  | { name: "reading" }
  | { name: "review"; note: string | null }
  | { name: "done"; saved: Saved[] };

function whenText(booking: BookingCreate): string {
  const day = formatPlanDate(booking.date) ?? booking.date;
  if (booking.endDate) {
    return `${day} ${booking.startTime} – ${formatPlanDate(booking.endDate) ?? booking.endDate} ${booking.endTime}`;
  }
  return `${day}, ${formatTimeRange(booking.startTime, booking.endTime)}`;
}

/** The choose step: upload a confirmation, or paste its email. */
function ChooseSource({
  reading,
  error,
  onRead,
}: {
  reading: boolean;
  error: string | null;
  onRead: (input: { file: File } | { text: string }) => void;
}) {
  const [source, setSource] = useState<Source>("file");
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const tabsId = useId();

  function pick(picked: File | undefined) {
    if (!picked) return;
    const why = bookingFileProblem(picked);
    setProblem(why);
    setFile(why ? null : picked);
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    pick(event.dataTransfer.files[0]);
  }

  const ready = source === "file" ? file !== null : text.trim().length > 0;
  const shown = problem ?? error;

  return (
    <div className="flex flex-col gap-4">
      <div className="wp-tabs" role="tablist" aria-label="How to import">
        {(["file", "text"] as const).map((s) => (
          <button
            key={s}
            type="button"
            role="tab"
            id={`${tabsId}-${s}`}
            aria-selected={source === s}
            aria-controls={`${tabsId}-${s}-panel`}
            className="wp-tab"
            onClick={() => {
              setSource(s);
              setProblem(null);
            }}
          >
            {s === "file" ? "Upload a file" : "Paste email text"}
          </button>
        ))}
      </div>

      {source === "file" ? (
        <div role="tabpanel" id={`${tabsId}-file-panel`} aria-labelledby={`${tabsId}-file`}>
          <div
            className={`flex flex-col items-center gap-2 rounded-(--radius-md) border-2 border-dashed p-6 text-center transition-colors ${
              dragging ? "border-(color:--color-accent) bg-(color:--color-surface)" : "border-(color:--color-border)"
            }`}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            data-testid="booking-drop"
          >
            {file ? (
              <>
                <p className="font-semibold text-(color:--color-text-primary)">{file.name}</p>
                <p className="wp-helper">{Math.max(1, Math.round(file.size / 1024))} KB</p>
                <Button size="sm" variant="ghost" onClick={() => setFile(null)} disabled={reading}>
                  Choose another file
                </Button>
              </>
            ) : (
              <>
                <p className="font-semibold text-(color:--color-text-primary)">Drop your confirmation here</p>
                <p className="wp-helper">A PDF or a screenshot (PNG, JPEG or WebP), up to 10 MB.</p>
                <Button size="sm" variant="secondary" onClick={() => inputRef.current?.click()}>
                  Choose a file
                </Button>
              </>
            )}
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPTED_BOOKING_FILES}
              className="sr-only"
              aria-label="Confirmation file"
              tabIndex={-1}
              onChange={(event) => {
                pick(event.target.files?.[0]);
                event.target.value = ""; // the same file can be picked again after a refusal
              }}
            />
          </div>
        </div>
      ) : (
        <div role="tabpanel" id={`${tabsId}-text-panel`} aria-labelledby={`${tabsId}-text`}>
          <Textarea
            label="Confirmation email"
            value={text}
            rows={9}
            maxLength={MAX_PASTED_CHARS}
            placeholder="Paste the whole email: the booking's date, time, place and confirmation number are usually all in it."
            onChange={(event) => setText(event.target.value)}
          />
        </div>
      )}

      <p className="wp-helper">
        We read the confirmation for its type, place, date, times and confirmation number. You can check and correct
        everything before it goes on the plan.
      </p>

      {shown && (
        <p role="alert" className="wp-alert">
          {shown}
        </p>
      )}

      <div className="flex justify-end">
        <Button
          disabled={!ready}
          loading={reading}
          onClick={() => onRead(source === "file" ? { file: file! } : { text: text.trim() })}
        >
          {reading ? "Reading…" : "Read confirmation"}
        </Button>
      </div>
    </div>
  );
}

/** A booking's place: the matched one, or a search for it (needed to put it on the map and plan around it). */
function PlaceField({
  label,
  venue,
  error,
  context,
  onChange,
}: {
  label: string;
  venue: BookingVenue | null;
  error?: string;
  context: MustVisitTripContext | null;
  onChange: (venue: BookingVenue) => void;
}) {
  const [searching, setSearching] = useState(!isLocated(venue));
  const [query, setQuery] = useState(venue ? [venue.name, venue.address].filter(Boolean).join(", ") : "");
  const [results, setResults] = useState<{ items: MustVisitOption[]; outside: MustVisitOutside[] } | null>(null);
  const [loading, setLoading] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const searchedOnce = useRef(false);

  async function search(q: string) {
    if (!context || !q.trim()) return;
    setLoading(true);
    setSearchError(null);
    try {
      setResults(await searchMustVisitPlaces(context, q));
    } catch (err) {
      setSearchError(err instanceof ApiError ? err.message : "The search didn't work. Try again.");
    } finally {
      setLoading(false);
    }
  }

  // A place the confirmation named but that wasn't matched: look it up at once, so the traveler only has to pick.
  useEffect(() => {
    if (searching && !searchedOnce.current && query.trim() && context) {
      searchedOnce.current = true;
      void search(query);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the field first needs a search
  }, [searching, context]);

  if (!searching && isLocated(venue)) {
    return (
      <div className="wp-field">
        <span className="wp-label">{label}</span>
        <div className="flex items-start justify-between gap-2 rounded-(--radius-sm) border border-(color:--color-border) px-3 py-2">
          <span className="min-w-0">
            <span className="block font-semibold text-(color:--color-text-primary)">{venue.name}</span>
            {venue.address && <span className="wp-helper block truncate">{venue.address}</span>}
          </span>
          <Button size="sm" variant="ghost" onClick={() => setSearching(true)}>
            Change
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <Input
        label={label}
        value={query}
        error={error ?? searchError}
        hint={context ? "Search by name or address, then pick the right place." : "Loading the trip…"}
        disabled={!context}
        onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            void search(query);
          }
        }}
        adornment={
          <button
            type="button"
            className="wp-input-action"
            onClick={() => void search(query)}
            disabled={!context || loading || !query.trim()}
          >
            {loading ? "Searching…" : "Search"}
          </button>
        }
      />
      {results && (
        <ul className="flex flex-col gap-1.5" aria-label={`Places matching ${query}`}>
          {results.items.map((option) => (
            <li key={option.placeId}>
              <button
                type="button"
                className="wp-option w-full text-left"
                onClick={() => {
                  onChange({
                    name: option.name, address: option.address ?? null, lat: option.location.lat,
                    lng: option.location.lng, placeId: option.placeId,
                  });
                  setSearching(false);
                }}
              >
                <span className="block font-semibold">{option.name}</span>
                <span className="wp-helper block truncate">{option.address || option.hint}</span>
              </button>
            </li>
          ))}
          {results.outside.map((option) => (
            <li key={option.placeId} className="wp-helper px-1">
              {option.name}: {option.reason}
            </li>
          ))}
          {results.items.length === 0 && results.outside.length === 0 && (
            <li className="wp-helper px-1">No places found. Try the name as it appears on a map, or its address.</li>
          )}
        </ul>
      )}
    </div>
  );
}

/** One booking in the review step, every field editable. */
function BookingCard({
  draft,
  errors,
  multiple,
  context,
  onChange,
}: {
  draft: BookingDraft;
  errors: BookingErrors;
  multiple: boolean;
  context: MustVisitTripContext | null;
  onChange: (patch: Partial<BookingDraft>) => void;
}) {
  const labels = BOOKING_LABELS[draft.type || "tour"];
  const span = spansDays(draft.type);
  const fields = (
    <div className="flex flex-col gap-3">
      <div className="wp-field">
        <span className="wp-label" id={`${draft.key}-type`}>
          Type
        </span>
        <div className="wp-segmented" role="group" aria-labelledby={`${draft.key}-type`}>
          {BOOKING_TYPES.map((type: BookingType) => (
            <button
              key={type}
              type="button"
              className="wp-segment"
              aria-pressed={draft.type === type}
              onClick={() => onChange({ type })}
            >
              {BOOKING_LABELS[type].type}
            </button>
          ))}
        </div>
        {errors.type && (
          <p className="wp-helper wp-helper--error" role="alert">
            {errors.type}
          </p>
        )}
      </div>

      <Input label="Name" value={draft.title} error={errors.title} onChange={(e) => onChange({ title: e.target.value })} />

      <PlaceField
        label={labels.place}
        venue={draft.venue}
        error={errors.venue}
        context={context}
        onChange={(venue) => onChange({ venue })}
      />

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Input
          type="date"
          label={labels.startDate}
          value={draft.date}
          error={errors.date}
          onChange={(e) => onChange({ date: e.target.value })}
        />
        <Input
          type="time"
          label={labels.start}
          value={draft.startTime}
          error={errors.startTime}
          onChange={(e) => onChange({ startTime: e.target.value })}
        />
        {span && (
          <Input
            type="date"
            label={labels.endDate}
            value={draft.endDate}
            error={errors.endDate}
            hint={draft.type === "flight" ? "Leave empty if it lands the same day." : undefined}
            onChange={(e) => onChange({ endDate: e.target.value })}
          />
        )}
        <Input
          type="time"
          label={labels.end}
          value={draft.endTime}
          error={errors.endTime}
          onChange={(e) => onChange({ endTime: e.target.value })}
        />
      </div>

      {draft.type === "flight" && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Input label="Airline" value={draft.airline} onChange={(e) => onChange({ airline: e.target.value })} />
          <Input
            label="Flight number"
            value={draft.flightNumber}
            autoComplete="off"
            onChange={(e) => onChange({ flightNumber: e.target.value })}
          />
          <Input
            label="From (airport code)"
            value={draft.fromAirport}
            error={errors.fromAirport}
            placeholder="JFK"
            maxLength={3}
            autoComplete="off"
            onChange={(e) => onChange({ fromAirport: e.target.value.toUpperCase() })}
          />
          <Input
            label="To (airport code)"
            value={draft.toAirport}
            error={errors.toAirport}
            placeholder="LGA"
            maxLength={3}
            autoComplete="off"
            hint="Landing on the trip's first day, it becomes the trip's flight."
            onChange={(e) => onChange({ toAirport: e.target.value.toUpperCase() })}
          />
        </div>
      )}

      <Input
        label="Confirmation number"
        value={draft.confirmationNumber}
        hint={draft.confirmationNumber ? undefined : "Not found in the confirmation. Add it if you have it."}
        autoComplete="off"
        onChange={(e) => onChange({ confirmationNumber: e.target.value })}
      />
      <Input label="Notes" value={draft.notes} placeholder="Party size, seat, terminal…" onChange={(e) => onChange({ notes: e.target.value })} />
    </div>
  );

  return (
    <li className="rounded-(--radius-md) border border-(color:--color-border) p-4" data-testid="booking-review">
      {multiple ? (
        <fieldset className="flex flex-col gap-3" disabled={!draft.include}>
          {/* A disabled fieldset leaves its legend's controls enabled: a left-out booking can be included again. */}
          <legend className="mb-3">
            <label className="flex items-center gap-2 font-semibold text-(color:--color-text-primary)">
              <input type="checkbox" checked={draft.include} onChange={(e) => onChange({ include: e.target.checked })} />
              Add {draft.title || "this booking"}
            </label>
          </legend>
          {draft.include ? fields : <p className="wp-helper">It won&apos;t be added.</p>}
        </fieldset>
      ) : (
        fields
      )}
    </li>
  );
}

/** The review step: every booking found, to check and correct, then save. Errors show once Save is tried, except a
 * date the trip doesn't have, which is said at once (it's the commonest reason a booking can't go on). */
function Review({
  drafts,
  note,
  trip,
  context,
  saving,
  error,
  attempted,
  onChange,
  onBack,
  onSave,
}: {
  drafts: BookingDraft[];
  note: string | null;
  trip: { startDate: string; endDate: string };
  context: MustVisitTripContext | null;
  saving: boolean;
  error: ReactNode;
  attempted: boolean;
  onChange: (key: string, patch: Partial<BookingDraft>) => void;
  onBack: () => void;
  onSave: () => void;
}) {
  const included = drafts.filter((d) => d.include);
  return (
    <div className="flex flex-col gap-4">
      <p className="wp-helper">
        {drafts.length === 1
          ? "Here's what we found. Check it and correct anything that's off before it goes on your plan."
          : `We found ${drafts.length} bookings. Check each one and untick any you don't want added.`}
      </p>
      {note && <p className="wp-alert wp-alert--info">{note}</p>}
      <ul className="flex flex-col gap-3">
        {drafts.map((draft) => {
          const all = validateDraft(draft, trip);
          const shown: BookingErrors = attempted ? all : draft.date && all.date ? { date: all.date } : {};
          return (
            <BookingCard
              key={draft.key}
              draft={draft}
              errors={draft.include ? shown : {}}
              multiple={drafts.length > 1}
              context={context}
              onChange={(patch) => onChange(draft.key, patch)}
            />
          );
        })}
      </ul>
      {error && (
        <div role="alert" className="wp-alert">
          {error}
        </div>
      )}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="secondary" onClick={onBack} disabled={saving}>
          Start over
        </Button>
        <Button onClick={onSave} loading={saving} disabled={included.length === 0}>
          {included.length > 1 ? `Add ${included.length} bookings to plan` : "Add to plan"}
        </Button>
      </div>
    </div>
  );
}

/** "Import booking": read a flight, hotel, restaurant or tour confirmation (a PDF, a screenshot or pasted email), let
 * the traveler check and correct what was found, then pin each booking at its time with the day planned around it. */
export default function ImportBookingDialog({
  open,
  onClose,
  tripId,
  tripStart,
  tripEnd,
  searchContext,
  onSave,
  onSaved,
}: ImportBookingDialogProps) {
  const [step, setStep] = useState<Step>({ name: "choose" });
  const [readError, setReadError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<BookingDraft[]>([]);
  const [attempted, setAttempted] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<ReactNode>(null);
  const [savedSoFar, setSavedSoFar] = useState<Saved[]>([]);
  const trip = { startDate: tripStart, endDate: tripEnd };

  async function read(input: { file: File } | { text: string }) {
    setStep({ name: "reading" });
    setReadError(null);
    let found: BookingsRead;
    try {
      found = "file" in input ? await readBookingFile(tripId, input.file) : await readBookingText(tripId, input.text);
    } catch (err) {
      setReadError(err instanceof ApiError && err.message ? err.message : READ_FAILED_MESSAGE);
      setStep({ name: "choose" });
      return;
    }
    if (found.bookings.length === 0) {
      setReadError(found.note ? `${NOTHING_FOUND_MESSAGE} ${found.note}` : NOTHING_FOUND_MESSAGE);
      setStep({ name: "choose" });
      return;
    }
    setDrafts(found.bookings.map(toDraft));
    setAttempted(false);
    setSaveError(null);
    setSavedSoFar([]);
    setStep({ name: "review", note: found.note ?? null });
  }

  /** Save each included booking in turn (each one moves the trip's version). Saved ones leave the review; any that
   * failed stay in it with why, so nothing is added twice when the traveler tries again. */
  async function save() {
    const included = drafts.filter((d) => d.include);
    if (included.some((d) => Object.keys(validateDraft(d, trip)).length > 0)) {
      setAttempted(true);
      setSaveError("Fix the highlighted details first.");
      return;
    }
    setSaving(true);
    setSaveError(null);
    const saved: Saved[] = [...savedSoFar];
    const failed: { title: string; message: string }[] = [];
    let conflict = false;
    for (const draft of included) {
      const booking = toCreate(draft);
      try {
        const added = await onSave(booking);
        const changes = summarizeAdded(added);
        if (added.replacedFlight) changes.unshift("It's now the trip's flight, in place of the suggested one.");
        saved.push({ title: booking.title, when: whenText(booking), changes });
        setDrafts((now) => now.filter((d) => d.key !== draft.key));
      } catch (err) {
        if (isTripConflict(err)) {
          conflict = true;
          break; // the rest would be refused the same way
        }
        failed.push({ title: booking.title, message: err instanceof ApiError ? err.message : "Couldn't add it. Try again." });
      }
    }
    setSaving(false);
    setSavedSoFar(saved);
    if (saved.length > savedSoFar.length) onSaved();
    if (!conflict && failed.length === 0) {
      setStep({ name: "done", saved });
      return;
    }
    setSaveError(
      <>
        {saved.length > 0 && <p>Added {saved.map((s) => s.title).join(", ")}.</p>}
        {conflict && <p>{CONFLICT_MESSAGE}</p>}
        {failed.map((f) => (
          <p key={f.title}>
            {f.title}: {f.message}
          </p>
        ))}
      </>,
    );
  }

  const busy = step.name === "reading" || saving;

  return (
    <Modal
      open={open}
      onClose={onClose}
      busy={busy}
      title="Import a booking"
      description="A flight, hotel, restaurant or tour you've already booked goes on the plan at its time, and the rest of the day is planned around it."
      size="wide"
      closeOnBackdrop={step.name === "choose" || step.name === "done"}
    >
      {(step.name === "choose" || step.name === "reading") && (
        <ChooseSource reading={step.name === "reading"} error={readError} onRead={(input) => void read(input)} />
      )}
      {step.name === "review" && (
        <Review
          drafts={drafts}
          note={step.note}
          trip={trip}
          context={searchContext}
          saving={saving}
          error={saveError}
          attempted={attempted}
          onChange={(key, patch) => setDrafts((now) => now.map((d) => (d.key === key ? { ...d, ...patch } : d)))}
          onBack={() => {
            setDrafts([]);
            setSaveError(null);
            setStep({ name: "choose" });
          }}
          onSave={() => void save()}
        />
      )}
      {step.name === "done" && (
        <div className="flex flex-col gap-4" data-testid="booking-done">
          <ul className="flex flex-col gap-3">
            {step.saved.map((s) => (
              <li key={s.title + s.when} className="wp-alert wp-alert--success">
                <p className="font-semibold">
                  Added {s.title} · {s.when}
                </p>
                {s.changes.length > 0 ? (
                  <>
                    <p className="mt-1">To make room for it:</p>
                    <ul className="mt-1 list-disc pl-5">
                      {s.changes.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p className="mt-1">Nothing else on the plan had to move.</p>
                )}
              </li>
            ))}
          </ul>
          <div className="flex justify-end gap-2">
            <Button
              variant="secondary"
              onClick={() => {
                setReadError(null);
                setSavedSoFar([]);
                setStep({ name: "choose" });
              }}
            >
              Import another
            </Button>
            <Button onClick={onClose}>Done</Button>
          </div>
        </div>
      )}
    </Modal>
  );
}

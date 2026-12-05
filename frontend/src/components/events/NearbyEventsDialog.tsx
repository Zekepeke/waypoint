"use client";

import { useEffect, useRef, useState } from "react";

import { Button, Input, Modal } from "@/components/ui";
import {
  ApiError,
  getDayEvents,
  isTripConflict,
  type PinnedItemAdded,
  type PinnedItemCreate,
  type TripEvent,
} from "@/lib/api";
import { defaultEnd, kindLabel, priceLabel } from "@/lib/pinnedEvents";
import { formatTimeRange } from "@/lib/tripAdapter";

export interface NearbyEventsDialogProps {
  open: boolean;
  onClose: () => void;
  tripId: string;
  /** The trip day, YYYY-MM-DD. */
  date: string;
  /** How the day is named on the page ("Day 2 · Barcelona"). */
  dayLabel: string;
  /** Ticketmaster ids of the events already pinned on this trip: their cards say "Added" instead of offering to add. */
  pinnedEventIds: ReadonlySet<string>;
  /** Pin the event (the page saves pending edits first and shows the new plan after). Errors are shown here. */
  onAdd: (item: PinnedItemCreate) => Promise<PinnedItemAdded>;
}

type Listing =
  | { state: "loading" }
  | { state: "unavailable" }
  | { state: "ready"; events: TripEvent[]; sample: boolean };

export const UNAVAILABLE_MESSAGE = "Events aren't available right now.";
export const NONE_MESSAGE = "No events found near you this day.";
export const CONFLICT_MESSAGE = "This trip changed, try again.";
/** Shown over the sample events a deployment without a Ticketmaster key serves (source "sample"). */
export const SAMPLE_TITLE = "Sample events";
export const SAMPLE_MESSAGE = "These are examples of what this shows, not real events happening that day.";

function EventImage({ event }: { event: TripEvent }) {
  const [failed, setFailed] = useState(false);
  if (!event.image || failed) {
    return (
      <div className="wp-image-fallback h-full w-full text-xs" aria-hidden="true">
        {kindLabel(event.classification)}
      </div>
    );
  }
  // eslint-disable-next-line @next/next/no-img-element -- a provider's image of any host, shown as it is
  return <img src={event.image} alt="" className="h-full w-full object-cover" onError={() => setFailed(true)} />;
}

function EventCard({ event, added, onAdd }: { event: TripEvent; added: boolean; onAdd: () => void }) {
  const price = priceLabel(event);
  return (
    <li className="flex gap-3 rounded-(--radius-md) border border-(color:--color-border) p-3" data-testid="event-card">
      <div className="h-20 w-28 shrink-0 overflow-hidden rounded-(--radius-sm) border border-(color:--color-border)">
        <EventImage event={event} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <h3 className="truncate font-display text-sm font-bold text-(color:--color-text-primary)">{event.name}</h3>
        <p className="truncate text-xs text-(color:--color-text-secondary)">{event.venue.name}</p>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-(color:--color-text-secondary)">
          <span className="font-semibold text-(color:--color-text-primary)">
            {event.timeTBA || !event.localTime ? "Time TBA" : formatTimeRange(event.localTime)}
          </span>
          <span className="wp-tag">{kindLabel(event.classification)}</span>
          {price && <span>{price}</span>}
        </p>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          {added ? (
            <>
              <span className="wp-tag">Added</span>
              <Button size="sm" disabled>
                Add to plan
              </Button>
            </>
          ) : (
            <Button size="sm" onClick={onAdd}>
              Add to plan
            </Button>
          )}
          {event.url && (
            <Button variant="ghost" size="sm" href={event.url} target="_blank" rel="noopener noreferrer">
              Tickets on Ticketmaster
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}

/** The confirm step: the event's times (start required when it isn't announced), then pin it. */
function ConfirmAdd({
  event,
  date,
  onBack,
  onAdd,
}: {
  event: TripEvent;
  date: string;
  onBack: () => void;
  onAdd: NearbyEventsDialogProps["onAdd"];
}) {
  const knownStart = event.timeTBA ? "" : (event.localTime ?? "");
  const [start, setStart] = useState(knownStart);
  const [end, setEnd] = useState(knownStart ? defaultEnd(knownStart) : "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const startRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!knownStart) startRef.current?.focus();
  }, [knownStart]);

  async function submit() {
    if (!start) {
      setError("Pick the time it starts.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onAdd({
        title: event.name,
        date,
        startTime: start,
        endTime: end || defaultEnd(start),
        timezone: event.timezone ?? null,
        venue: event.venue,
        kind: "event",
        sourceRef: { provider: "ticketmaster", id: event.id, url: event.url ?? null },
      });
    } catch (err) {
      if (isTripConflict(err)) setError(CONFLICT_MESSAGE);
      else setError(err instanceof ApiError ? err.message : "Couldn't add it. Please try again.");
      setSaving(false);
    }
  }

  return (
    <div className="flex flex-col gap-4" data-testid="confirm-add">
      <div>
        <h3 className="font-display text-base font-bold text-(color:--color-text-primary)">{event.name}</h3>
        <p className="text-sm text-(color:--color-text-secondary)">{event.venue.name}</p>
        {event.timeTBA && (
          <p className="wp-helper mt-1">The start time hasn&apos;t been announced. Pick the time you expect it to start.</p>
        )}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Input
          ref={startRef}
          type="time"
          label="Starts"
          value={start}
          required
          onChange={(e) => {
            setStart(e.target.value);
            if (e.target.value) setEnd(defaultEnd(e.target.value));
          }}
        />
        <Input
          type="time"
          label="Ends"
          value={end}
          max="23:59"
          hint="By 23:59 at the latest."
          onChange={(e) => setEnd(e.target.value)}
        />
      </div>
      {error && (
        <p role="alert" className="wp-alert">
          {error}
        </p>
      )}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="secondary" onClick={onBack} disabled={saving}>
          Back
        </Button>
        <Button onClick={() => void submit()} loading={saving}>
          Add to plan
        </Button>
      </div>
    </div>
  );
}

/** "Events" for a trip day: what's on near where the trip is, from Ticketmaster, and pinning one to the plan. */
export default function NearbyEventsDialog({
  open,
  onClose,
  tripId,
  date,
  dayLabel,
  pinnedEventIds,
  onAdd,
}: NearbyEventsDialogProps) {
  const [listing, setListing] = useState<Listing>({ state: "loading" });
  const [chosen, setChosen] = useState<TripEvent | null>(null);

  // Mounted fresh for each day it's opened on (the page keys it by date), so it starts out loading.
  useEffect(() => {
    if (!open) return;
    let live = true;
    getDayEvents(tripId, date)
      .then((found) => {
        if (!live) return;
        setListing(
          found.available
            ? { state: "ready", events: found.events, sample: found.source === "sample" }
            : { state: "unavailable" },
        );
      })
      .catch(() => {
        if (live) setListing({ state: "unavailable" });
      });
    return () => {
      live = false;
    };
  }, [open, tripId, date]);

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={listing.state === "ready" && listing.sample ? SAMPLE_TITLE : "Events nearby"}
      description={dayLabel}
      size="wide"
    >
      {chosen ? (
        <ConfirmAdd event={chosen} date={date} onBack={() => setChosen(null)} onAdd={onAdd} />
      ) : listing.state === "loading" ? (
        <p className="wp-helper" role="status">
          Looking for events…
        </p>
      ) : listing.state === "unavailable" ? (
        <p className="wp-alert wp-alert--info">{UNAVAILABLE_MESSAGE}</p>
      ) : listing.events.length === 0 ? (
        <p className="wp-alert wp-alert--info">{NONE_MESSAGE}</p>
      ) : (
        <>
          {listing.sample && <p className="wp-alert wp-alert--info mb-3">{SAMPLE_MESSAGE}</p>}
          <ul className="flex flex-col gap-3">
            {listing.events.map((event) => (
              <EventCard
                key={event.id}
                event={event}
                added={pinnedEventIds.has(event.id)}
                onAdd={() => setChosen(event)}
              />
            ))}
          </ul>
        </>
      )}
    </Modal>
  );
}

"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { LocationPicker, type VerifiedPlace } from "@/components/LocationPicker";
import { Button, Modal } from "@/components/ui";
import { ApiError, copyTrip, generateTripPlan, type TripResponse } from "@/lib/api";
import { isHiddenDate } from "@/lib/hiddenDates";

export interface CopyTripDialogProps {
  open: boolean;
  /** The trip being copied, as the page has it (a shared trip's dates may be stand-ins: only its length is used). */
  trip: Pick<
    TripResponse,
    "id" | "name" | "tripType" | "startDate" | "endDate" | "preferences" | "startingCity" | "startingCityPlaceId"
  >;
  onClose: () => void;
}

const DAY_MS = 86_400_000;

function addDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d) + days * DAY_MS).toISOString().slice(0, 10);
}

function daysBetween(start: string, end: string): number {
  const [sy, sm, sd] = start.slice(0, 10).split("-").map(Number);
  const [ey, em, ed] = end.slice(0, 10).split("-").map(Number);
  return Math.round((Date.UTC(ey, em - 1, ed) - Date.UTC(sy, sm - 1, sd)) / DAY_MS) + 1;
}

function todayIso(): string {
  const now = new Date();
  return new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())).toISOString().slice(0, 10);
}

/** Where the copy starts by default: the original's own start if it's still ahead, else two weeks from today. */
function defaultStart(trip: CopyTripDialogProps["trip"]): string {
  const today = todayIso();
  const own = trip.startDate.slice(0, 10);
  return !isHiddenDate(own) && own >= today ? own : addDays(today, 14);
}

/**
 * Copy a trip into the traveler's own trips: pick its dates (as long as the original by default, and never shorter,
 * so its plan still fits), where a destination trip leaves from (the original's city, or another), and whether it
 * suggests flights and hotels, then open the copy. A copy as long as the original, leaving from the same city, keeps
 * its plan; otherwise a new plan is made for it, from the same places.
 */
export default function CopyTripDialog({ open, trip, onClose }: CopyTripDialogProps) {
  const router = useRouter();
  const length = Math.max(1, daysBetween(trip.startDate, trip.endDate));
  const [start, setStart] = useState(() => defaultStart(trip));
  const [end, setEnd] = useState(() => addDays(defaultStart(trip), length - 1));
  const [suggestTransport, setSuggestTransport] = useState(trip.preferences?.suggestTransport ?? true);
  const [suggestHotels, setSuggestHotels] = useState(trip.preferences?.suggestHotels ?? true);
  // A destination trip's departure city: the original's, or one the traveler picks (where flights leave from).
  const original = trip.tripType === "destination" && trip.startingCity && trip.startingCityPlaceId
    ? { name: trip.startingCity, placeId: trip.startingCityPlaceId }
    : null;
  const [departure, setDeparture] = useState<"original" | "new">(original ? "original" : "new");
  const [newDeparture, setNewDeparture] = useState<VerifiedPlace | null>(null);
  const [stage, setStage] = useState<"idle" | "copying" | "planning">("idle");
  const [error, setError] = useState<string | null>(null);

  const today = todayIso();
  const earliestEnd = start ? addDays(start, length - 1) : "";
  const chosenDays = start && end ? daysBetween(start, end) : 0;
  const datesProblem = !start || !end
    ? "Choose a start and end date."
    : start < today
      ? "The trip can't start in the past."
      : chosenDays < length
        ? `This trip needs at least ${length} days, as many as the trip it copies.`
        : null;
  const departureProblem = trip.tripType === "destination" && departure === "new" && !newDeparture
    ? "Choose the city the trip leaves from, or keep the original's."
    : null;
  const problem = datesProblem ?? departureProblem;
  const movesDeparture = departure === "new" && newDeparture !== null && newDeparture.placeId !== original?.placeId;
  const busy = stage !== "idle";

  function changeStart(next: string) {
    setStart(next);
    setError(null);
    // Moving the start keeps the trip at least as long: the end follows when it would fall short.
    if (next && (!end || daysBetween(next, end) < length)) setEnd(addDays(next, length - 1));
  }

  async function save() {
    if (problem || busy) return;
    setError(null);
    setStage("copying");
    try {
      const { trip: copy, planCopied } = await copyTrip(trip.id, {
        startDate: start,
        endDate: end,
        suggestHotels,
        suggestTransport: trip.tripType === "destination" ? suggestTransport : false,
        ...(movesDeparture && newDeparture
          ? { startingCity: newDeparture.description || newDeparture.name, startingCityPlaceId: newDeparture.placeId }
          : {}),
      });
      if (!planCopied) {
        setStage("planning");
        await generateTripPlan(copy.id);
      }
      router.push(`/trip-planning?id=${encodeURIComponent(copy.id)}`);
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Couldn't copy the trip.");
      setStage("idle");
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => !busy && onClose()}
      title="Copy to My Trips"
      description={`${trip.name}: a copy you own and can change. The original stays as it is.`}
      busy={busy}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={save} disabled={Boolean(problem) || busy} loading={busy}>
            {stage === "planning" ? "Planning your dates…" : stage === "copying" ? "Copying…" : "Copy trip"}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <fieldset className="space-y-2">
          <legend className="text-xs font-semibold text-ink">Dates</legend>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1 text-[11px] text-muted">
              <span>Start</span>
              <input
                type="date"
                aria-label="Start date"
                className="wp-control w-full"
                value={start}
                min={today}
                disabled={busy}
                onChange={(e) => changeStart(e.target.value)}
              />
            </label>
            <label className="space-y-1 text-[11px] text-muted">
              <span>End</span>
              <input
                type="date"
                aria-label="End date"
                className="wp-control w-full"
                value={end}
                min={earliestEnd || today}
                disabled={busy}
                onChange={(e) => {
                  setEnd(e.target.value);
                  setError(null);
                }}
              />
            </label>
          </div>
          <p className="text-[11px] text-muted">
            {chosenDays > length
              ? `${chosenDays} days: longer than the original's ${length}, so a new plan is made for your dates.`
              : `${length} ${length === 1 ? "day" : "days"}, like the original: its plan comes with it. It can be longer, not shorter.`}
          </p>
        </fieldset>

        {trip.tripType === "destination" && (
          <fieldset className="space-y-2">
            <legend className="text-xs font-semibold text-ink">Leaving from</legend>
            {original && (
              <label className="flex items-center gap-2 text-xs text-ink">
                <input
                  type="radio"
                  name="copy-departure"
                  checked={departure === "original"}
                  disabled={busy}
                  onChange={() => setDeparture("original")}
                />
                Keep the original: {original.name}
              </label>
            )}
            <label className="flex items-center gap-2 text-xs text-ink">
              <input
                type="radio"
                name="copy-departure"
                checked={departure === "new"}
                disabled={busy}
                onChange={() => setDeparture("new")}
              />
              {original ? "Leave from somewhere else" : "Choose where the trip leaves from"}
            </label>
            {departure === "new" && (
              <LocationPicker
                id="copy-departure-city"
                label="Starting city"
                value={newDeparture}
                onChange={setNewDeparture}
                placeholder="e.g. New York, NY"
                disabled={busy}
              />
            )}
            {movesDeparture && (
              <p className="text-[11px] text-muted">
                A new starting city gets a new plan made for it, from the same places (its flights and cost change).
              </p>
            )}
          </fieldset>
        )}

        <fieldset className="space-y-2">
          <legend className="text-xs font-semibold text-ink">Suggestions</legend>
          {trip.tripType === "destination" && (
            <label className="flex items-center gap-2 text-xs text-ink">
              <input
                type="checkbox"
                checked={suggestTransport}
                disabled={busy}
                onChange={(e) => setSuggestTransport(e.target.checked)}
              />
              Suggest flights
            </label>
          )}
          <label className="flex items-center gap-2 text-xs text-ink">
            <input
              type="checkbox"
              checked={suggestHotels}
              disabled={busy}
              onChange={(e) => setSuggestHotels(e.target.checked)}
            />
            Suggest hotels
          </label>
          <p className="text-[11px] text-muted">Left off, they&apos;re still estimated in the trip&apos;s cost.</p>
        </fieldset>

        {(problem || error) && (
          <p className="text-xs text-rose-600" role="alert">{error ?? problem}</p>
        )}
      </div>
    </Modal>
  );
}

"use client";

import { useEffect, useRef, useState } from "react";

import { MustVisitPicker } from "@/components/MustVisitPicker";
import {
  addTripMustVisit,
  ApiError,
  isTripConflict,
  NOT_YOUR_MUST_VISIT_CODE,
  removeTripMustVisit,
  warmMustVisitSearch,
  type MustVisitPlace,
  type MustVisitResult,
  type MustVisitTripContext,
  type TripResponse,
} from "@/lib/api";
import { couldntFit } from "@/lib/mustVisit";

export interface MustVisitSectionProps {
  tripId: string;
  /** The trip as the page has it; null until it has loaded. Other members' changes arrive here through useLiveTrip. */
  trip: TripResponse | null;
  currentUserId?: string;
  /** The trip's owner, who may remove anyone's must-visit. */
  isOwner?: boolean;
  /** Where must-visits can be (the trip's stops); null until they are known. */
  context: MustVisitTripContext | null;
  /** Owners and editors. Anyone else (a shared, read-only view) sees the list with no add or remove. */
  canEdit: boolean;
  /** What the last generation did with each place. */
  results: MustVisitResult[];
  /** Search for this when the section opens. */
  initialQuery?: string;
  /** An add or remove worked: the trip at its new version. */
  onTripChange: (trip: TripResponse) => void;
}

function whoAdded(place: MustVisitPlace): string {
  return place.addedByUsername || "the person who added it";
}

/**
 * The trip's shared must-visit list. Any owner or editor adds places; you remove only the ones you added, unless
 * you own the trip (then any). Only the owner removes a place the group voted for, which vetoes it. Adding or
 * removing never plans the trip again: the section says the changes apply the next time the plan is generated, and
 * lists the places the last plan couldn't fit, with why.
 */
export default function MustVisitSection({
  tripId,
  trip,
  currentUserId,
  isOwner = false,
  context,
  canEdit,
  results,
  initialQuery,
  onTripChange,
}: MustVisitSectionProps) {
  const [busy, setBusy] = useState<"add" | "remove" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const working = useRef(false);
  // The first search doesn't wait for the server to work out where the trip is: it's asked to as the section opens.
  useEffect(() => {
    if (canEdit && context) warmMustVisitSearch(context);
  }, [canEdit, context]);

  // A place being added: listed at once, while it's saved (taken back off if the save fails).
  const [adding, setAdding] = useState<MustVisitPlace | null>(null);

  const saved = trip?.mustVisit ?? [];
  const list = adding && !saved.some((p) => p.placeId === adding.placeId)
    ? [...saved, { ...adding, addedBy: currentUserId }]
    : saved;
  const unfit = couldntFit(results, list);

  async function run(kind: "add" | "remove", action: () => Promise<TripResponse>, onError: (err: ApiError) => string) {
    if (working.current) return;
    working.current = true;
    setBusy(kind);
    setError(null);
    try {
      onTripChange(await action());
    } catch (err) {
      // A 409 is reported to the page (toast and reload of the latest trip) by the API layer, like any other edit.
      if (!isTripConflict(err)) {
        setError(err instanceof ApiError ? onError(err) : "Couldn't update the must-visit places. Please try again.");
      }
    } finally {
      working.current = false;
      setBusy(null);
    }
  }

  function add(place: MustVisitPlace) {
    if (working.current) return;
    setAdding(place);
    // A place already on the list comes back as 400 must_visit_exists, whose message names who added it.
    void run("add", () => addTripMustVisit(tripId, { placeId: place.placeId, name: place.name }), (err) => err.message)
      .finally(() => setAdding(null));
  }

  function remove(place: MustVisitPlace) {
    void run("remove", () => removeTripMustVisit(tripId, place.id || place.placeId), (err) =>
      err.code !== NOT_YOUR_MUST_VISIT_CODE
        ? err.message
        : place.addedByVote
          ? `The group voted for ${place.name}, so only the trip's owner can remove it.`
          : `Only ${whoAdded(place)} or the trip's owner can remove ${place.name}. Ask one of them to remove it.`,
    );
  }

  return (
    <div className="space-y-3">
      <div>
        <h4 className="wp-h4">Must-visit places</h4>
        <p className="wp-helper">Places the group wants on the trip. Each person can remove the ones they added, and the trip&apos;s owner can
          remove any. Places the group voted for can only be removed by the owner, and votes won&apos;t add them back.</p>
      </div>

      {!trip ? (
        <p className="wp-helper" role="status">
          Loading must-visit places...
        </p>
      ) : (
        <>
          <MustVisitPicker
            key={initialQuery ?? ""}
            initialQuery={initialQuery}
            id="trip-must-visit-modal"
            context={context}
            value={list}
            onChange={() => undefined}
            onAdd={add}
            onRemove={remove}
            canRemove={(place) => isOwner || (!place.addedByVote && (!place.addedBy || place.addedBy === currentUserId))}
            readOnly={!canEdit}
            emptyText={
              canEdit
                ? "No must-visit places yet. Search above to add one."
                : "No must-visit places have been added to this trip."
            }
          />
          {busy && (
            <p className="wp-helper" role="status">
              {busy === "add" ? "Adding..." : "Removing..."}
            </p>
          )}
          {error && (
            <p className="wp-helper wp-helper--error" role="alert">
              {error}
            </p>
          )}
          {canEdit && (
            <p className="wp-helper">
              Changes apply the next time the plan is generated. Use Regenerate at the top of the page, then Save &amp;
              regenerate.
            </p>
          )}
        </>
      )}

      {unfit.length > 0 && (
        <section
          aria-labelledby="must-visit-unfit"
          style={{
            border: "var(--border-hairline) solid var(--color-border)",
            borderRadius: "var(--radius-sm)",
            background: "var(--color-surface)",
            padding: "var(--space-3)",
          }}
        >
          <h5 id="must-visit-unfit" className="wp-label">
            Couldn&apos;t fit
          </h5>
          <ul className="m-0 list-none p-0" style={{ marginTop: "var(--space-2)" }}>
            {unfit.map((result) => (
              <li key={result.placeId} style={{ padding: "var(--space-1) 0" }}>
                <span className="wp-body-sm" style={{ fontWeight: "var(--font-weight-semibold)" }}>
                  {result.name}
                </span>
                {result.reasonText && <span className="wp-helper block">{result.reasonText}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

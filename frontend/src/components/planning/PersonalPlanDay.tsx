"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import PlaceImage from "@/components/PlaceImage";
import { formatTimeWindow } from "@/components/planning/types";
import TimeRangeEditor from "@/components/itinerary/TimeRangeEditor";
import { Button, Input, Modal } from "@/components/ui";
import {
  fetchPersonalCandidates,
  slotAtEnd,
  visitFromCandidate,
  type PersonalCandidate,
  type PersonalVisit,
} from "@/lib/personalPlans";
import type { PersonalPlans } from "@/lib/usePersonalPlans";

export interface PersonalPlanDayProps {
  /** The day's date (YYYY-MM-DD), which is what a personal plan is keyed by. */
  day: string | null;
  personal: PersonalPlans;
  /** The group day's own visits: places that can be put back after taking them out of my plan. */
  groupVisits: PersonalCandidate[];
  /** The number of my plan's first stop, which is the number on its pin on the map; the rest follow. */
  firstNumber?: number;
  /** The group plan's list for the day, drawn as it always was while the day shows the group plan. */
  children: ReactNode;
}

const SHOWN = 12;

/**
 * Story 14: a "Group plan / My plan" switch for one trip day. The group plan is the page's own list, passed in as
 * children and left alone; My plan is the member's private copy of the day, made from the group's on request.
 * Renders only the children for anyone who can't have a personal plan (not on the trip).
 */
export default function PersonalPlanDay({ day, personal, groupVisits, firstNumber = 1, children }: PersonalPlanDayProps) {
  if (!day || !personal.enabled || personal.loading) return <>{children}</>;
  const mode = personal.modeFor(day);
  return (
    <div className="space-y-3">
      <div className="wp-segmented" role="group" aria-label="Plan to show for this day" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="wp-segment" aria-pressed={mode === "group"} onClick={() => personal.setMode(day, "group")}>
          Group plan
        </button>
        <button type="button" className="wp-segment" aria-pressed={mode === "mine"} onClick={() => personal.setMode(day, "mine")}>
          My plan
        </button>
      </div>
      {mode === "group" ? children : <MyPlan day={day} personal={personal} groupVisits={groupVisits} firstNumber={firstNumber} />}
    </div>
  );
}

function MyPlan({ day, personal, groupVisits, firstNumber = 1 }: Omit<PersonalPlanDayProps, "children"> & { day: string }) {
  const plan = personal.planFor(day);
  const busy = personal.busy(day);
  const error = personal.errorFor(day);
  const [picking, setPicking] = useState(false);
  const [retiming, setRetiming] = useState<number | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const shownError = localError ?? error;
  const errorRef = useRef<HTMLParagraphElement>(null);
  // An error is at the top of the plan: bring it into view when the action that caused it was further down.
  useEffect(() => {
    if (shownError) errorRef.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }, [shownError]);

  if (!plan) {
    return (
      <div className="wp-card wp-card--padded space-y-3">
        <p className="wp-body-sm">
          Make a plan that is only yours for this day. It starts as a copy of the group plan, and nobody else sees what you
          change.
        </p>
        {shownError && (
          <p role="alert" className="wp-alert">
            {shownError}
          </p>
        )}
        <Button loading={busy} onClick={() => void personal.create(day)}>
          Create my plan
        </Button>
      </div>
    );
  }

  const visits = plan.activities;
  const byTime = (list: PersonalVisit[]) => [...list].sort((a, b) => a.startTime.localeCompare(b.startTime));

  async function save(next: PersonalVisit[]): Promise<boolean> {
    setLocalError(null);
    return personal.save(day, byTime(next));
  }

  async function add(candidate: PersonalCandidate) {
    const slot = slotAtEnd(visits);
    if (!slot) {
      setLocalError("There is no room left in this day. Take something out first.");
      return;
    }
    if (await save([...visits, visitFromCandidate(candidate, slot)])) setPicking(false);
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <p className="wp-tag" data-testid="personal-private-label">
          Your plan. Only you can see this.
        </p>
        {busy && (
          <span className="wp-meta" role="status">
            Saving…
          </span>
        )}
      </div>

      {plan.stopChanged && (
        <p className="wp-alert wp-alert--warning" role="status">
          The group plan for this date has changed. It now covers {plan.groupStopName}, and your plan is still for{" "}
          {plan.stopName}.
        </p>
      )}
      {shownError && (
        <p ref={errorRef} role="alert" className="wp-alert">
          {shownError}
        </p>
      )}

      {visits.length === 0 ? (
        <p className="wp-state wp-body-sm">Nothing in your plan for this day yet.</p>
      ) : (
        <ol className="flex flex-col gap-3 list-none p-0 m-0">
          {visits.map((visit, index) => (
            <li key={`${visit.placeId ?? visit.name}-${index}`}>
              <article className="rounded-2xl border border-border/80 bg-panel p-3.5 flex flex-col gap-2.5 min-w-0">
                <div className="flex items-center gap-2.5 min-w-0">
                  <span className="w-6 h-6 rounded-full bg-sun text-ink border border-ink flex items-center justify-center font-bold text-xs shrink-0 select-none">
                    {firstNumber + index}
                  </span>
                  <h3 className="font-display font-bold text-sm sm:text-base text-ink leading-tight truncate">{visit.name}</h3>
                </div>
                <div className="flex items-start gap-3 min-w-0">
                  <PlaceImage
                    name={visit.name}
                    lat={visit.location?.lat}
                    lng={visit.location?.lng}
                    imageUrl={visit.imageUrl}
                    stored={visit}
                    showCredit={false}
                    className="w-20 h-16 sm:w-22 sm:h-18 rounded-lg border border-border/60 shrink-0 overflow-hidden"
                  />
                  <div className="min-w-0 flex-1 flex flex-col gap-2 justify-center">
                    <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-surface-muted text-ink border border-border w-fit">
                      <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
                        <circle cx="8" cy="8" r="7" />
                        <path d="M8 4v4l2.5 2.5" />
                      </svg>
                      <span>{formatTimeWindow(visit.startTime, visit.endTime)}</span>
                    </span>
                    <div className="flex items-center gap-1.5 flex-wrap min-w-0">
                      <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs text-muted border border-border/80 bg-surface/40 capitalize">
                        {visit.category.replace(/_/g, " ")}
                      </span>
                      {visit.mustVisit && (
                        <span className="wp-tag" title="On the trip's must-visit list">
                          Must-visit
                        </span>
                      )}
                    </div>
                  </div>
                </div>
                {retiming === index ? (
                  <TimeRangeEditor
                    start={visit.startTime}
                    end={visit.endTime}
                    activityName={visit.name}
                    onSave={async (start, end) => {
                      const ok = await save(visits.map((v, i) => (i === index ? { ...v, startTime: start, endTime: end } : v)));
                      if (ok) setRetiming(null);
                    }}
                    onCancel={() => setRetiming(null)}
                  />
                ) : (
                  <div className="flex gap-2">
                    <Button size="sm" variant="secondary" disabled={busy} onClick={() => setRetiming(index)}>
                      Change time
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      aria-label={`Remove ${visit.name}`}
                      onClick={() => void save(visits.filter((_, i) => i !== index))}
                    >
                      Remove
                    </Button>
                  </div>
                )}
              </article>
            </li>
          ))}
        </ol>
      )}

      <div className="flex gap-2 flex-wrap">
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => setPicking((open) => !open)}>
          {picking ? "Close" : "Add activity"}
        </Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => setConfirmReset(true)}>
          Reset to group plan
        </Button>
      </div>

      {picking && (
        <ActivityPicker
          tripId={personal.tripId}
          groupVisits={groupVisits}
          taken={new Set(visits.map((v) => v.placeId).filter((id): id is string => Boolean(id)))}
          busy={busy}
          onPick={(candidate) => void add(candidate)}
        />
      )}

      <Modal
        open={confirmReset}
        onClose={() => setConfirmReset(false)}
        busy={busy}
        title="Reset to the group plan?"
        description="This deletes your plan for this day. You will see the group plan again, and you can make a new plan any time."
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmReset(false)} disabled={busy}>
              Keep my plan
            </Button>
            <Button
              variant="danger"
              loading={busy}
              onClick={async () => {
                if (await personal.reset(day)) setConfirmReset(false);
              }}
            >
              Delete my plan
            </Button>
          </>
        }
      />
    </div>
  );
}

/** Pick a place for my plan: the trip's own suggested places and the group day's visits, searchable by name. */
function ActivityPicker({
  tripId,
  groupVisits,
  taken,
  busy,
  onPick,
}: {
  tripId: string | null;
  groupVisits: PersonalCandidate[];
  taken: Set<string>;
  busy: boolean;
  onPick: (candidate: PersonalCandidate) => void;
}) {
  const [pool, setPool] = useState<PersonalCandidate[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (!tripId) return;
    let cancelled = false;
    fetchPersonalCandidates(tripId)
      .then((found) => !cancelled && setPool(found))
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
    };
  }, [tripId]);

  const matches = useMemo(() => {
    const all = new Map<string, PersonalCandidate>();
    for (const c of [...groupVisits, ...(pool ?? [])]) if (!taken.has(c.placeId) && !all.has(c.placeId)) all.set(c.placeId, c);
    const q = query.trim().toLowerCase();
    return [...all.values()].filter((c) => !q || c.name.toLowerCase().includes(q));
  }, [groupVisits, pool, taken, query]);

  return (
    <div className="wp-card wp-card--padded space-y-3" role="region" aria-label="Add an activity to my plan">
      <Input
        type="search"
        label="Search places"
        placeholder="Search by name"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      {failed && (
        <p role="alert" className="wp-alert">
          Couldn&apos;t load places to add. Close this and try again.
        </p>
      )}
      {!pool && !failed && <p className="wp-meta">Loading places…</p>}
      {(pool || failed) && matches.length === 0 && <p className="wp-meta">No places match that name.</p>}
      <ul className="list-none p-0 m-0 flex flex-col gap-2 max-h-72 overflow-y-auto">
        {matches.slice(0, SHOWN).map((c) => (
          <li key={c.placeId} className="flex items-center justify-between gap-2 min-w-0">
            <span className="min-w-0">
              <span className="block text-sm font-semibold text-ink truncate">{c.name}</span>
              <span className="block wp-meta capitalize truncate">{c.category.replace(/_/g, " ")}</span>
            </span>
            <Button size="sm" variant="secondary" disabled={busy} aria-label={`Add ${c.name}`} onClick={() => onPick(c)}>
              Add
            </Button>
          </li>
        ))}
      </ul>
      {matches.length > SHOWN && <p className="wp-meta">Showing {SHOWN} of {matches.length}. Search to narrow them down.</p>}
    </div>
  );
}

"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  createPersonalPlan,
  deletePersonalPlan,
  fetchPersonalPlans,
  savePersonalPlan,
  type PersonalPlan,
  type PersonalVisit,
} from "@/lib/personalPlans";

export type PlanMode = "group" | "mine";

export interface PersonalPlans {
  /** False for anyone who isn't on the trip (and while there is no trip): no toggle, nothing fetched. */
  enabled: boolean;
  tripId: string | null;
  loading: boolean;
  /** Which plan a day shows: what the traveler picked, else "mine" when they have one for it. */
  modeFor: (day: string) => PlanMode;
  setMode: (day: string, mode: PlanMode) => void;
  /** The day is showing My plan right now (so the group plan's own controls for it are not on screen). */
  showsMine: (day: string | null) => boolean;
  /** My plan for the day as it should be drawn (the edit being saved is shown while it saves). */
  planFor: (day: string) => PersonalPlan | null;
  /** The visits of every day that shows My plan and has one, by date (what the map draws instead of the group's). */
  mineByDay: Record<string, PersonalVisit[]>;
  /** A save or reset for this day is running: its controls wait, so saves never overlap or land out of order. */
  busy: (day: string) => boolean;
  errorFor: (day: string) => string | null;
  create: (day: string) => Promise<void>;
  save: (day: string, visits: PersonalVisit[]) => Promise<boolean>;
  reset: (day: string) => Promise<boolean>;
}

const message = (err: unknown, fallback: string) => (err instanceof Error && err.message ? err.message : fallback);

/**
 * The traveler's personal plans for a trip, by day (Story 14). Fetched for members only, and again whenever the
 * trip's version moves (a regeneration can change a day's stop or remove the day). Edits are saved one at a time
 * per day; a failed save puts the last saved plan back and says why.
 */
export function usePersonalPlans(tripId: string | null, enabled: boolean, tripVersion?: number | null): PersonalPlans {
  const on = Boolean(tripId && enabled);
  const [saved, setSaved] = useState<Record<string, PersonalPlan>>({});
  const [pending, setPending] = useState<Record<string, PersonalPlan>>({});
  const [chosen, setChosen] = useState<Record<string, PlanMode>>({});
  const [errors, setErrors] = useState<Record<string, string | null>>({});
  const [loaded, setLoaded] = useState<string | null>(null);
  const [busyDays, setBusyDays] = useState<Record<string, boolean>>({});
  const running = useRef(new Set<string>());
  const latestFetch = useRef(0);
  const refetchWhenIdle = useRef(false);

  const load = useCallback(async () => {
    if (!tripId) return;
    if (running.current.size > 0) {
      refetchWhenIdle.current = true; // a write is running: read after it, so the read can't undo it
      return;
    }
    const ticket = ++latestFetch.current;
    try {
      const plans = await fetchPersonalPlans(tripId);
      if (ticket !== latestFetch.current || running.current.size > 0) return;
      setSaved(Object.fromEntries(plans.map((p) => [p.dayId, p])));
    } catch {
      // Keep what is shown; the next trip update tries again.
    } finally {
      if (ticket === latestFetch.current) setLoaded(tripId);
    }
  }, [tripId]);

  useEffect(() => {
    if (!on) return;
    void load();
  }, [on, load, tripVersion]);

  /** Run one write for a day, alone. Returns false (after showing why) if it failed or one was already running. */
  const write = useCallback(
    async (day: string, optimistic: PersonalPlan | null, run: () => Promise<PersonalPlan | null>): Promise<boolean> => {
      if (running.current.has(day)) return false;
      running.current.add(day);
      setBusyDays((b) => ({ ...b, [day]: true }));
      setErrors((e) => ({ ...e, [day]: null }));
      if (optimistic) setPending((p) => ({ ...p, [day]: optimistic }));
      try {
        const result = await run();
        setSaved((s) => {
          const next = { ...s };
          if (result) next[day] = result;
          else delete next[day];
          return next;
        });
        return true;
      } catch (err) {
        setErrors((e) => ({ ...e, [day]: message(err, "Couldn't save your plan. Try again.") }));
        return false; // `saved` still holds the last saved plan, which is what shows again
      } finally {
        running.current.delete(day);
        setPending((p) => {
          const next = { ...p };
          delete next[day];
          return next;
        });
        setBusyDays((b) => ({ ...b, [day]: false }));
        if (running.current.size === 0 && refetchWhenIdle.current) {
          refetchWhenIdle.current = false;
          void load();
        }
      }
    },
    [load],
  );

  const create = useCallback(
    async (day: string) => {
      if (!tripId) return;
      const ok = await write(day, null, () => createPersonalPlan(tripId, day));
      if (ok) setChosen((c) => ({ ...c, [day]: "mine" }));
    },
    [tripId, write],
  );

  const save = useCallback(
    (day: string, visits: PersonalVisit[]) => {
      const current = saved[day];
      if (!tripId || !current) return Promise.resolve(false);
      return write(day, { ...current, activities: visits }, () => savePersonalPlan(tripId, day, visits));
    },
    [tripId, saved, write],
  );

  const reset = useCallback(
    async (day: string) => {
      if (!tripId) return false;
      const ok = await write(day, null, async () => {
        await deletePersonalPlan(tripId, day);
        return null;
      });
      if (ok)
        setChosen((c) => {
          const next = { ...c };
          delete next[day]; // with no plan the day is back on the group plan
          return next;
        });
      return ok;
    },
    [tripId, write],
  );

  const planFor = useCallback((day: string) => pending[day] ?? saved[day] ?? null, [pending, saved]);
  const modeFor = useCallback((day: string): PlanMode => chosen[day] ?? (saved[day] ? "mine" : "group"), [chosen, saved]);
  const showsMine = useCallback(
    (day: string | null) => Boolean(day && on && loaded === tripId && modeFor(day) === "mine"),
    [on, loaded, tripId, modeFor],
  );
  const setMode = useCallback((day: string, mode: PlanMode) => setChosen((c) => ({ ...c, [day]: mode })), []);

  const mineByDay = useMemo(() => {
    const out: Record<string, PersonalVisit[]> = {};
    if (!on || loaded !== tripId) return out;
    for (const day of new Set([...Object.keys(saved), ...Object.keys(pending)])) {
      const plan = pending[day] ?? saved[day];
      if (plan && (chosen[day] ?? "mine") === "mine") out[day] = plan.activities;
    }
    return out;
  }, [on, loaded, tripId, saved, pending, chosen]);

  return {
    enabled: on,
    tripId,
    loading: on && loaded !== tripId,
    modeFor,
    setMode,
    showsMine,
    planFor,
    mineByDay,
    busy: (day) => Boolean(busyDays[day]),
    errorFor: (day) => errors[day] ?? null,
    create,
    save,
    reset,
  };
}

/** Why an activity can't be added to this day's group plan right now (null when it can): the day is showing My plan,
 * and adding from Additional Activities would change the group's plan behind it. */
export function groupAddRefusal(personal: Pick<PersonalPlans, "showsMine">, day: string | null, dayNumber: number): string | null {
  return personal.showsMine(day)
    ? `Day ${dayNumber} is showing your plan. Switch to the group plan to add to it.`
    : null;
}

/** The stop count a day's header shows: my plan's when that is the plan shown, else the group's. */
export function shownStopCount(groupTotal: number, mine: PersonalPlan | null, showsMine: boolean): number {
  return showsMine && mine ? mine.activities.length : groupTotal;
}

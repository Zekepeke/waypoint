"use client";

import { useState, type FormEvent } from "react";

import Icon from "@/components/Icon";
import TripCreationProgress, { type CreationStage } from "@/components/TripCreationProgress";
import { Button, Input } from "@/components/ui";
import { groupByCountry, likelyDestination, type GamePlace, type GameTripRequest } from "@/lib/game";

const PACES: { value: GameTripRequest["pace"]; label: string }[] = [
  { value: "relaxed", label: "Relaxed" },
  { value: "moderate", label: "Moderate" },
  { value: "packed", label: "Packed" },
];

function isoDate(d: Date): string {
  const local = new Date(d.getTime() - d.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + days);
  return isoDate(d);
}

export interface SuitcaseDrawerProps {
  places: GamePlace[];
  onClose: () => void;
  onPlan: (request: GameTripRequest) => void;
  /** Takes a place out; rejects (with a message to show) when it couldn't. */
  onRemove: (placeId: string) => Promise<void>;
  /** Takes every place out; rejects when it couldn't. */
  onRemoveAll: () => Promise<void>;
  planning: CreationStage | null;
  planError: string | null;
}

/** The kept places by country, and the form that turns them into a trip. */
export default function SuitcaseDrawer({ places, onClose, onPlan, onRemove, onRemoveAll, planning, planError }: SuitcaseDrawerProps) {
  const today = isoDate(new Date());
  const [startDate, setStartDate] = useState(() => addDays(today, 30));
  const [endDate, setEndDate] = useState(() => addDays(today, 32));
  const [budget, setBudget] = useState("1500");
  const [pace, setPace] = useState<GameTripRequest["pace"]>("moderate");
  const [formError, setFormError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [confirmingAll, setConfirmingAll] = useState(false);
  const [removingAll, setRemovingAll] = useState(false);
  const groups = groupByCountry(places);
  const destination = likelyDestination(places);

  const remove = async (place: GamePlace) => {
    setRemoving(place.placeId);
    setRemoveError(null);
    try {
      await onRemove(place.placeId);
    } catch {
      setRemoveError(`We couldn't take ${place.name} out. Try again.`);
    } finally {
      setRemoving(null);
    }
  };

  const removeAll = async () => {
    setRemovingAll(true);
    setRemoveError(null);
    try {
      await onRemoveAll();
      setConfirmingAll(false);
    } catch {
      setRemoveError("We couldn't empty your suitcase. Try again.");
    } finally {
      setRemovingAll(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const amount = Number(budget);
    if (!startDate || !endDate || endDate < startDate) {
      setFormError("Pick an end date on or after the start date.");
      return;
    }
    if (!Number.isFinite(amount) || amount <= 0) {
      setFormError("Enter a budget above $0.");
      return;
    }
    setFormError(null);
    onPlan({ startDate, endDate, budget: amount, pace });
  };

  return (
    <div className="fixed inset-0 z-60 flex justify-end" role="presentation">
      <button type="button" aria-label="Close suitcase" className="absolute inset-0 bg-(color:--color-overlay)"
        onClick={onClose} />
      <aside aria-label="Your suitcase"
        className="relative flex h-full w-full max-w-[26rem] flex-col bg-(color:--color-background) shadow-2xl">
        <div className="flex items-start justify-between gap-3 border-b border-(color:--color-border) px-5 py-4">
          <div>
            <h2 className="wp-h3 m-0">Your suitcase</h2>
            <p className="m-0 text-sm text-(color:--color-text-secondary)">
              {places.length === 0 ? "Nothing packed yet" : `${places.length} ${places.length === 1 ? "place" : "places"} in ${groups.length} ${groups.length === 1 ? "country" : "countries"}`}
            </p>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close">Close</Button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4 flex flex-col gap-4">
          {places.length === 0 && (
            <p className="text-sm text-(color:--color-text-secondary)">
              Keep places you&apos;d like to visit after each round. They show up here, and your trip is built from them.
            </p>
          )}
          {places.length > 1 && (confirmingAll ? (
            <div role="group" aria-label="Empty the suitcase"
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-(color:--color-border) bg-(color:--color-surface) p-3">
              <span className="text-sm font-semibold">Remove all {places.length} places?</span>
              <div className="flex gap-2">
                <Button variant="ghost" size="sm" onClick={() => setConfirmingAll(false)} disabled={removingAll}>Cancel</Button>
                <Button variant="secondary" size="sm" onClick={() => void removeAll()} loading={removingAll}>Remove all</Button>
              </div>
            </div>
          ) : (
            <div className="flex justify-end">
              <Button variant="ghost" size="sm" onClick={() => setConfirmingAll(true)}
                disabled={removing !== null || planning !== null}>
                Remove all
              </Button>
            </div>
          ))}
          {removeError && <p role="alert" className="m-0 text-sm text-(color:--color-error)">{removeError}</p>}
          {groups.map((group) => (
            <section key={group.country} className="rounded-xl border border-(color:--color-border) bg-(color:--color-surface) p-3">
              <div className="mb-2 flex items-baseline justify-between gap-2">
                <h3 className="wp-h4 m-0">{group.country}</h3>
                <span className="text-xs text-(color:--color-text-secondary)">
                  {group.places.length} kept
                </span>
              </div>
              <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
                {group.places.map((p) => (
                  <li key={p.placeId} className="flex items-center gap-2 text-sm">
                    <Icon name="map-pin" size={14} />
                    <span className="min-w-0 flex-1">
                      <span className="font-semibold">{p.name}</span>
                      <span className="text-(color:--color-text-secondary)"> · {p.type}, {p.city}</span>
                    </span>
                    <Button variant="ghost" size="sm" aria-label={`Remove ${p.name}`}
                      loading={removing === p.placeId} disabled={removing !== null || removingAll || planning !== null}
                      onClick={() => void remove(p)}>
                      Remove
                    </Button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>

        {places.length > 0 && (
          <form onSubmit={submit} className="border-t border-(color:--color-border) px-5 py-4 flex flex-col gap-3"
            aria-label="Plan a trip from your suitcase">
            <div>
              <h3 className="m-0 text-base font-semibold">Plan a trip</h3>
              <p className="m-0 text-sm text-(color:--color-text-secondary)">
                To {destination}, with the places you kept there as must-visits.
              </p>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Input type="date" label="Start" value={startDate} min={today}
                onChange={(e) => setStartDate(e.target.value)} required />
              <Input type="date" label="End" value={endDate} min={startDate}
                onChange={(e) => setEndDate(e.target.value)} required />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Input type="number" label="Budget (USD)" min={1} value={budget}
                onChange={(e) => setBudget(e.target.value)} required />
              <label className="flex flex-col gap-1 text-sm font-medium">
                Pace
                <select className="wp-input" value={pace} onChange={(e) => setPace(e.target.value as GameTripRequest["pace"])}>
                  {PACES.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
                </select>
              </label>
            </div>
            {(formError || planError) && (
              <p role="alert" className="m-0 text-sm text-(color:--color-error)">{formError ?? planError}</p>
            )}
            <Button type="submit" loading={planning !== null}>Plan my trip</Button>
            {planning && <TripCreationProgress stage={planning} />}
          </form>
        )}
      </aside>
    </div>
  );
}

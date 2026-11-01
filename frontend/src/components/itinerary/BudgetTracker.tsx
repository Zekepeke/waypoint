"use client";

import { useEffect, useState } from "react";
import type { BudgetSummary, FlightRouteResponse, FlightRouteResult, HotelOption, HotelSearchResponse } from "@/lib/api";
import HotelDetailsWidget from "./HotelDetailsWidget";

/** A visit as far as cost goes. */
export interface CostedVisit {
  estimatedCostUsd?: number | null;
  costNote?: string | null;
  isMeal?: boolean | null;
}

/** Most a budget can be (the backend's limit too). */
const MAX_BUDGET_USD = 1_000_000;

/**
 * A typed budget in US dollars, or why it can't be one. "$1,500" and "1500.50" are fine; a negative amount or
 * anything that isn't a number is rejected as typed, never cleaned up into a different amount ("-50" is not $50).
 */
export function parseBudgetInput(raw: string): { value: number } | { error: string } {
  const text = raw.trim().replace(/[$,\s]/g, "");
  if (!text) return { error: "Enter a budget." };
  if (/^-\d*\.?\d+$/.test(text)) return { error: "A budget can't be negative." };
  if (!/^\d+(\.\d+)?$/.test(text)) return { error: "Enter the budget as a number, like 1500." };
  const value = Number(text);
  if (value <= 0) return { error: "Enter a budget greater than $0." };
  if (value > MAX_BUDGET_USD) return { error: "A budget can't be more than $1,000,000." };
  return { value };
}

export function formatUsd(usd: number): string {
  return `$${Math.round(usd).toLocaleString("en-US")}`;
}

/** "Free" or "~$15": an estimate, never a quote. Nothing for visits priced before costs were estimated. */
export function CostBadge({ visit, className = "" }: { visit: CostedVisit; className?: string }) {
  if (visit.estimatedCostUsd == null) return null;
  const free = visit.estimatedCostUsd === 0;
  return (
    <span
      title={visit.costNote ?? "Estimated cost for one traveler"}
      className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-semibold border ${
        free ? "border-green-600/30 bg-green-600/10 text-green-700" : "border-border bg-surface text-ink"
      } ${className}`}
    >
      {free ? "Free" : `~${formatUsd(visit.estimatedCostUsd)}`}
    </span>
  );
}

export interface LiveBudget {
  totalUsd: number;
  activitiesUsd: number;
  mealsUsd: number;
  localTransitUsd: number;
  transportUsd: number;
  lodgingUsd: number;
  budgetUsd: number | null;
  remainingUsd: number | null;
  status: BudgetSummary["status"];
}

function isLiveFlight(f?: FlightRouteResult | null): boolean {
  if (!f) return false;
  return Boolean(f.isLive && (f.provider === "ignav" || f.provider === "duffel"));
}

/**
 * The trip's cost as the plan stands now: the visits' own estimates, plus getting there and getting around from
 * the generated summary (those don't change with edits). Mirrors the backend's budget.summarize.
 * Uses the real flight cost when a real flight exists instead of the estimated distance cost.
 * Includes real/benchmark hotel accommodation cost when present.
 */
export function liveBudget(
  summary: BudgetSummary,
  visits: CostedVisit[],
  realFlightCostUsd?: number | null,
  realHotelCostUsd?: number | null
): LiveBudget {
  const activitiesUsd = visits.reduce((sum, v) => sum + (!v.isMeal ? v.estimatedCostUsd ?? 0 : 0), 0);
  const mealsUsd = visits.reduce((sum, v) => sum + (v.isMeal ? v.estimatedCostUsd ?? 0 : 0), 0);
  const transportUsd =
    realFlightCostUsd != null && realFlightCostUsd > 0 ? realFlightCostUsd : summary.transport.usd;
  const lodgingUsd = realHotelCostUsd != null && realHotelCostUsd > 0 ? realHotelCostUsd : 0;
  const totalUsd = transportUsd + activitiesUsd + mealsUsd + summary.localTransitUsd + lodgingUsd;
  const budgetUsd = summary.budgetUsd ?? null;
  return {
    totalUsd,
    activitiesUsd,
    mealsUsd,
    localTransitUsd: summary.localTransitUsd,
    transportUsd,
    lodgingUsd,
    budgetUsd,
    remainingUsd: budgetUsd == null ? null : budgetUsd - totalUsd,
    status: budgetUsd == null ? "no_budget" : totalUsd <= budgetUsd ? "within" : "over",
  };
}

function transportLabel(summary: BudgetSummary): string {
  const { kind, origin, destination } = summary.transport;
  const route = origin && destination ? ` (${origin} → ${destination})` : "";
  if (kind === "flight") return `Flight${route}`;
  if (kind === "ground") return `Train, bus or car${route}`;
  if (kind === "fuel") return "Fuel";
  return "Getting there";
}

/** What to tell the traveler about the plan as it stands. The server's message holds until they edit the plan. */
function statusMessage(summary: BudgetSummary, live: LiveBudget): string {
  if (Math.abs(live.totalUsd - summary.totalUsd) < 1 && live.lodgingUsd === 0) return summary.message;
  if (live.budgetUsd == null) {
    return live.lodgingUsd > 0
      ? `This plan comes to about ${formatUsd(live.totalUsd)} for one traveler, including lodging.`
      : `This plan comes to about ${formatUsd(live.totalUsd)} for one traveler, not counting hotels.`;
  }
  if (live.status === "within") {
    return `About ${formatUsd(live.totalUsd)} of your ${formatUsd(live.budgetUsd)} budget, ${formatUsd(
      live.budgetUsd - live.totalUsd
    )} to spare.${live.lodgingUsd > 0 ? " Includes lodging." : " Hotels aren't in this estimate yet."}`;
  }
  return `Your changes bring the plan to about ${formatUsd(live.totalUsd)}, ${formatUsd(
    live.totalUsd - live.budgetUsd
  )} over your ${formatUsd(live.budgetUsd)} budget. Swap a few paid stops for free ones to bring it back down.`;
}

export interface BudgetTrackerProps {
  summary: BudgetSummary;
  visits: CostedVisit[];
  /** Save a new budget and re-plan; omitted for travelers who can't edit the trip. */
  onChangeBudget?: (budgetUsd: number) => Promise<void>;
  /** Re-planning replaces the traveler's own edits, so they're warned when there are any. */
  hasEdits?: boolean;
  /** Optional trip ID to load live flight details into the budget widget. */
  tripId?: string | null;
  /** Directly provided flight route result if already fetched. */
  flight?: FlightRouteResult | null;
  /** Full flight route response from trip document if already stored. */
  flightResponse?: FlightRouteResponse | null;
  /** Departure city name. */
  originCity?: string | null;
  /** Destination city name. */
  destinationCity?: string | null;
  /** Departure date (YYYY-MM-DD). */
  startDate?: string | null;
  /** Return date (YYYY-MM-DD). */
  endDate?: string | null;
  /** Preferred airline. */
  preferredAirline?: string | null;
  /** Callback when user selects another flight option. */
  onFlightSelect?: (selected: FlightRouteResult) => void;
  /** Directly provided hotel option if already fetched. */
  hotel?: HotelOption | null;
  /** Full hotel search response from trip document if already stored. */
  hotelResponse?: HotelSearchResponse | null;
  /** Callback when user selects another hotel option. */
  onHotelSelect?: (selected: HotelOption) => void;
}

export default function BudgetTracker({
  summary,
  visits,
  onChangeBudget,
  hasEdits = false,
  tripId,
  flight,
  flightResponse,
  originCity,
  destinationCity,
  startDate,
  endDate,
  preferredAirline,
  onFlightSelect,
  hotel,
  hotelResponse,
  onHotelSelect,
}: BudgetTrackerProps) {
  const [open, setOpen] = useState(true);
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    if (draft == null || !onChangeBudget) return;
    const parsed = parseBudgetInput(draft);
    if ("error" in parsed) {
      setError(parsed.error);
      return;
    }
    const value = parsed.value;
    setSaving(true);
    setError(null);
    try {
      await onChangeBudget(value);
      setDraft(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't change the budget. Please try again.");
    } finally {
      setSaving(false);
    }
  }

  const initialFlight =
    flight && isLiveFlight(flight)
      ? flight
      : flightResponse?.flight && isLiveFlight(flightResponse.flight)
      ? flightResponse.flight
      : null;
  const [activeFlight, setActiveFlight] = useState<FlightRouteResult | null>(initialFlight);

  useEffect(() => {
    if (flight && isLiveFlight(flight)) {
      setActiveFlight(flight);
    } else if (flightResponse?.flight && isLiveFlight(flightResponse.flight)) {
      setActiveFlight(flightResponse.flight);
    } else if (flightResponse && !flightResponse.hasFlight) {
      setActiveFlight(null);
    }
  }, [flight, flightResponse]);

  const [activeHotel, setActiveHotel] = useState<HotelOption | null>(hotel ?? hotelResponse?.hotel ?? null);

  useEffect(() => {
    if (hotel) {
      setActiveHotel(hotel);
    } else if (hotelResponse?.hotel) {
      setActiveHotel(hotelResponse.hotel);
    }
  }, [hotel, hotelResponse]);

  const realFlightPrice =
    activeFlight && activeFlight.priceUsd != null && activeFlight.priceUsd > 0
      ? activeFlight.priceUsd
      : null;

  const realHotelPrice =
    activeHotel && activeHotel.totalPriceUsd != null && activeHotel.totalPriceUsd > 0
      ? activeHotel.totalPriceUsd
      : null;

  const live = liveBudget(summary, visits, realFlightPrice, realHotelPrice);
  const over = live.status === "over";
  const share = live.budgetUsd ? Math.min(1, live.totalUsd / live.budgetUsd) : 0;

  const rows: { label: string; usd: number; note?: string }[] = [
    {
      label: transportLabel(summary),
      usd: live.transportUsd,
      note:
        realFlightPrice != null
          ? `${activeFlight?.airline ? `${activeFlight.airline} ` : ""}real flight fare`
          : summary.transport.note,
    },
  ];

  if (live.lodgingUsd > 0 || activeHotel || hotelResponse?.hasHotels || destinationCity) {
    rows.push({
      label: "Lodging",
      usd: live.lodgingUsd,
      note: activeHotel ? `${activeHotel.name} (${activeHotel.tier})` : "Hotel accommodations",
    });
  }

  rows.push(
    { label: "Food", usd: live.mealsUsd },
    { label: "Tickets & activities", usd: live.activitiesUsd }
  );
  if (live.localTransitUsd > 0) rows.push({ label: "Getting around", usd: live.localTransitUsd });

  return (
    <section className="rounded-xl border border-border bg-surface/40 p-3" aria-label="Trip budget">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-2 bg-transparent border-0 p-0 cursor-pointer text-left"
        aria-expanded={open}
      >
        <span className="min-w-0">
          <span className="block font-display text-sm font-bold text-ink">
            {live.budgetUsd != null ? "Trip budget" : "Estimated cost"}
          </span>
          <span className={`block text-[11px] mt-0.5 ${over ? "text-red-600 font-semibold" : "text-muted"}`}>
            {live.budgetUsd != null
              ? `${formatUsd(live.totalUsd)} of ${formatUsd(live.budgetUsd)}${over ? " (over budget)" : ""}`
              : `About ${formatUsd(live.totalUsd)} per traveler`}
          </span>
        </span>
        <span className="text-xs font-semibold text-amber shrink-0">{open ? "Hide" : "Show"}</span>
      </button>

      {live.budgetUsd != null && (
        <div
          className="mt-2.5 h-2 w-full rounded-full bg-border/60 overflow-hidden"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={Math.round(live.budgetUsd)}
          aria-valuenow={Math.round(live.totalUsd)}
          aria-label="Share of budget planned"
        >
          <div
            className={`h-full rounded-full ${over ? "bg-red-500" : share > 0.9 ? "bg-amber" : "bg-green-600"}`}
            style={{ width: `${Math.max(2, share * 100)}%` }}
          />
        </div>
      )}

      {open && (
        <div className="mt-3 space-y-2">
          <dl className="space-y-1.5">
            {rows.map((row) => (
              <div key={row.label} className="space-y-1.5">
                <div className="flex items-baseline justify-between gap-3 text-xs">
                  <dt className="text-muted min-w-0">
                    <span className="text-ink">{row.label}</span>
                    {row.note && <span className="block text-[10px] leading-snug">{row.note}</span>}
                  </dt>
                  <dd className="font-semibold text-ink tabular-nums shrink-0">{formatUsd(row.usd)}</dd>
                </div>

                {row.label === "Lodging" && (
                  <div className="pt-1 pb-1">
                    <HotelDetailsWidget
                      tripId={tripId}
                      hotel={activeHotel ?? hotel ?? hotelResponse?.hotel}
                      hotelResponse={hotelResponse}
                      destinationCity={destinationCity ?? summary.transport.destination}
                      checkInDate={startDate}
                      checkOutDate={endDate}
                      defaultExpanded={true}
                      canEdit={Boolean(onChangeBudget)}
                      onHotelSelect={(selected) => {
                        setActiveHotel(selected);
                        onHotelSelect?.(selected);
                      }}
                    />
                  </div>
                )}
              </div>
            ))}
            <div className="flex items-baseline justify-between gap-3 text-xs border-t border-border pt-1.5">
              <dt className="font-semibold text-ink">Total</dt>
              <dd className="font-bold text-ink tabular-nums">{formatUsd(live.totalUsd)}</dd>
            </div>
          </dl>
          <p className={`text-[11px] leading-snug ${over ? "text-red-600" : "text-muted"}`}>
            {statusMessage(summary, live)}
          </p>
          <p className="text-[10px] text-muted leading-snug">
            Estimates for one traveler from typical local prices.{" "}
            {live.lodgingUsd === 0 && "Hotels aren't in this estimate yet. "}
            The budget is a limit: when the plan fits under it, nothing changes.
          </p>
          {onChangeBudget &&
            (draft == null ? (
              <button
                type="button"
                onClick={() => setDraft(String(Math.round(live.budgetUsd ?? summary.cheapestPlanUsd ?? live.totalUsd)))}
                className="text-xs font-semibold text-amber bg-transparent border-0 p-0 cursor-pointer hover:underline"
              >
                {live.budgetUsd != null ? "Change budget" : "Set a budget"}
              </button>
            ) : (
              <form
                className="space-y-1.5"
                onSubmit={(event) => {
                  event.preventDefault();
                  void submit();
                }}
              >
                <div className="flex items-center gap-2">
                  <div className="relative flex-1">
                    <span className="absolute inset-y-0 left-0 pl-2 flex items-center text-muted text-xs">$</span>
                    <input
                      type="text"
                      inputMode="decimal"
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                      aria-label="New budget in US dollars"
                      className="w-full rounded-md border border-border bg-panel pl-5 pr-2 py-1 text-xs text-ink focus:outline-none focus:border-amber"
                      disabled={saving}
                      autoFocus
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={saving}
                    className="rounded-md bg-amber px-2.5 py-1 text-xs font-semibold text-white border-0 cursor-pointer disabled:opacity-60"
                  >
                    {saving ? "Replanning…" : "Save & replan"}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setDraft(null);
                      setError(null);
                    }}
                    disabled={saving}
                    className="text-xs text-muted bg-transparent border-0 p-0 cursor-pointer"
                  >
                    Cancel
                  </button>
                </div>
                {hasEdits && (
                  <p className="text-[10px] text-muted leading-snug">
                    Replanning replaces the changes you made to the itinerary by hand.
                  </p>
                )}
                {error && <p className="text-[11px] text-red-600">{error}</p>}
              </form>
            ))}
        </div>
      )}
    </section>
  );
}

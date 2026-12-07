"use client";

import React, { useMemo, useState, type ReactNode } from "react";

import Icon from "@/components/Icon";
import { formatFlightTime } from "@/components/itinerary/FlightDetailsWidget";
import type { FlightRouteResponse, FlightRouteResult, SideTripFlights, SideTripLeg } from "@/lib/api";
import type { BookedFlightRow } from "@/lib/bookings";
import type { FlightLegView, SideLegMatch } from "@/lib/flightLegs";
import { hiddenDayLabel } from "@/lib/hiddenDates";

/**
 * The trip's flights as they sit in the itinerary (the planner's left pane): the flight there above the first day,
 * each flight between destinations between the days it connects, and the flight home after the last day. Each is a
 * row that opens in place to its details, its options to swap to, and where to book it.
 */

/**
 * When the traveler prefers airlines and the flight shown isn't on one: another option is (swap to it), or none found
 * is (this is the best there is, and the others can still be looked at). From each flight's own `preferred` mark, so
 * it follows a swap made on this page.
 */
export function PreferredAirlineNotice({
  flight,
  options,
  onSwap,
}: {
  flight: FlightRouteResult;
  options: readonly FlightRouteResult[];
  onSwap?: () => void;
}) {
  if (flight.preferred == null || flight.preferred) return null;
  const better = options.find((o) => o.preferred);
  return (
    <div
      role="status"
      className="mb-2.5 flex items-start justify-between gap-2 rounded-lg border border-border bg-surface px-2.5 py-2 text-[11px] text-ink"
    >
      <span>
        {better
          ? `${flight.airline} isn't one of your preferred airlines. A ${better.airline} flight is available.`
          : `No flights on your preferred airlines were found for this route, so this is on ${flight.airline}.`}
      </span>
      {onSwap && (
        <button
          type="button"
          onClick={onSwap}
          className="shrink-0 rounded-md border border-border bg-panel px-2 py-0.5 font-semibold text-ink hover:bg-surface cursor-pointer"
        >
          {better ? "Swap" : "See options"}
        </button>
      )}
    </div>
  );
}

function FlightSummary({
  flight,
  startDate,
  onSwap,
  options = [],
  confirmationNumber,
  onRemove,
}: {
  flight: FlightRouteResult;
  startDate?: string | null;
  onSwap?: () => void;
  /** The other flights the traveler could swap to, for the preferred-airline notice. */
  options?: readonly FlightRouteResult[];
  /** A booked flight's confirmation number, for its members. */
  confirmationNumber?: string | null;
  /** Remove a booked flight (owners and editors); unset otherwise. */
  onRemove?: () => void;
}) {
  // A flight the traveler booked (an imported confirmation): nothing to swap to or book, and no fare read.
  const booked = flight.provider === "booking";
  const firstSeg = flight.segments?.[0];
  const lastSeg = flight.segments?.[flight.segments.length - 1] ?? firstSeg;
  const depTimeText = formatFlightTime(firstSeg?.departingAt);
  const arrTimeText = formatFlightTime(lastSeg?.arrivingAt);
  const bookingUrl =
    flight.bookingUrl && flight.bookingUrl.startsWith("http")
      ? flight.bookingUrl
      : `https://www.google.com/travel/flights?q=Flights%20to%20${encodeURIComponent(
          flight.destinationAirport.iata
        )}%20from%20${encodeURIComponent(flight.originAirport.iata)}${startDate ? `%20on%20${startDate}` : ""}`;
  return (
    <>
                      {!booked && <PreferredAirlineNotice flight={flight} options={options} onSwap={onSwap} />}
                      {/* Airport-to-Airport Basic Timings & Route */}
                      <div className="flex items-center justify-between gap-3">
                        <div className="min-w-0 flex-1">
                          <span className="block text-base font-extrabold text-ink font-mono tracking-tight">
                            {flight.originAirport.iata}
                          </span>
                          <span className="block text-[11px] font-medium text-muted truncate mt-0.5">
                            {flight.originAirport.cityName || flight.originAirport.name}
                          </span>
                          {depTimeText && (
                            <span className="block text-xs font-bold text-ink mt-1">
                              {depTimeText}
                            </span>
                          )}
                        </div>

                        <div className="flex-1 flex flex-col items-center px-1">
                          <span className="text-[10px] font-semibold text-muted tracking-tight mb-1">
                            {flight.durationText || "Flight"}
                          </span>
                          <div className="w-full flex items-center">
                            <div className="h-0.5 w-full bg-border relative flex items-center justify-center">
                              <div className="w-1.5 h-1.5 rounded-full bg-amber absolute -left-0.5" />
                              <svg className="w-3.5 h-3.5 text-amber transform rotate-90" viewBox="0 0 24 24" fill="currentColor">
                                <path d="M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
                              </svg>
                              <div className="w-1.5 h-1.5 rounded-full bg-amber absolute -right-0.5" />
                            </div>
                          </div>
                          {flight.stops === 0 ? (
                            <span className="text-[9px] font-semibold text-(--color-success) bg-(--color-success-subtle) px-1.5 py-0.2 rounded mt-1 border border-(--color-success)/20">
                              Nonstop
                            </span>
                          ) : (
                            <span className="text-[9px] font-semibold text-amber bg-amber/10 px-1.5 py-0.2 rounded mt-1 border border-amber/20">
                              {flight.stops} {flight.stops === 1 ? "stop" : "stops"}
                            </span>
                          )}
                        </div>

                        <div className="min-w-0 flex-1 text-right">
                          <span className="block text-base font-extrabold text-ink font-mono tracking-tight">
                            {flight.destinationAirport.iata}
                          </span>
                          <span className="block text-[11px] font-medium text-muted truncate mt-0.5">
                            {flight.destinationAirport.cityName || flight.destinationAirport.name}
                          </span>
                          {arrTimeText && (
                            <span className="block text-xs font-bold text-ink mt-1">
                              {arrTimeText}
                            </span>
                          )}
                        </div>
                      </div>

                      {booked ? (
                        <div className="pt-2.5 border-t border-border/50 flex items-center justify-between gap-2">
                          <span className="wp-tag wp-tag--solid">Booked</span>
                          {confirmationNumber && (
                            <span className="text-[11px] text-muted">
                              Confirmation{" "}
                              <span className="font-mono font-bold text-ink select-all">{confirmationNumber}</span>
                            </span>
                          )}
                          {onRemove && <RemoveBookingButton label={`${flight.airline} ${flight.flightNumber}`.trim()} onClick={onRemove} />}
                        </div>
                      ) : (
                      /* Bottom row: Price, Swap, and Book */
                      <div className="pt-2.5 border-t border-border/50 flex items-center justify-between gap-2">
                        <div>
                          <span className="text-sm font-extrabold text-ink font-mono">
                            {flight.estimated
                              ? flight.priceFormatted || (flight.priceUsd ? `$${Math.round(flight.priceUsd)}` : "-")
                              : optionPrice(flight)}
                          </span>
                          <span className="block text-[9px] text-muted">
                            {flight.estimated ? "Estimated price per traveler, not a fare" : "per traveler"}
                          </span>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          {onSwap && (
                          <button
                            type="button"
                            onClick={onSwap}
                            className="px-2.5 py-1.5 rounded-lg text-xs font-semibold text-black bg-amber/10 hover:bg-amber/20 border border-amber/30 dark:bg-amber/15 dark:border-amber/40 transition-all cursor-pointer inline-flex items-center gap-1 shadow-xs"
                            title="Show available flights to swap"
                          >
                            <svg className="w-3.5 h-3.5 text-black" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" d="M8 7h12m0 0l-4-4m4 4l-4 4m0 6H4m0 0l4 4m-4-4l4-4" />
                            </svg>
                            <span className="text-black">Swap Flight</span>
                          </button>
                          )}

                          <a
                            href={bookingUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber hover:bg-(--color-accent-hover) text-white shadow-xs transition-colors cursor-pointer no-underline"
                          >
                            <span>Book</span>
                            <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                              <path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6M15 3h6v6M10 14L21 3" strokeLinecap="round" strokeLinejoin="round" />
                            </svg>
                          </a>
                        </div>
                      </div>
                      )}
    </>
  );
}

/** Takes an imported flight off the trip (its stop with it; what it made way for comes back). */
function RemoveBookingButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="px-2 py-1 rounded-md text-[11px] font-semibold text-muted hover:text-black hover:bg-surface border border-border/60 transition-colors cursor-pointer"
      aria-label={`Remove booking ${label}`}
      title="Remove this booking"
    >
      Remove
    </button>
  );
}

function sameFlight(a: FlightRouteResult, b: FlightRouteResult): boolean {
  if (a.id && b.id) return a.id === b.id;
  return a.airline === b.airline && a.flightNumber === b.flightNumber && a.priceUsd === b.priceUsd;
}

function legDate(iso: string): string {
  const hidden = hiddenDayLabel(iso);
  if (hidden) return hidden;
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

const city = (name: string): string => name.split(",")[0].trim();

function priceText(flight: FlightRouteResult): string | null {
  const amount = flight.priceFormatted || (flight.priceUsd ? `$${Math.round(flight.priceUsd)}` : null);
  return amount && flight.estimated ? `Est. ${amount}` : amount;
}

/** A flight's price as an option shows it: its fare, "Est." before an estimate, or "Live Price" when unpriced. */
function optionPrice(flight: FlightRouteResult): string {
  return priceText(flight) ?? "Live Price";
}

/** One flight in the itinerary: a row (route, when, price) that opens in place to what's below it. */
function FlightRow({
  open,
  onToggle,
  title,
  detail,
  price,
  booked = false,
  ariaLabel,
  children,
}: {
  open: boolean;
  onToggle: () => void;
  title: string;
  detail?: string | null;
  price?: string | null;
  booked?: boolean;
  ariaLabel: string;
  children: ReactNode;
}) {
  return (
    <div
      className={`rounded-(--radius-md) border bg-surface overflow-hidden transition-colors ${
        open ? "border-amber ring-1 ring-amber/30" : "border-(--color-border-strong) hover:border-amber"
      }`}
    >
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-label={ariaLabel}
        className="w-full flex items-center gap-3 px-3.5 py-3 text-left cursor-pointer"
      >
        <span className="w-8 h-8 shrink-0 rounded-full bg-amber/10 border border-amber/20 flex items-center justify-center text-ink">
          <Icon name="plane" size={15} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block font-display text-base font-semibold tracking-tight text-ink truncate">
            {title}
            {booked && <span className="font-semibold text-muted"> · Booked</span>}
            {price && <span className="font-mono font-bold"> · {price}</span>}
          </span>
          {detail && <span className="block text-[11px] font-medium text-muted truncate mt-0.5">{detail}</span>}
        </span>
        <svg
          className={`w-4 h-4 shrink-0 text-muted transform transition-transform ${open ? "rotate-180" : ""}`}
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          aria-hidden="true"
        >
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
        </svg>
      </button>
      {open && <div className="border-t border-border/60">{children}</div>}
    </div>
  );
}

/** An additional destination's flight: the one picked (or found), with the others to swap to. */
function SideLegFlight({
  leg,
  pick,
  onPick,
}: {
  leg: SideTripLeg;
  pick?: FlightRouteResult;
  onPick: (legIndex: number, flight: FlightRouteResult) => void;
}) {
  const [swappingLeg, setSwappingLeg] = useState<number | null>(null);
  const legPicks: Record<number, FlightRouteResult> = pick ? { [leg.index]: pick } : {};
  const pickLeg = onPick;
  const shown = legPicks[leg.index] ?? leg.flight ?? null;
  const options = leg.options ?? [];
  if (swappingLeg === leg.index) {
    return (
      <div className="space-y-2">
        <button
          type="button"
          onClick={() => setSwappingLeg(null)}
          className="text-[11px] font-semibold text-ink underline cursor-pointer"
        >
          Back
        </button>
        {options.length > 0 ? (
          options.map((opt, idx) => {
            const selected = shown ? sameFlight(opt, shown) : false;
            const stopsText = opt.stops === 0 ? "Nonstop" : `${opt.stops} stop${opt.stops > 1 ? "s" : ""}`;
            return (
              <button
                type="button"
                key={opt.id || `${opt.airline}-${opt.flightNumber}-${idx}`}
                onClick={() => {
                  pickLeg(leg.index, opt);
                  setSwappingLeg(null);
                }}
                className={`flex w-full items-center justify-between gap-3 rounded-lg border p-2 text-left cursor-pointer ${
                  selected ? "border-amber bg-amber/5" : "border-border/80 bg-surface/80 hover:border-amber/60"
                }`}
              >
                <span className="min-w-0">
                  <span className="block truncate font-bold text-ink">
                    {opt.airline}{opt.flightNumber ? ` ${opt.flightNumber}` : ""}
                    {selected ? " · Selected" : ""}
                    {opt.preferred ? " · Preferred airline" : ""}
                  </span>
                  <span className="block text-[11px] text-muted">
                    {opt.originAirport.iata} → {opt.destinationAirport.iata} · {opt.durationText} · {stopsText}
                  </span>
                </span>
                <span className="shrink-0 font-mono font-extrabold text-ink">
                  {optionPrice(opt)}
                </span>
              </button>
            );
          })
        ) : (
          <p className="text-muted">No other flights available for this leg.</p>
        )}
      </div>
    );
  }
  if (!shown) return <p className="font-medium text-amber-800 dark:text-amber-300">No flight found</p>;
  return (
    <>
      <p className="mb-2 text-xs font-bold text-ink">
        {shown.airline}
        {shown.flightNumber ? ` ${shown.flightNumber}` : ""}
      </p>
      <FlightSummary
        flight={shown}
        startDate={leg.departDate}
        onSwap={options.length > 1 ? () => setSwappingLeg(leg.index) : undefined}
        options={options}
      />
    </>
  );
}

export interface MainFlightCardProps {
  tripType?: string | null;
  startCityName?: string | null;
  destinationCityName?: string | null;
  startDate?: string | null;
  selectedFlight?: FlightRouteResult | null;
  flightResponse?: FlightRouteResponse | null;
  /** The trip's flight's confirmation number, when it's one the traveler booked (members only). */
  bookedFlightConfirmation?: string | null;
  /** Every flight the traveler imported (lib/bookings.bookedFlights), listed under the main one. */
  bookedFlights?: readonly BookedFlightRow[];
  /** Remove an imported booking by its pinned item's id (owners and editors); unset hides the buttons. */
  onRemoveBooking?: (itemId: string, title: string) => void;
  /** Pick the trip's flight (owners and editors). Unset, the card only shows the flight it has: no searching for one,
   * and nothing at all when there is none (someone who can only look at the trip). */
  onFlightSelect?: (selected: FlightRouteResult) => void;
  /** Search the providers again for the trip's flight and save what's found (owners and editors). Unset, "Search
   * flight options" only lists the options the trip already has. */
  onSearchFlights?: () => Promise<FlightRouteResponse>;
  /** The additional destinations' legs that have no place of their own among the days (driven, or not matched). */
  sideTripFlights?: SideTripFlights | null;
  sideLegs?: readonly SideTripLeg[];
  sideLegPicks?: Record<number, FlightRouteResult>;
  onSideLegPick?: (legIndex: number, flight: FlightRouteResult) => void;
}

/** The flight there (from home to the trip), above the first day. Nothing when the trip has no flight to show. */
export function MainFlightCard({
  tripType,
  startCityName,
  destinationCityName,
  startDate,
  selectedFlight,
  flightResponse,
  bookedFlightConfirmation,
  bookedFlights = [],
  onRemoveBooking,
  onFlightSelect,
  sideTripFlights,
  sideLegs = [],
  sideLegPicks = {},
  onSideLegPick,
  onSearchFlights,
}: MainFlightCardProps) {
  const [open, setOpen] = useState(false);
  // A search run from the card: running, or what it ended with when it found no flight (or failed).
  const [searching, setSearching] = useState(false);
  const [searchNote, setSearchNote] = useState<string | null>(null);
  const searchFlights = async () => {
    if (!onSearchFlights) {
      setIsSwappingFlight(true);
      return;
    }
    setSearching(true);
    setSearchNote(null);
    try {
      const res = await onSearchFlights();
      if (!res.hasFlight) setSearchNote("No flights were found for this route.");
    } catch (err) {
      setSearchNote(err instanceof Error && err.message ? err.message : "The flight search didn't go through. Try again.");
    } finally {
      setSearching(false);
    }
  };
  const [isSwappingFlight, setIsSwappingFlight] = useState(false);
  const [ownLegPicks, setOwnLegPicks] = useState<Record<number, FlightRouteResult>>({});
  const legPicks = onSideLegPick ? sideLegPicks : ownLegPicks;
  const pickLeg = (legIndex: number, flight: FlightRouteResult) => {
    if (onSideLegPick) onSideLegPick(legIndex, flight);
    else setOwnLegPicks((prev) => ({ ...prev, [legIndex]: flight }));
  };

  const activeFlight: FlightRouteResult | null = selectedFlight ?? flightResponse?.flight ?? null;

  const flightOptions: FlightRouteResult[] = useMemo(() => {
    const list: FlightRouteResult[] = [];
    const seen = new Set<string>();
    const addOption = (opt?: FlightRouteResult | null) => {
      if (!opt) return;
      const orig = opt.originAirport?.iata || "";
      const dest = opt.destinationAirport?.iata || "";
      const num = (opt.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
      const routeKey = orig && dest && num ? `${orig}_${dest}_${num}` : num;
      const flightId = (opt.id || routeKey).trim().toUpperCase();
      const key = flightId || `${opt.airline}::${opt.flightNumber}`;
      if (!seen.has(key)) {
        seen.add(key);
        list.push(opt);
      }
    };
    addOption(activeFlight);
    flightResponse?.options?.forEach(addOption);
    flightResponse?.additionalSuggestions?.forEach(addOption);
    return list;
  }, [flightResponse, activeFlight]);

  // Imported flights other than the trip's own (that one is the card's main flight): a way back, one mid-trip.
  const otherBookedFlights = bookedFlights.filter((f) => !f.isTripFlight);
  const tripBookedFlight = bookedFlights.find((f) => f.isTripFlight);

  const canPick = Boolean(onFlightSelect);
  const shows = Boolean(
    activeFlight ||
    bookedFlights.length > 0 ||
    sideLegs.length > 0 ||
    (canPick && (flightResponse?.hasFlight || tripType === "destination" || (startCityName && destinationCityName)))
  );
  if (!shows) return null;

  const title = activeFlight
    ? `${activeFlight.originAirport.iata} → ${activeFlight.destinationAirport.iata}`
    : startCityName && destinationCityName
    ? `${city(startCityName)} → ${city(destinationCityName)}`
    : "Flight";
  const when = startDate ? legDate(startDate.slice(0, 10)) : null;
  const detail = ["Getting there", activeFlight?.airline, when].filter(Boolean).join(" · ");

  return (
    <FlightRow
      open={open}
      onToggle={() => {
        setOpen((prev) => !prev);
        setIsSwappingFlight(false);
      }}
      title={title}
      detail={detail}
      price={activeFlight ? priceText(activeFlight) : null}
      booked={activeFlight?.provider === "booking"}
      ariaLabel={open ? "Close flight details" : "Open flight details"}
    >
      {isSwappingFlight && (
        <div className="px-3 pt-3 flex items-center gap-2">
          <button
            type="button"
            onClick={() => setIsSwappingFlight(false)}
            className="inline-flex items-center gap-1 px-2 py-1 -ml-1 rounded-md text-xs font-semibold text-ink hover:bg-amber/10 transition-colors cursor-pointer"
            title="Back to selected flight"
          >
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
              <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
            </svg>
            Back
          </button>
          <span className="font-bold text-xs text-ink">Select Flight</span>
        </div>
      )}
      {!isSwappingFlight && activeFlight && (
        <div className="px-3.5 pt-3 flex items-center gap-2 text-xs">
          <span className="font-bold text-ink truncate">{activeFlight.airline}</span>
          {activeFlight.flightNumber && (
            <span className="px-1.5 py-0.5 rounded bg-amber/10 text-ink border border-amber/20 text-[10px] font-bold font-mono">
              {activeFlight.flightNumber}
            </span>
          )}
        </div>
      )}
          {/* Body: Flight Options List (when swapping) or Selected Flight Summary (default) */}
          {isSwappingFlight ? (
            <div className="p-3 max-h-[360px] overflow-y-auto space-y-2 text-xs">
              {flightOptions.length > 0 ? (
                flightOptions.map((opt, idx) => {
                  const optId = (opt.id || opt.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
                  const activeId = (activeFlight?.id || activeFlight?.flightNumber || "").trim().replace(/\s+/g, "").toUpperCase();
                  const isSelected = Boolean(activeFlight && (
                    (optId && activeId && optId === activeId) ||
                    (opt.flightNumber && opt.flightNumber === activeFlight.flightNumber && opt.airline === activeFlight.airline) ||
                    (opt.priceUsd === activeFlight.priceUsd && opt.airline === activeFlight.airline && opt.durationText === activeFlight.durationText)
                  ));
                  const optFirstSeg = opt.segments?.[0];
                  const optLastSeg = opt.segments?.[opt.segments.length - 1] ?? optFirstSeg;
                  const optDepTime = formatFlightTime(optFirstSeg?.departingAt);
                  const optArrTime = formatFlightTime(optLastSeg?.arrivingAt);
                  const stopsText = opt.stops === 0 ? "Nonstop" : `${opt.stops} stop${opt.stops > 1 ? "s" : ""}`;

                  return (
                    <div
                      key={opt.id || `${opt.airline}-${opt.flightNumber || idx}-${idx}`}
                      onClick={() => {
                        onFlightSelect?.(opt);
                        setIsSwappingFlight(false);
                      }}
                      className={`p-3 rounded-xl border transition-all cursor-pointer flex items-center justify-between gap-3 ${
                        isSelected
                          ? "border-amber bg-amber/5 ring-1 ring-amber/50"
                          : "border-border/80 bg-surface/80 hover:border-amber/60 hover:bg-surface"
                      }`}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-ink truncate">{opt.airline}</span>
                          {opt.flightNumber && (
                            <span className="px-1.5 py-0.5 rounded bg-amber/10 text-black border border-amber/20 text-[10px] font-mono font-bold">
                              {opt.flightNumber}
                            </span>
                          )}
                          {isSelected && (
                            <span className="px-1.5 py-0.5 rounded bg-amber/20 text-amber-800 dark:text-amber-300 font-bold text-[10px]">
                              Selected
                            </span>
                          )}
                          {opt.preferred && (
                            <span className="px-1.5 py-0.5 rounded bg-(--color-success-subtle) text-(--color-success) border border-(--color-success)/20 font-bold text-[10px]">
                              Preferred airline
                            </span>
                          )}
                        </div>
                        <div className="flex items-center flex-wrap gap-x-2 gap-y-0.5 text-[11px] text-muted mt-1">
                          <span className="font-mono font-medium text-ink">
                            {opt.originAirport.iata} → {opt.destinationAirport.iata}
                          </span>
                          {optDepTime && optArrTime && (
                            <>
                              <span>·</span>
                              <span>{optDepTime} - {optArrTime}</span>
                            </>
                          )}
                          <span>·</span>
                          <span>{opt.durationText}</span>
                          <span>·</span>
                          <span>{stopsText}</span>
                        </div>
                      </div>

                      <div className="text-right shrink-0">
                        <span className="block font-extrabold text-ink font-mono text-sm">
                          {optionPrice(opt)}
                        </span>
                        <button
                          type="button"
                          className={`mt-1 px-2.5 py-1 rounded-md text-[11px] font-semibold transition-all ${
                            isSelected
                              ? "bg-amber text-white shadow-xs"
                              : "bg-surface border border-border text-ink hover:border-amber hover:text-amber"
                          }`}
                        >
                          {isSelected ? "Current" : "Select"}
                        </button>
                      </div>
                    </div>
                  );
                })
              ) : (
                <div className="py-6 text-center text-muted">
                  <p className="text-xs">No additional flights available for this route.</p>
                </div>
              )}
            </div>
          ) : (
            <div className="p-3.5 space-y-3 text-xs">
              {activeFlight ? (
                <FlightSummary
                  flight={activeFlight}
                  startDate={startDate}
                  onSwap={canPick ? () => setIsSwappingFlight(true) : undefined}
                  options={flightOptions}
                  confirmationNumber={bookedFlightConfirmation}
                  onRemove={
                    onRemoveBooking && tripBookedFlight && activeFlight.id === `booking-${tripBookedFlight.id}`
                      ? () => onRemoveBooking(tripBookedFlight.id, tripBookedFlight.title)
                      : undefined
                  }
                />
              ) : (
                <div className="py-2 text-center text-muted">
                  <p className="text-xs">No live flight selected for this route.</p>
                  {canPick && (
                    <button
                      type="button"
                      onClick={() => void searchFlights()}
                      disabled={searching}
                      aria-busy={searching}
                      className="mt-2 px-3 py-1 text-xs font-semibold text-black bg-amber/10 hover:bg-amber/20 rounded-lg border border-amber/30 cursor-pointer inline-flex items-center gap-1 disabled:cursor-wait disabled:opacity-70"
                    >
                      <span className="text-black">{searching ? "Searching flights…" : "Search flight options"}</span>
                    </button>
                  )}
                  {searchNote && (
                    <p role="status" className="mt-2 text-[11px] text-muted">
                      {searchNote}
                    </p>
                  )}
                </div>
              )}
            </div>
          )}

          {/* The traveler's own flights that aren't the main one above */}
          {!isSwappingFlight && otherBookedFlights.length > 0 && (
            <div className="px-3.5 pb-3.5 text-xs" aria-label="Your booked flights">
              <p className="mb-1.5 border-t border-border/50 pt-2.5 text-[10px] font-semibold uppercase tracking-wide text-muted">
                Your booked flights
              </p>
              <ul className="space-y-1.5">
                {otherBookedFlights.map((f) => (
                  <li key={f.id} className="rounded-lg border border-border/70 bg-surface/70 px-2.5 py-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-bold text-ink">{f.route}</span>
                      <span className="wp-tag wp-tag--solid">Booked</span>
                    </div>
                    <div className="mt-0.5 flex flex-wrap gap-x-2 text-[11px] text-muted">
                      <span>{f.date}</span>
                      <span>·</span>
                      <span>{f.times}</span>
                      {f.flight && (
                        <>
                          <span>·</span>
                          <span>{f.flight}</span>
                        </>
                      )}
                    </div>
                    {(f.confirmationNumber || onRemoveBooking) && (
                      <div className="mt-0.5 flex items-center justify-between gap-2 text-[11px] text-muted">
                        <span>
                          {f.confirmationNumber && (
                            <>
                              Confirmation{" "}
                              <span className="font-mono font-bold text-ink select-all">{f.confirmationNumber}</span>
                            </>
                          )}
                        </span>
                        {onRemoveBooking && (
                          <RemoveBookingButton label={f.flight ?? f.route} onClick={() => onRemoveBooking(f.id, f.title)} />
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}

      {/* The additional destinations' legs that aren't placed among the days (driven ones, with the road note) */}
      {!isSwappingFlight && sideLegs.length > 0 && (
        <div className="px-3.5 pb-3.5 text-xs" aria-label="Flights for each leg of the trip">
          <p className="mb-1.5 border-t border-border/50 pt-2.5 text-[10px] font-semibold uppercase tracking-wide text-muted">
            {sideTripFlights?.mode === "road" ? "Additional destinations by road" : "Additional destination flights"}
          </p>
          {sideTripFlights?.mode === "road" && sideTripFlights.note && (
            <p className="mb-2 rounded-md bg-amber/10 px-2 py-1.5 font-medium text-amber-800 dark:text-amber-300">
              {sideTripFlights.note}
            </p>
          )}
          <ul className="space-y-3">
            {sideLegs.map((leg) => (
              <li key={leg.index} className="rounded-xl border border-border/60 bg-surface/50 p-3">
                <p className="mb-2 flex items-center justify-between gap-2 text-[11px] font-semibold text-muted">
                  <span className="truncate">
                    {city(leg.origin)} → {city(leg.destination)}
                  </span>
                  <span className="shrink-0 font-normal">
                    {leg.kind === "round_trip" ? "Round trip" : "One way"} · {legDate(leg.departDate)}
                    {leg.kind === "round_trip" && leg.returnDate ? ` – ${legDate(leg.returnDate)}` : ""}
                  </span>
                </p>
                <SideLegFlight leg={leg} pick={legPicks[leg.index]} onPick={pickLeg} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </FlightRow>
  );
}

export interface LegFlightCardProps {
  leg: FlightLegView;
  /** The additional-destination flight that flies this leg (or flies it back, on a round trip), when found. */
  match?: SideLegMatch | null;
  pick?: FlightRouteResult;
  onPick: (legIndex: number, flight: FlightRouteResult) => void;
  /** The trip's own flight, whose round-trip fare the flight home is on. */
  homeFlight?: FlightRouteResult | null;
  /** This leg's path is the one highlighted on the map. */
  active?: boolean;
  onShowOnMap?: () => void;
}

/** A flight between destinations (between the days it connects) or the flight home (after the last day). */
export function LegFlightCard({ leg, match, pick, onPick, homeFlight, active = false, onShowOnMap }: LegFlightCardProps) {
  const [open, setOpen] = useState(false);
  const side = match?.leg ?? null;
  const shown = side && !match?.reversed ? pick ?? side.flight ?? null : null;
  const date = side ? (match?.reversed ? side.returnDate : side.departDate) : null;
  const detail = [
    leg.kind === "back" ? "Flight home" : "Flight",
    shown?.airline,
    date ? legDate(date) : null,
  ].filter(Boolean).join(" · ");

  let body: ReactNode;
  if (leg.kind === "back") {
    body = homeFlight ? (
      <p className="text-muted">
        On your round-trip <span className="font-semibold text-ink">{homeFlight.airline}</span> fare, back from{" "}
        {homeFlight.destinationAirport.iata} to {homeFlight.originAirport.iata}.
      </p>
    ) : (
      <p className="text-muted">No flight has been found for the way home yet.</p>
    );
  } else if (side && match?.reversed) {
    const fare = pick ?? side.flight;
    body = (
      <p className="text-muted">
        The way back on the round-trip{fare ? <> <span className="font-semibold text-ink">{fare.airline}</span></> : ""} fare
        to {city(side.destination)}{side.returnDate ? `, ${legDate(side.returnDate)}` : ""}.
      </p>
    );
  } else if (side) {
    body = <SideLegFlight leg={side} pick={pick} onPick={onPick} />;
  } else {
    body = <p className="text-muted">No flight has been found for this leg yet.</p>;
  }

  return (
    <FlightRow
      open={open}
      onToggle={() => setOpen((prev) => !prev)}
      title={`${city(leg.from)} → ${city(leg.to)}`}
      detail={detail}
      price={shown ? priceText(shown) : null}
      ariaLabel={`${open ? "Close" : "Open"} ${leg.label}`}
    >
      <div className="p-3.5 space-y-3 text-xs">
        {body}
        {onShowOnMap && (
          <button
            type="button"
            onClick={onShowOnMap}
            aria-pressed={active}
            className={`rounded-md border px-2.5 py-1 text-[11px] font-semibold transition-colors cursor-pointer ${
              active ? "border-amber bg-amber/10 text-ink" : "border-border text-muted hover:border-amber hover:text-ink"
            }`}
          >
            {active ? "Shown on the map" : "Show on the map"}
          </button>
        )}
      </div>
    </FlightRow>
  );
}

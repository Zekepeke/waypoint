"use client";

import dynamic from "next/dynamic";
import { Fragment, useEffect, useMemo, useState } from "react";

import { formatUsd } from "@/components/itinerary/BudgetTracker";
import type { TripLocation } from "@/components/planning/types";
import FullTripMap from "@/components/preview/FullTripMap";
import AddActivityPhoto from "@/components/trip/AddActivityPhoto";
import DirectionsMenu from "@/components/trip/DirectionsMenu";
import MapPlaceCard from "@/components/trip/MapPlaceCard";
import TravelIcon from "@/components/trip/TravelIcon";
import WriteAboutButton from "@/components/trip/WriteAboutButton";
import type { AlbumPhoto, JournalEntry, PlanActivityWeather, PlanDayWeather, TripPlanResponse, TripResponse, TripRouteResult } from "@/lib/api";
import { buildTripLogistics, type CalendarLogisticsItem } from "@/lib/calendarLogistics";
import { plannedTravelMinutes, travelBetween, travelText } from "@/lib/stopTravel";
import { adaptPlanToTripLocations } from "@/lib/tripAdapter";
import { entriesForLocation, photosForLocation } from "@/lib/albumPhoto";

// The planner's map (Mapbox GL), loaded with the page's Plan tab.
const TripMap = dynamic(() => import("@/components/TripMap"), {
  ssr: false,
  loading: () => <div className="h-full w-full bg-(--color-surface-muted)" aria-hidden="true" />,
});

export interface TripCompanionProps {
  trip: TripResponse;
  plan: TripPlanResponse;
  route?: TripRouteResult | null;
  /** The traveler's date and time now (tests pass a fixed one). */
  now?: Date;
  /** The trip's uploaded album photos to preview on pins and cards. */
  photos?: AlbumPhoto[];
  /** Journal entries to show as notebook paper pages on pins and cards. */
  journal?: JournalEntry[];
  /** Open a photo full-size. */
  onOpenPhoto?: (photo: AlbumPhoto) => void;
  /** Open a journal entry in full notebook spread. */
  onOpenJournal?: (entry: JournalEntry) => void;
  /** A photo of an activity added to the album from its card (the page's Photos tab shows it). */
  onPhotoAdded?: (photo: AlbumPhoto) => void;
  /** Told the day being looked at (first today's, or the first day): what the page adds photos and entries to. */
  onDayChange?: (day: number) => void;
  /** Write a journal entry about an activity, from its card on the map. */
  onWriteAbout?: (place: TripLocation) => void;
  /** An ended trip: shown as it was, with nothing to add to it (no photos or entries from its cards). */
  readOnly?: boolean;
}

const pad = (n: number) => String(n).padStart(2, "0");
const isoDay = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const minutes = (time?: string | null) => {
  const [h, m] = (time ?? "").split(":").map(Number);
  return Number.isFinite(h) ? h * 60 + (m || 0) : null;
};

function clock(time?: string | null): string {
  const t = minutes(time);
  if (t == null) return "";
  const h = Math.floor(t / 60);
  return `${((h + 11) % 12) + 1}:${pad(t % 60)} ${h >= 12 ? "PM" : "AM"}`;
}

/** The day's date for its chip: "Mon, Jun 1". */
function dayDate(startDate: string, day: number): string {
  const date = new Date(`${startDate.slice(0, 10)}T00:00:00`);
  date.setDate(date.getDate() + day - 1);
  return date.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

/**
 * A finished trip, to use while on it: its days as a calendar (today first, while it's on), each day's schedule,
 * what's on now and next, directions to each stop (in the maps app the traveler picks: DirectionsMenu), and the day on
 * a map: a pin's place in a card when it's picked, where the traveler is when they ask, and the whole map larger in a
 * pop-up (the trip preview's).
 */
export default function TripCompanion({
  trip, plan, route, now: fixedNow, photos, journal, onOpenPhoto, onOpenJournal, onPhotoAdded, onDayChange, onWriteAbout, readOnly = false,
}: TripCompanionProps) {
  const { locations, days } = useMemo(() => adaptPlanToTripLocations(plan, trip), [plan, trip]);
  const [now, setNow] = useState(() => fixedNow ?? new Date());
  useEffect(() => {
    if (fixedNow) return;
    const timer = window.setInterval(() => setNow(new Date()), 60_000); // now/next move on with the clock
    return () => window.clearInterval(timer);
  }, [fixedNow]);

  // Today's day of the trip while it's on (its days as dated); none before or after it.
  const today = useMemo(() => {
    const at = isoDay(now);
    const index = days.findIndex((d) => d.planDate?.slice(0, 10) === at);
    return index >= 0 ? days[index].dayNumber : null;
  }, [days, now]);
  // Opens on today when the trip is on (its dates match today's), else on its first day.
  const [day, setDay] = useState<number>(() => today ?? days[0]?.dayNumber ?? 1);
  useEffect(() => {
    onDayChange?.(day);
  }, [day, onDayChange]);
  const [picked, setPicked] = useState<string | null>(null);
  // Where the traveler is shows on the map from the start (the browser asks them once); "Hide where I am" stops it.
  const [locating, setLocating] = useState(() => typeof navigator !== "undefined" && navigator.geolocation != null);
  // Turned on by the traveler themselves (not just on by default): only then is a failure worth saying.
  const [asked, setAsked] = useState(false);
  const [me, setMe] = useState<{ lat: number; lng: number; accuracy: number } | null>(null);
  const [locationError, setLocationError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);

  // Where the traveler is, while it's shown: watched, and stopped when they turn it off or leave.
  useEffect(() => {
    const geo = locating ? navigator.geolocation : null;
    if (!geo) return;
    const watch = geo.watchPosition(
      (p) => setMe({ lat: p.coords.latitude, lng: p.coords.longitude, accuracy: p.coords.accuracy }),
      () => {
        // On by default and refused (or unavailable): quietly off, the button there to try again.
        if (asked) setLocationError("Your location couldn't be found. Check that this site may use it.");
        setLocating(false);
      },
      { enableHighAccuracy: true, maximumAge: 15_000 },
    );
    return () => geo.clearWatch(watch);
  }, [locating, asked]);

  const stops = useMemo(
    () => locations.filter((l) => l.dayNumber === day)
      .sort((a, b) => (minutes(a.startTime) ?? 0) - (minutes(b.startTime) ?? 0)),
    [locations, day],
  );
  const current = days.find((d) => d.dayNumber === day);

  // The trip's flights, long drives and nights (with the hotels picked while planning), by date: the calendar's.
  const logistics = useMemo(() => buildTripLogistics({
    dates: (plan.days ?? []).map((d) => d.date?.slice(0, 10)).filter(Boolean),
    tripType: trip.tripType,
    homeFlight: trip.flightRoute?.hasFlight ? trip.flightRoute.flight ?? null : null,
    originName: trip.startingCity,
    destinationName: trip.primaryDestination ?? trip.destinationSummary,
    sideTripFlights: trip.sideTripFlights ?? null,
    planDays: plan.days,
    hotelsEnabled: trip.preferences?.suggestHotels !== false,
    stays: trip.stayHotels ?? null,
    hotelOptions: trip.hotelOptions ?? null,
  }), [plan, trip]);
  const dayLogistics = logistics.get(current?.planDate?.slice(0, 10) ?? "") ?? [];
  const morning = dayLogistics.filter((i) => i.when === "start");
  const evening = dayLogistics.filter((i) => i.when === "end");
  const planned = useMemo(() => plannedTravelMinutes(plan), [plan]);

  // On today's schedule: what's on now (started, not yet over) and what's next.
  const nowMin = now.getHours() * 60 + now.getMinutes();
  const onNow = day === today
    ? stops.find((s) => (minutes(s.startTime) ?? 1e9) <= nowMin && nowMin < (minutes(s.endTime) ?? -1)) ?? null
    : null;
  const next = day === today ? stops.find((s) => (minutes(s.startTime) ?? -1) > nowMin) ?? null : null;
  const selected = locations.find((l) => l.id === picked) ?? null;

  return (
    <div className="wp-companion">
      {/* The trip's days, as a calendar strip: today marked while the trip is on */}
      <div className="wp-companion-days" role="tablist" aria-label="Days of the trip">
        {days.map((d) => (
          <button
            key={d.dayNumber}
            type="button"
            role="tab"
            aria-selected={day === d.dayNumber}
            className="wp-companion-day"
            onClick={() => {
              setDay(d.dayNumber);
              setPicked(null);
            }}
          >
            <span className="wp-companion-day-number">{d.dayNumber === today ? "Today" : `Day ${d.dayNumber}`}</span>
            <span className="wp-companion-day-date">{dayDate(trip.startDate, d.dayNumber)}</span>
          </button>
        ))}
      </div>

      <div className="wp-companion-body">
        <section className="wp-companion-schedule" aria-label={`Day ${day} schedule`}>
          {(onNow || next) && (
            <div className="wp-companion-now" role="status">
              {onNow && (
                <p><span className="wp-companion-now-label">Now</span> {onNow.name}
                  {onNow.endTime && <span className="wp-companion-muted"> · until {clock(onNow.endTime)}</span>}</p>
              )}
              {next && (
                <p><span className="wp-companion-now-label">Next</span> {next.name}
                  <span className="wp-companion-muted"> · {clock(next.startTime)}</span>
                  <DirectionsMenu place={next} />
                </p>
              )}
            </div>
          )}

          <h3 className="wp-companion-title">
            {current?.dayTitle || `Day ${day}`}
          </h3>
          <DayWeather weather={plan.days?.find((d) => d.date?.slice(0, 10) === current?.planDate?.slice(0, 10))?.weather}
            nowHour={day === today ? now.getHours() : null} />
          {morning.length > 0 && <TravelRows items={morning} label="Before the day's plans" />}
          {stops.length === 0 ? (
            dayLogistics.length === 0 && <p className="wp-body-sm wp-companion-muted">
              {current?.kind === "departure" ? "Heading home today." : current?.kind === "transit" ? "A day on the road." : "Nothing planned: a free day."}
            </p>
          ) : (
            <ol className="wp-companion-stops">
              {stops.map((s, i) => {
                const live = onNow?.id === s.id;
                const leg = i > 0 ? travelBetween(stops[i - 1], s, planned) : null;
                return (
                  <Fragment key={s.id}>
                  {leg && (
                    <li className="wp-companion-leg" aria-label={`${travelText(leg)} to ${s.name}`}>
                      <TravelIcon kind={leg.mode} />{travelText(leg)}
                    </li>
                  )}
                  <li className="wp-companion-stop" data-now={live || undefined} data-picked={picked === s.id || undefined}>
                    <button type="button" className="wp-companion-stop-main" onClick={() => setPicked(s.id)}
                      aria-label={`Show ${s.name} on the map`}>
                      <span className="wp-companion-time">
                        {clock(s.startTime)}
                        <StopWeather weather={s.weather} />
                      </span>
                      <span className="min-w-0">
                        <span className="wp-companion-stop-name">{s.name}</span>
                        <span className="wp-companion-muted wp-companion-stop-meta">
                          {[s.category?.replace(/_/g, " "),
                            s.endTime ? `until ${clock(s.endTime)}` : null,
                            s.estimatedCostUsd != null ? (s.estimatedCostUsd > 0 ? formatUsd(s.estimatedCostUsd) : "Free") : null,
                          ].filter(Boolean).join(" · ")}
                        </span>
                        {s.address && <span className="wp-companion-muted wp-companion-stop-meta">{s.address}</span>}
                      </span>
                    </button>
                    <DirectionsMenu place={s} />
                  </li>
                  </Fragment>
                );
              })}
            </ol>
          )}
          {evening.length > 0 && <TravelRows items={evening} label="After the day's plans" />}
        </section>

        <section className="wp-companion-map" aria-label={`Map of day ${day}`}>
          <div className="wp-companion-map-canvas">
            <TripMap
              locations={locations}
              selectedLocation={selected}
              onSelectLocation={(l) => setPicked(l.id)}
              selectedDay={day}
              tripId={trip.id}
              albumPhotos={photos}
              journalEntries={journal}
              onOpenPhoto={onOpenPhoto}
              onOpenJournal={onOpenJournal}
              tripType={trip.tripType}
              routePoints={route?.points ?? null}
              routeDistance={route?.distanceText}
              routeDuration={route?.durationText}
              startCityName={trip.startingCity}
              destinationCityName={trip.primaryDestination}
              selfPosition={me}
            />
            {/* A picked pin's (or stop's) place, over the map */}
            {selected && (
              <MapPlaceCard
                place={selected}
                tripId={trip.id}
                photos={photosForLocation(photos, selected)}
                journalEntries={entriesForLocation(journal, selected)}
                onOpenPhoto={onOpenPhoto}
                onOpenJournal={onOpenJournal}
                onClose={() => setPicked(null)}
                actions={<DirectionsMenu place={selected} />}
                photoAction={readOnly ? undefined : (
                  <>
                    <AddActivityPhoto key={selected.id} tripId={trip.id} place={selected} onAdded={onPhotoAdded} />
                    {onWriteAbout && <WriteAboutButton place={selected} onWrite={onWriteAbout} />}
                  </>
                )} />
            )}
          </div>
          <div className="wp-companion-map-bar">
            <button type="button" className="wp-companion-locate" aria-pressed={locating}
              onClick={() => {
                setLocationError(null);
                if (locating) {
                  setLocating(false);
                  setMe(null);
                } else if (navigator.geolocation == null) {
                  setLocationError("This browser can't share where you are.");
                } else {
                  setAsked(true);
                  setLocating(true);
                }
              }}>
              {locating ? "Hide where I am" : "Show where I am"}
            </button>
            {locationError && <span className="wp-caption" role="alert" style={{ color: "var(--color-error)" }}>{locationError}</span>}
            {/* The whole map larger, in the trip preview's pop-up, on this day */}
            <button type="button" className="wp-companion-expand" onClick={() => setExpanded(true)}
              aria-label="Expand the map">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
                strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
              </svg>
              Expand
            </button>
          </div>
        </section>
      </div>

      {expanded && (
        <FullTripMap trip={trip} plan={plan} route={route} initialDay={day} withDirections
          photos={photos} journal={journal} onOpenPhoto={onOpenPhoto} onOpenJournal={onOpenJournal}
          onPhotoAdded={onPhotoAdded} onClose={() => setExpanded(false)}
          onWriteAbout={onWriteAbout ? (place) => {
            setExpanded(false); // the journal opens over the page, not over the map
            onWriteAbout(place);
          } : undefined} />
      )}
    </div>
  );
}

const KIND_LABEL: Record<CalendarLogisticsItem["kind"], string> = {
  flight: "Flight", drive: "Drive", checkin: "Check in", night: "Overnight", checkout: "Check out",
};

/** A day's flights, drives and hotel nights: before its visits (a morning flight, checking out) or after them. */
function TravelRows({ items, label }: { items: CalendarLogisticsItem[]; label: string }) {
  return (
    <ul className="wp-companion-travel" aria-label={label}>
      {items.map((item) => (
        <li key={item.id} className="wp-companion-travel-item" data-kind={item.kind}>
          <span className="wp-companion-travel-icon"><TravelIcon kind={item.kind} /></span>
          <span className="min-w-0">
            <span className="wp-companion-travel-kind">{KIND_LABEL[item.kind]}</span>
            <span className="wp-companion-stop-name">{item.title}</span>
            <span className="wp-companion-muted wp-companion-travel-meta">
              {[item.time ? `${clock(item.time)}${item.endTime ? ` – ${clock(item.endTime)}` : ""}` : null,
                item.durationText, item.detail].filter(Boolean).join(" · ")}
            </span>
          </span>
        </li>
      ))}
    </ul>
  );
}

const unitOf = (u?: string | null) => (u === "C" || u?.toLowerCase() === "celsius" ? "C" : "F");
/** The hour of "2026-06-01T09:00" or "09:00". */
const hourOf = (time?: string | null) => {
  const m = time?.match(/(\d{2}):\d{2}/);
  return m ? Number(m[1]) : null;
};
const hourLabel = (h: number) => `${((h + 11) % 12) + 1} ${h >= 12 ? "PM" : "AM"}`;

/**
 * The day's weather: a line for the whole day (what it'll be like, its high and low, the chance of rain, sunrise to
 * sunset), then hour by hour across its waking hours, the hour it is now marked while the day is today.
 */
function DayWeather({ weather, nowHour }: { weather?: PlanDayWeather | null; nowHour: number | null }) {
  if (!weather || (weather.maxTemperature == null && weather.minTemperature == null && !weather.condition)) return null;
  const unit = unitOf(weather.temperatureUnit);
  const deg = (t?: number | null) => (t == null ? null : `${Math.round(t)}°${unit}`);
  const temps = [deg(weather.maxTemperature), deg(weather.minTemperature)].filter(Boolean).join(" / ");
  const sun = (t?: string | null) => clock(t?.match(/\d{2}:\d{2}/)?.[0]);
  const all = (weather.hourlyForecast ?? []).filter((p) => hourOf(p.time) != null);
  // Waking hours (6 AM to 10 PM) when the whole day is there.
  const waking = all.filter((p) => { const h = hourOf(p.time)!; return h >= 6 && h <= 22; });
  const hours = all.length > 12 && waking.length > 0 ? waking : all;
  return (
    <div className="wp-companion-weather-box">
      <p className="wp-companion-weather" aria-label="The day's weather">
        <WeatherIcon condition={weather.condition ?? ""} />
        <span>
          {[weather.condition, temps || null,
            weather.precipitationLikelihood != null ? `${Math.round(weather.precipitationLikelihood)}% chance of rain` : null,
            weather.sunrise && weather.sunset ? `${sun(weather.sunrise)} – ${sun(weather.sunset)} daylight` : null,
          ].filter(Boolean).join(" · ")}
          {weather.isHistoricalAverage && <span className="wp-companion-muted"> (typical for the time of year)</span>}
        </span>
      </p>
      {hours.length > 0 && (
        <ol className="wp-companion-hours" aria-label="Hour by hour">
          {hours.map((p) => {
            const h = hourOf(p.time)!;
            const rain = p.precipitationLikelihood != null ? Math.round(p.precipitationLikelihood) : null;
            return (
              <li key={p.time} className="wp-companion-hour" data-now={h === nowHour || undefined}
                aria-label={[h === nowHour ? "Now" : hourLabel(h), p.condition, deg(p.temperature),
                  rain ? `${rain}% rain` : null].filter(Boolean).join(", ")}>
                <span className="wp-companion-hour-time">{h === nowHour ? "Now" : hourLabel(h)}</span>
                <WeatherIcon condition={p.condition ?? ""} />
                <span className="wp-companion-hour-temp">{p.temperature != null ? `${Math.round(p.temperature)}°` : "–"}</span>
                <span className="wp-companion-hour-rain">{rain != null && rain > 0 ? `${rain}%` : "\u00a0"}</span>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

/** An activity's weather when it's on: its icon and temperature, and the chance of rain when it's worth knowing. */
function StopWeather({ weather }: { weather?: PlanActivityWeather | null }) {
  if (!weather || weather.temperature == null) return null;
  const rain = weather.precipitationLikelihood != null ? Math.round(weather.precipitationLikelihood) : null;
  const text = `${Math.round(weather.temperature)}°${unitOf(weather.temperatureUnit)}`;
  return (
    <span className="wp-companion-stop-weather"
      aria-label={[`${weather.condition ?? "Weather"}, ${text}`, rain != null && rain >= 30 ? `${rain}% chance of rain` : null]
        .filter(Boolean).join(", ")}>
      <WeatherIcon condition={weather.condition ?? ""} />
      {text}
      {rain != null && rain >= 30 && <span className="wp-companion-stop-rain">{rain}%</span>}
    </span>
  );
}

/** A simple line icon for the weather: sun, cloud, rain or snow. */
function WeatherIcon({ condition }: { condition: string }) {
  const c = condition.toLowerCase();
  const path = /snow/.test(c)
    ? "M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9"
    : /rain|drizzle|shower|storm|thunder/.test(c)
    ? "M7 15a4 4 0 1 1 1-7.9A5 5 0 0 1 18 9a3 3 0 0 1 0 6zM9 18l-1 3M13 18l-1 3M17 18l-1 3"
    : /cloud|overcast|fog/.test(c)
    ? "M7 18a4 4 0 1 1 1-7.9A5 5 0 0 1 18 12a3 3 0 0 1 0 6z"
    : "M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10zM12 1v2M12 21v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M1 12h2M21 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4";
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="flex-none">
      <path d={path} />
    </svg>
  );
}

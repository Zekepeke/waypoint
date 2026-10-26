"use client";

import Image from "next/image";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import {
  BEATS,
  BEAT_MS,
  MAP,
  PLACES,
  STEP_SHOWCASE,
  STEP_START,
  dayStops,
  distanceKm,
  fitView,
  legPath,
  lerpView,
  project,
  stepBeats,
  tourState,
  walkMinutes,
  type DemoPlace,
  type DemoStop,
  type LonLat,
  type MapSize,
  type MapView,
  type PlaceId,
  type TourState,
} from "@/components/landing/plannerDemo";

const STEPS = [
  { title: "Every stop on the map", body: "Day 2 of the Lisbon trip: four stops around Belém, in order, with the walk between each." },
  { title: "Tap a stop for details", body: "Opening hours, the forecast for that morning, and how far it is to the next stop." },
  { title: "Swap what doesn't fit", body: "Padrão dos Descobrimentos instead of Belém Tower cuts the walking, so the afternoon moves up." },
  { title: "Ask the assistant", body: "It has read your plan, so it can suggest dinner close to where the day ends." },
];

const CREW = ["AM", "JK", "LT", "RS"];
const DAYS = ["Alfama", "Belém", "Sintra", "Baixa", "Riverside"];

/** Walking saved by the swap, under the same street allowance as `walkMinutes`. */
const SWAP_SAVES_KM = (
  (distanceKm(PLACES.pasteis, PLACES.tower) + distanceKm(PLACES.tower, PLACES.maat) -
    distanceKm(PLACES.pasteis, PLACES.padrao) - distanceKm(PLACES.padrao, PLACES.maat)) * 1.3
).toFixed(1);

const icon = (d: string, size = 12) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={d} />
  </svg>
);
const SUN = icon("M12 8a4 4 0 1 0 0 8a4 4 0 1 0 0-8M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4");
const CLOCK = icon("M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 7v5l3 3", 11);
const CLOSE = icon("M6 6l12 12M18 6L6 18", 14);
const PLAY = icon("M7 5l12 7-12 7z", 14);
const PAUSE = icon("M8 5v14M16 5v14", 14);

/**
 * Where the demo cursor goes on each beat while the tour plays: what it looks at as the beat starts, and what
 * it clicks just before the beat hands over to the next (the click is what causes that next state).
 */
const CURSOR: { look?: string; click?: string }[] = [
  { look: "pin-jeronimos" },
  { look: "pin-pasteis" },
  { look: "pin-tower" },
  { look: "pin-maat", click: "tile-jeronimos" },
  { look: "detail", click: "tile-tower" },
  { look: "swap", click: "swap" },
  { look: "tile-padrao", click: "assistant" },
  { look: "chat" },
  { look: "add", click: "add" },
  { look: "pin-lxfactory" },
];
/** How long the cursor takes to glide to a target, and when it clicks before the beat ends, in ms. */
const CURSOR_GLIDE = 650;
const CURSOR_CLICK_LEAD = 220;

const POINTER = (
  <svg width="22" height="26" viewBox="0 0 22 26" aria-hidden="true" focusable="false">
    <path d="M2 2 L2 21 L7.2 16.4 L10.6 24 L14 22.5 L10.7 15 L18 15 Z" />
  </svg>
);

const ll = (p: DemoPlace): LonLat => [p.lon, p.lat];
const BELEM_VIEW_POINTS = [PLACES.jeronimos, PLACES.pasteis, PLACES.tower, PLACES.padrao, PLACES.maat].map(ll);
const WIDE_VIEW_POINTS = [...BELEM_VIEW_POINTS, ll(PLACES.lxfactory)];

const easeInOut = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** The map half of the mock: the Belém riverfront drawn from real coordinates, with the day's route. */
function DemoMap({ state, stops, onPick }: { state: TourState; stops: DemoStop[]; onPick: (id: PlaceId) => void }) {
  const boxRef = useRef<HTMLDivElement>(null);
  const uid = useId().replace(/:/g, "");
  const [size, setSize] = useState<MapSize | null>(null);
  const [view, setView] = useState<MapView | null>(null);
  const viewRef = useRef<MapView | null>(null);

  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    const measure = () => {
      const { width: w, height: h } = box.getBoundingClientRect();
      const narrow = w < 420;
      setSize({ w, h, pad: narrow ? [36, 30, 44, 30] : [64, 56, 72, 56] });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);

  // Glide between the Belém view and the wider one that takes in LX Factory. The detail card and the
  // assistant cover the bottom of the map, so the camera keeps the pins above whichever is open.
  useEffect(() => {
    if (!size) return;
    const card = boxRef.current?.parentElement?.querySelector<HTMLElement>(".lp-detail, .lp-assist");
    // With a card open, every pixel above it goes to the pins.
    const [top, right, bottom, left] = card ? (size.w < 420 ? [16, 24, 12, 24] : [32, 44, 20, 44]) : size.pad;
    const overlay = card ? Math.min(card.offsetHeight, size.h * 0.6) : 0;
    // Once LX Factory is on the plan the map takes it in, unless the reader is looking at a stop in Belém.
    const wide = state.added && (!state.selected || state.selected === "lxfactory");
    const target = fitView(wide ? WIDE_VIEW_POINTS : BELEM_VIEW_POINTS, { ...size, pad: [top, right, bottom + overlay, left] });
    const from = viewRef.current;
    if (!from || reduceMotion()) {
      viewRef.current = target;
      setView(target);
      return;
    }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / 900);
      const v = lerpView(from, target, easeInOut(t));
      viewRef.current = v;
      setView(v);
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [state.added, state.selected, state.chat, size]);

  if (!size || !view) return <div className="lp-map" ref={boxRef} />;

  const p = (pt: LonLat) => project(pt, view, size);
  const line = (pts: LonLat[]) => pts.map((pt, i) => `${i ? "L" : "M"}${p(pt)[0].toFixed(1)} ${p(pt)[1].toFixed(1)}`).join(" ");
  const visible = stops.slice(0, state.added ? stops.length : state.shown);
  const pins = visible.map((s) => p(ll(s.place)));
  const tagus = p([-9.2, 38.6895]);
  const belem = p([-9.2125, 38.7004]);
  const padrao = p(ll(PLACES.padrao));
  const bridgeLabel = p(MAP.bridgeLabel);

  return (
    <div className="lp-map" ref={boxRef}>
      <svg className="lp-map-svg" width={size.w} height={size.h} viewBox={`0 0 ${size.w} ${size.h}`} aria-hidden="true" focusable="false">
        {MAP.parks.map((park, i) => (
          <path key={i} className="lp-map-park" d={`${line(park)} Z`} />
        ))}
        <path className="lp-map-river" d={`${line(MAP.river)} Z`} />
        {MAP.streets.map((s, i) => (
          <path key={i} className="lp-map-street" d={line(s)} />
        ))}
        {MAP.roads.map((s, i) => (
          <path key={i} className="lp-map-road" d={line(s)} />
        ))}
        {/* Drawn like the roads, so over the water it reads as the bridge the assistant mentions. */}
        <path className="lp-map-road lp-map-bridge" d={line(MAP.bridge)} />
        <text className="lp-map-label lp-map-label--small" x={bridgeLabel[0] - 10} y={bridgeLabel[1]} textAnchor="end">
          25 de Abril Bridge
        </text>
        <text className="lp-map-label" x={tagus[0]} y={tagus[1]}>
          Tagus
        </text>
        <text className="lp-map-label" x={belem[0]} y={belem[1]}>
          Belém
        </text>

        {pins.slice(1).map((b, i) => {
          const key = `${visible[i].place.id}-${visible[i + 1].place.id}`;
          const d = legPath(pins[i], b);
          return (
            <g key={key}>
              <mask id={`${uid}-${key}`} maskUnits="userSpaceOnUse" x="0" y="0" width={size.w} height={size.h}>
                <path className="lp-leg-mask" d={d} pathLength={1} />
              </mask>
              <path className="lp-leg" d={d} mask={`url(#${uid}-${key})`} />
            </g>
          );
        })}
      </svg>

      {visible.map((s, i) => (
        <button
          key={s.place.id}
          type="button"
          className="wp-marker lp-pin"
          aria-label={`Stop ${i + 1}: ${s.place.name}`}
          data-cursor={`pin-${s.place.id}`}
          aria-pressed={state.selected === s.place.id}
          style={{ left: pins[i][0], top: pins[i][1] }}
          onClick={() => onPick(s.place.id as PlaceId)}
        >
          {i + 1}
        </button>
      ))}
      {state.swapOpen && (
        <span className="wp-marker wp-marker--suggested lp-pin" style={{ left: padrao[0], top: padrao[1] }} aria-hidden="true">
          3
        </span>
      )}
    </div>
  );
}

interface TileProps {
  stop: DemoStop;
  index: number;
  state: TourState;
  onPick: (id: PlaceId) => void;
  onSwap: () => void;
}

function StopTile({ stop, index, state, onPick, onSwap }: TileProps) {
  const { place } = stop;
  const swapping = state.swapOpen && place.id === "tower";
  const selected = state.selected === place.id;
  return (
    <li className="lp-tile" data-selected={selected || swapping || undefined} data-stop={place.id}>
      <button type="button" className="lp-tile-main" aria-pressed={selected} data-cursor={`tile-${place.id}`} onClick={() => onPick(place.id as PlaceId)}>
        <span className="lp-tile-head">
          <span className="lp-tile-num">{index + 1}</span>
          <span className="lp-tile-name">{place.name}</span>
        </span>
        <span className="lp-tile-row">
          <span className="lp-tile-photo">
            <Image src={place.photo.src} alt="" fill sizes="7rem" />
          </span>
          <span className="lp-tile-meta">
            <span className="lp-tile-time">
              {CLOCK}
              {stop.time}
            </span>
            <span className="lp-tile-tags">
              <span className="lp-tile-tag">{SUN} 19°</span>
              <span className="lp-tile-tag">{place.kind}</span>
            </span>
          </span>
        </span>
      </button>
      {swapping && (
        <div className="lp-swap">
          <span className="lp-swap-label">Suggested swap</span>
          <div className="lp-swap-row">
            <span className="lp-swap-photo">
              <Image src={PLACES.padrao.photo.src} alt="" fill sizes="3rem" />
            </span>
            <span className="lp-swap-text">
              <span className="lp-tile-name">{PLACES.padrao.name}</span>
              <span className="wp-meta">{SWAP_SAVES_KM} km less walking</span>
            </span>
            <button type="button" className="wp-button wp-button--primary wp-button--sm lp-swap-btn" data-cursor="swap" onClick={onSwap}>
              Swap
            </button>
          </div>
        </div>
      )}
    </li>
  );
}

function DetailCard({ stops, id, onClose }: { stops: DemoStop[]; id: PlaceId; onClose: () => void }) {
  const index = stops.findIndex((s) => s.place.id === id);
  if (index < 0) return null;
  const { place, time } = stops[index];
  const next = stops[index + 1]?.place;
  return (
    <div className="lp-detail" role="group" aria-label={`${place.name} details`} data-cursor="detail">
      <div className="lp-detail-photo">
        <Image src={place.photo.src} alt={place.photo.alt} fill sizes="20rem" />
        <span className="lp-detail-badge">
          Stop {index + 1} · {time.split(" ")[0]}
        </span>
        <button type="button" className="lp-detail-close" aria-label="Close details" onClick={onClose}>
          {CLOSE}
        </button>
      </div>
      <div className="lp-detail-body">
        <div>
          <div className="lp-detail-name">{place.name}</div>
          <div className="wp-meta">
            {place.kind} · {place.area}
          </div>
        </div>
        <dl className="lp-facts">
          <div>
            <dt>Wikipedia</dt>
            <dd>{place.about}</dd>
          </div>
          <div>
            <dt>Hours</dt>
            <dd>{place.hours}</dd>
          </div>
          <div>
            <dt>Forecast</dt>
            <dd>19° and sunny</dd>
          </div>
          <div>
            <dt>Next</dt>
            <dd>{next ? `${next.name}, ${walkMinutes(place, next)} min walk` : "Last stop of the day"}</dd>
          </div>
        </dl>
      </div>
    </div>
  );
}

function Assistant({ state, onAdd }: { state: TourState; onAdd: () => void }) {
  const place = PLACES.lxfactory;
  return (
    <div className="lp-assist" aria-live="polite" data-cursor="chat">
      <div className="lp-assist-head">
        <span className="lp-assist-dot" />
        Trip assistant
      </div>
      <div className="wp-chat lp-assist-chat">
        <div className="wp-bubble wp-bubble--user">Where should we eat tonight?</div>
        {state.chat < 2 ? (
          <div className="wp-bubble lp-typing" aria-label="The assistant is typing">
            <span />
            <span />
            <span />
          </div>
        ) : (
          <>
            <div className="wp-bubble">
              LX Factory is about 10 minutes east on the 15E tram. It&apos;s an old factory complex under the 25 de Abril
              Bridge, full of restaurants.
            </div>
            <div className="lp-assist-place">
              <span className="lp-swap-photo">
                <Image src={place.photo.src} alt="" fill sizes="3rem" />
              </span>
              <span className="lp-swap-text">
                <span className="lp-tile-name">{place.name}</span>
                <span className="wp-meta">
                  {place.kind} · {place.area}
                </span>
              </span>
              <button
                type="button"
                className={`wp-button wp-button--sm lp-swap-btn ${state.added ? "wp-button--secondary" : "wp-button--primary"}`}
                disabled={state.added}
                data-cursor="add"
                onClick={onAdd}
              >
                {state.added ? "Added" : "Add to plan"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/**
 * The trip planner, running on a real Lisbon day. When it comes into view it plays itself through what the
 * planner does (a day mapped stop by stop, a stop's details, a suggested swap, an assistant answer added to
 * the plan), and the reader can take over at any point: pick a step, tap a stop, swap, or add.
 */
export default function PlannerTour() {
  const sectionRef = useRef<HTMLElement>(null);
  const listRef = useRef<HTMLOListElement>(null);
  const appRef = useRef<HTMLDivElement>(null);
  const cursorRef = useRef<HTMLSpanElement>(null);
  // The reader's own pointer is over the planner, so the demo cursor steps aside.
  const [hovering, setHovering] = useState(false);
  // Before it is seen the planner rests on the full day, so a static render is never empty.
  const [beat, setBeat] = useState(3);
  const [playing, setPlaying] = useState(false);
  const [inView, setInView] = useState(false);
  const started = useRef(false);
  // A stop the reader picked, which wins over the tour's own selection until the tour moves on.
  const [pick, setPick] = useState<PlaceId | null | undefined>(undefined);

  const base = tourState(beat);
  const state: TourState = pick === undefined ? base : { ...base, selected: pick, chat: pick ? 0 : base.chat };
  const stops = dayStops(state);
  const listed = stops.slice(0, state.added ? stops.length : state.shown);
  const [stepFirst, stepLast] = stepBeats(base.step);

  // Start the tour from the top the first time it is on screen, and hold it while it is not.
  useEffect(() => {
    const section = sectionRef.current;
    if (!section) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        setInView(entry.isIntersecting);
        if (entry.isIntersecting && !started.current) {
          started.current = true;
          if (!reduceMotion()) {
            setBeat(0);
            setPlaying(true);
          }
        }
      },
      { threshold: 0.45 },
    );
    observer.observe(section);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!playing || !inView) return;
    const timer = window.setTimeout(() => {
      setPick(undefined);
      setBeat((b) => (b + 1) % BEATS);
    }, BEAT_MS[beat]);
    return () => window.clearTimeout(timer);
  }, [playing, inView, beat]);

  // The demo cursor: glide to what the beat is about, then to what it clicks, and click just before it ends.
  const cursorOn = playing && inView && !hovering;
  useEffect(() => {
    const app = appRef.current;
    const cursor = cursorRef.current;
    if (!app || !cursor || !cursorOn || reduceMotion()) return;
    const glide = (target: string | undefined) => {
      const el = target ? app.querySelector<HTMLElement>(`[data-cursor="${target}"]`) : null;
      if (!el) return;
      const a = app.getBoundingClientRect();
      const r = el.getBoundingClientRect();
      // Aim a little up and left of center, where a hand would land on a button or a name.
      const x = r.left - a.left + Math.min(r.width * 0.45, r.width / 2 + 40);
      const y = r.top - a.top + Math.min(r.height * 0.4, r.height / 2 + 30);
      cursor.style.transform = `translate(${x.toFixed(0)}px, ${y.toFixed(0)}px)`;
    };
    const { look, click } = CURSOR[beat] ?? {};
    const ms = BEAT_MS[beat];
    const timers = [window.setTimeout(() => glide(look), 120)];
    if (click) {
      timers.push(window.setTimeout(() => glide(click), Math.max(200, ms - CURSOR_GLIDE - CURSOR_CLICK_LEAD)));
      timers.push(
        window.setTimeout(() => {
          cursor.classList.remove("lp-cursor--click");
          // Restart the ripple animation.
          void cursor.offsetWidth;
          cursor.classList.add("lp-cursor--click");
        }, ms - CURSOR_CLICK_LEAD),
      );
    }
    return () => timers.forEach((id) => window.clearTimeout(id));
  }, [beat, cursorOn]);

  // Keep the stop that just changed in view inside the list.
  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    const focus = state.added ? "lxfactory" : state.swapOpen ? "tower" : state.swapped ? "padrao" : null;
    const el = focus ? list.querySelector<HTMLElement>(`[data-stop="${focus}"]`) : null;
    const top = el ? Math.max(0, el.offsetTop + el.offsetHeight - list.clientHeight + 8) : 0;
    list.scrollTo({ top, behavior: reduceMotion() ? "auto" : "smooth" });
  }, [state.added, state.swapOpen, state.swapped]);

  const goToStep = (step: number) => {
    setPick(undefined);
    if (reduceMotion()) {
      setBeat(STEP_SHOWCASE[step]);
      return;
    }
    setBeat(STEP_START[step]);
    setPlaying(true);
  };
  const togglePlay = () => {
    if (!playing && beat === BEATS - 1) setBeat(0);
    setPick(undefined);
    setPlaying(!playing);
  };
  // Anything the reader does inside the planner takes over from the tour.
  const onPick = (id: PlaceId) => {
    setPlaying(false);
    setPick(state.selected === id ? null : id);
  };
  const onSwap = () => {
    setPlaying(false);
    setPick(undefined);
    setBeat(6);
  };
  const onAsk = () => {
    setPlaying(false);
    setPick(undefined);
    setBeat(8);
  };
  const onAdd = () => {
    setPlaying(false);
    setPick(undefined);
    setBeat(9);
  };

  // How far through the active step the tour is at the start of a beat, for its progress bar.
  const progress = (b: number) => Math.min(1, Math.max(0, (b - stepFirst) / (stepLast - stepFirst + 1)));

  return (
    <section className="lp-tour" id="planner" ref={sectionRef} aria-labelledby="lp-tour-title" data-playing={(playing && inView) || undefined}>
      <div className="lp-tour-copy">
        <div className="lp-head-stack">
          <span className="wp-eyebrow">The planner</span>
          <h2 className="lp-title lp-tour-title" id="lp-tour-title">
            A real day <span className="wp-emphasis">in Lisbon</span>
          </h2>
        </div>
        <ol className="lp-tour-steps">
          {STEPS.map((s, i) => {
            const active = i === base.step;
            return (
              <li key={s.title} className="lp-tour-step" aria-current={active ? "step" : undefined}>
                <button type="button" className="lp-tour-step-btn" aria-label={`Step ${i + 1}: ${s.title}`} onClick={() => goToStep(i)}>
                  <span className="lp-tour-num" aria-hidden="true">
                    {i + 1}
                  </span>
                  <span className="lp-tour-step-title">{s.title}</span>
                </button>
                <div className="lp-tour-step-detail" data-title={s.title}>
                  <p className="wp-body-sm lp-tour-step-body">{s.body}</p>
                  {active && (
                    <span className="lp-tour-bar" aria-hidden="true">
                      <span
                        key={beat}
                        className="lp-tour-bar-fill"
                        style={
                          {
                            "--lp-from": progress(beat),
                            "--lp-to": progress(beat + 1),
                            animationDuration: `${BEAT_MS[beat]}ms`,
                          } as React.CSSProperties
                        }
                      />
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
        <button type="button" className="wp-button wp-button--secondary wp-button--sm lp-tour-play" onClick={togglePlay}>
          {playing ? PAUSE : PLAY}
          {playing ? "Pause tour" : beat === BEATS - 1 ? "Play again" : "Play tour"}
        </button>
      </div>

      <div
        ref={appRef}
        className="lp-app"
        role="region"
        onPointerEnter={(e) => e.pointerType === "mouse" && setHovering(true)}
        onPointerLeave={() => setHovering(false)}
        aria-label="Trip planner demo: day 2 of a five-day Lisbon trip"
        data-overlay={state.selected || state.chat ? "" : undefined}
      >
        <div className="lp-app-bar">
          <div className="lp-app-name">
            <span className="lp-app-title">Five days in Lisbon</span>
            <span className="wp-meta">Nov 4 – 8 · 4 travelers</span>
          </div>
          <span className="lp-app-crew" aria-hidden="true">
            {CREW.map((c) => (
              <span key={c} className="wp-avatar">
                {c}
              </span>
            ))}
          </span>
          <span className="wp-button wp-button--secondary wp-button--sm lp-app-share" aria-hidden="true">
            Share
          </span>
        </div>
        <div className="lp-app-days" aria-hidden="true">
          {DAYS.map((d, i) => (
            <span key={d} className="lp-app-day" data-active={i === 1 || undefined}>
              <span className="lp-app-day-num">Day {i + 1}</span> {d}
            </span>
          ))}
        </div>
        <div className="lp-app-body">
          <div className="lp-app-list">
            <div className="lp-app-list-head">
              <span>
                <span className="lp-app-list-title">Day 2 · Belém</span>
                <span className="wp-meta">Thursday, Nov 5</span>
              </span>
              <span className="lp-tile-tag">{listed.length} stops</span>
            </div>
            <ol className="lp-app-stops" ref={listRef}>
              {listed.map((s, i) => (
                <StopTile key={s.place.id} stop={s} index={i} state={state} onPick={onPick} onSwap={onSwap} />
              ))}
            </ol>
          </div>
          <div className="lp-app-map">
            <DemoMap state={state} stops={stops} onPick={onPick} />
            {state.selected && <DetailCard stops={stops} id={state.selected} onClose={() => onPick(state.selected as PlaceId)} />}
            {!state.selected && state.chat > 0 && <Assistant state={state} onAdd={onAdd} />}
            {state.chat === 0 && (
              <button type="button" className="lp-assist-pill" data-cursor="assistant" onClick={onAsk}>
                <span className="lp-assist-dot" />
                Trip assistant
              </button>
            )}
          </div>
        </div>
        <span className="lp-cursor" ref={cursorRef} data-on={cursorOn || undefined} aria-hidden="true">
          {POINTER}
          <span className="lp-cursor-ripple" />
        </span>
      </div>
    </section>
  );
}

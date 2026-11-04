/**
 * The landing page's landscape: three ridgelines, a dotted route and four stops that stay pinned to the
 * bottom of the viewport for the whole page and change shape as it scrolls (peaks at the hero, rolling
 * hills under the trips, a low coast under the planner, golden hills under group trips, then big peaks
 * again at night). Pure geometry and interpolation; `Landscape.tsx` draws it.
 *
 * Coordinates are in the 1400 x 400 viewBox the hero's original ridges were drawn in, y pointing down.
 */

export const VIEW_W = 1400;
export const VIEW_H = 400;

export type Pt = [number, number];
export type LayerName = "far" | "mid" | "near";
export const LAYERS: LayerName[] = ["far", "mid", "near"];

// The hero's ridges, exactly as first drawn, so the hero frame is unchanged.
const FAR_PEAKS: Pt[] = [
  [0, 262], [90, 228], [170, 246], [262, 196], [338, 222], [420, 170], [512, 214], [590, 188], [676, 232], [760, 178],
  [846, 150], [930, 196], [1012, 172], [1100, 214], [1186, 186], [1270, 224], [1340, 204], [1400, 220],
];
const MID_PEAKS: Pt[] = [
  [0, 300], [110, 268], [214, 292], [318, 248], [404, 276], [498, 236], [600, 280], [700, 252], [792, 290], [880, 246],
  [968, 270], [1060, 232], [1160, 276], [1250, 254], [1330, 284], [1400, 268],
];
// "M0 336 C 120 318, 210 350, 330 328 S 540 300, 660 324 S 880 352, 1000 326 S 1220 300, 1400 330", with S expanded.
const NEAR_CURVE: [Pt, Pt, Pt, Pt][] = [
  [[0, 336], [120, 318], [210, 350], [330, 328]],
  [[330, 328], [450, 306], [540, 300], [660, 324]],
  [[660, 324], [780, 348], [880, 352], [1000, 326]],
  [[1000, 326], [1120, 300], [1220, 300], [1400, 330]],
];
// "M40 380 C 180 352, 250 312, 360 318 S 520 360, 640 340 S 820 290, 940 300 S 1140 340, 1260 290".
const ROUTE_CURVE: [Pt, Pt, Pt, Pt][] = [
  [[40, 380], [180, 352], [250, 312], [360, 318]],
  [[360, 318], [470, 324], [520, 360], [640, 340]],
  [[640, 340], [760, 320], [820, 290], [940, 300]],
  [[940, 300], [1060, 310], [1140, 340], [1260, 290]],
];

/** The four numbered stops sit on the route at these x positions. */
export const STOP_X = [360, 640, 940, 1260];

/** Adds evenly spaced points along each straight segment, so the outline is unchanged but can bend. */
export function upsample(points: Pt[], perSegment: number): Pt[] {
  const out: Pt[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const [x0, y0] = points[i];
    const [x1, y1] = points[i + 1];
    for (let k = 0; k < perSegment; k++) {
      const t = k / perSegment;
      out.push([x0 + (x1 - x0) * t, y0 + (y1 - y0) * t]);
    }
  }
  out.push(points[points.length - 1]);
  return out;
}

function bezier([p0, p1, p2, p3]: [Pt, Pt, Pt, Pt], t: number): Pt {
  const u = 1 - t;
  const a = u * u * u, b = 3 * u * u * t, c = 3 * u * t * t, d = t * t * t;
  return [a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]];
}

/** Samples a chain of cubic segments. Every segment here runs left to right, so x stays increasing. */
export function sampleCurve(segments: [Pt, Pt, Pt, Pt][], perSegment: number): Pt[] {
  const out: Pt[] = [];
  segments.forEach((seg, i) => {
    for (let k = i === 0 ? 0 : 1; k <= perSegment; k++) out.push(bezier(seg, k / perSegment));
  });
  return out;
}

/** Linear lookup of y at x on a polyline whose x values increase. */
export function yAt(xs: number[], ys: number[], x: number): number {
  if (x <= xs[0]) return ys[0];
  for (let i = 1; i < xs.length; i++) {
    if (x <= xs[i]) {
      const t = (x - xs[i - 1]) / (xs[i] - xs[i - 1] || 1);
      return ys[i - 1] + (ys[i] - ys[i - 1]) * t;
    }
  }
  return ys[ys.length - 1];
}

const far = upsample(FAR_PEAKS, 4);
const mid = upsample(MID_PEAKS, 4);
const near = sampleCurve(NEAR_CURVE, 24);
const route = sampleCurve(ROUTE_CURVE, 24);

/** Every shape is sampled at these x positions, so shapes morph by moving y alone. */
export const XS: Record<LayerName | "route", number[]> = {
  far: far.map((p) => p[0]),
  mid: mid.map((p) => p[0]),
  near: near.map((p) => p[0]),
  route: route.map((p) => p[0]),
};

export type ShapeName = "peaks" | "hills" | "coast" | "golden";
export type Profile = Record<LayerName | "route", number[]>;

const PEAKS: Profile = {
  far: far.map((p) => p[1]),
  mid: mid.map((p) => p[1]),
  near: near.map((p) => p[1]),
  route: route.map((p) => p[1]),
};

type Wave = [amp: number, wavelength: number, offset: number, drift: number];
/** A rolling line: a base height plus sine waves that drift sideways as `phase` grows with scroll. */
const rolling = (base: number, waves: Wave[]) => (x: number, phase: number) =>
  waves.reduce((y, [a, w, o, d]) => y + a * Math.sin(x / w + o + phase * d), base);

type Generator = Record<LayerName, (x: number, phase: number) => number>;

const GENERATORS: Record<Exclude<ShapeName, "peaks">, Generator> = {
  hills: {
    far: rolling(214, [[24, 170, 0.4, 0.5], [10, 61, 1.2, 0.9]]),
    mid: rolling(262, [[22, 205, 2.1, 0.8], [7, 77, 0.3, 1.2]]),
    near: rolling(316, [[16, 250, 4.0, 1.2], [5, 96, 1.7, 1.6]]),
  },
  // Distant headlands, a flat band of water with small swells, and low dunes in front.
  coast: {
    far: rolling(232, [[18, 230, 1.0, 0.4], [9, 70, 2.6, 0.7]]),
    mid: rolling(286, [[3, 34, 0, 5.0], [2, 13, 1.1, 7.0]]),
    near: rolling(330, [[12, 300, 3.1, 1.4], [5, 110, 0.8, 1.9]]),
  },
  golden: {
    far: rolling(206, [[30, 190, 2.3, 0.5], [12, 58, 0.6, 0.8]]),
    mid: rolling(258, [[26, 230, 5.0, 0.7], [8, 83, 2.2, 1.1]]),
    near: rolling(312, [[18, 270, 1.3, 1.1], [6, 101, 3.3, 1.5]]),
  },
};

/** The route rides this far above the near ridge on every shape but the hero's. */
const ROUTE_LIFT = 16;

/** The y values of `shape` at scroll phase `phase`. */
export function profile(shape: ShapeName, phase: number): Profile {
  if (shape === "peaks") return PEAKS;
  const gen = GENERATORS[shape];
  return {
    far: XS.far.map((x) => gen.far(x, phase)),
    mid: XS.mid.map((x) => gen.mid(x, phase)),
    near: XS.near.map((x) => gen.near(x, phase)),
    route: XS.route.map((x) => gen.near(x, phase) - ROUTE_LIFT),
  };
}

/**
 * Palette swatches from `theme.css`, resolved to RGB at runtime so no hex lives in the component. The land is
 * an illustration, so it uses the fixed palette rather than the theme's semantic tokens.
 */
export type ColorToken =
  | "--palette-paper"
  | "--palette-sun-100"
  | "--palette-terracotta-100"
  | "--palette-pine-900"
  | "--palette-pine-800"
  | "--palette-pine-700"
  | "--palette-pine-600"
  | "--palette-ink"
  | "--palette-sage"
  | "--palette-sun"
  | "--palette-terracotta";

export interface LandFrame {
  shape: ShapeName;
  /**
   * How much of the viewport height the land fills, measured from the bottom to the far ridge's average
   * crest. `null` is the hero's resting position, where the ridges sit at their drawn height.
   */
  reveal: number | null;
  /** Vertical stretch of the relief around the bottom edge (1 is as drawn). */
  amp: number;
  /** Raises the whole land by this share of the viewport, to clear something pinned at the bottom (the footer). */
  lift?: number;
  sky: ColorToken;
  far: ColorToken;
  mid: ColorToken;
  near: ColorToken;
  stars: number;
}

export type FrameName = "hero" | "trips" | "planner" | "crew" | "dusk" | "final";

const DAY = { far: "--palette-sage", mid: "--palette-pine-700", near: "--palette-pine-900" } as const;
const NIGHT = { far: "--palette-pine-700", mid: "--palette-pine-800", near: "--palette-ink" } as const;

/** Shared by both themes, so the land keeps its shape when the theme flips. */
const SHAPES = {
  hero: { shape: "peaks", reveal: null, amp: 1 },
  trips: { shape: "hills", reveal: 0.13, amp: 1 },
  planner: { shape: "coast", reveal: 0.11, amp: 1 },
  crew: { shape: "golden", reveal: 0.16, amp: 1.05 },
  dusk: { shape: "golden", reveal: 0.22, amp: 1.15 },
  // The final reveal is a ceiling: Landscape lowers it when the closing scene's content needs the room.
  final: { shape: "peaks", reveal: 0.32, amp: 1.25, lift: 0.1 },
} satisfies Record<FrameName, Pick<LandFrame, "shape" | "reveal" | "amp" | "lift">>;

/** The light theme: day from the hero, dusk over group trips, night at the end. */
export const FRAMES: Record<FrameName, LandFrame> = {
  hero: { ...SHAPES.hero, sky: "--palette-paper", ...DAY, stars: 0 },
  trips: { ...SHAPES.trips, sky: "--palette-paper", ...DAY, stars: 0 },
  planner: { ...SHAPES.planner, sky: "--palette-paper", ...DAY, stars: 0 },
  crew: { ...SHAPES.crew, sky: "--palette-sun-100", ...DAY, stars: 0 },
  dusk: { ...SHAPES.dusk, sky: "--palette-terracotta-100", far: "--palette-sage", mid: "--palette-pine-800", near: "--palette-ink", stars: 0.15 },
  final: { ...SHAPES.final, sky: "--palette-pine-900", ...NIGHT, stars: 1 },
};

/** The dark theme runs the other way: night from the hero, dawn over group trips, morning at the end. */
export const DARK_FRAMES: Record<FrameName, LandFrame> = {
  hero: { ...SHAPES.hero, sky: "--palette-pine-900", ...NIGHT, stars: 1 },
  trips: { ...SHAPES.trips, sky: "--palette-pine-900", ...NIGHT, stars: 1 },
  planner: { ...SHAPES.planner, sky: "--palette-pine-900", ...NIGHT, stars: 0.8 },
  crew: { ...SHAPES.crew, sky: "--palette-pine-800", far: "--palette-pine-600", mid: "--palette-pine-800", near: "--palette-ink", stars: 0.4 },
  dusk: { ...SHAPES.dusk, sky: "--palette-terracotta-100", far: "--palette-sage", mid: "--palette-pine-700", near: "--palette-pine-900", stars: 0.1 },
  final: { ...SHAPES.final, sky: "--palette-sun-100", ...DAY, stars: 0 },
};

/** Land reveal per scene, for laying out content above the ridges. */
export const LAND_REVEAL = {
  trips: SHAPES.trips.reveal,
  planner: SHAPES.planner.reveal,
  crew: SHAPES.crew.reveal,
  night: SHAPES.final.reveal,
};

/** A frame pinned to a scroll position (document y, in px). */
export interface Station {
  y: number;
  frame: FrameName;
}

export const smoothstep = (t: number) => t * t * (3 - 2 * t);
export const clamp = (v: number, min = 0, max = 1) => Math.max(min, Math.min(max, v));
export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

/** The two stations around `y` and the eased blend between them. */
export function locate(stations: Station[], y: number): { a: FrameName; b: FrameName; t: number } {
  if (y <= stations[0].y) return { a: stations[0].frame, b: stations[0].frame, t: 0 };
  for (let i = 1; i < stations.length; i++) {
    const s0 = stations[i - 1], s1 = stations[i];
    if (y < s1.y) return { a: s0.frame, b: s1.frame, t: smoothstep(clamp((y - s0.y) / (s1.y - s0.y || 1))) };
  }
  const last = stations[stations.length - 1].frame;
  return { a: last, b: last, t: 0 };
}

export interface LandGeometry {
  /** Closed fill paths for the three ridges. */
  far: string;
  mid: string;
  near: string;
  /** The dotted route, open. */
  route: string;
  /** Stop centers in viewBox units. */
  stops: Pt[];
  /** The far ridge's height (viewBox y) at viewBox x. */
  crest: (x: number) => number;
  /** The tallest point of the far ridge, as a viewBox y (smaller is higher). */
  farTop: number;
}

const fmt = (n: number) => Math.round(n * 10) / 10;

/** Ridge fills run well below the viewBox, so a lifted land never shows sky underneath. */
const FILL_FLOOR = VIEW_H * 3;

function fillPath(xs: number[], ys: number[]): string {
  let d = `M0 ${FILL_FLOOR} L${fmt(xs[0])} ${fmt(ys[0])}`;
  for (let i = 1; i < xs.length; i++) d += ` L${fmt(xs[i])} ${fmt(ys[i])}`;
  return `${d} L${VIEW_W} ${FILL_FLOOR} Z`;
}

function linePath(xs: number[], ys: number[]): string {
  let d = `M${fmt(xs[0])} ${fmt(ys[0])}`;
  for (let i = 1; i < xs.length; i++) d += ` L${fmt(xs[i])} ${fmt(ys[i])}`;
  return d;
}

const mean = (v: number[]) => v.reduce((s, n) => s + n, 0) / v.length;

/**
 * Where each layer's average height lands inside a frame's reveal, as a share of it. Keeping all three
 * ridges (and the route on the near one) inside the strip means the route and its stops never sink off-screen.
 */
const LAYER_SHARE: Record<LayerName, number> = { far: 1, mid: 0.66, near: 0.36 };

/**
 * Blends frames `a` and `b` at `t` into drawable paths.
 * `pxPerUnit` is the rendered scale of the viewBox (svg height / 400) and `vh` the viewport height,
 * both needed to turn a frame's `reveal` into a vertical offset.
 */
export function geometry(a: LandFrame, b: LandFrame, t: number, phase: number, pxPerUnit: number, vh: number): LandGeometry {
  const pa = profile(a.shape, phase);
  const pb = a.shape === b.shape ? pa : profile(b.shape, phase);
  const amp = lerp(a.amp, b.amp, t);
  const sinkFor = (f: LandFrame, p: Profile, layer: LayerName) => {
    if (f.reveal === null) return 0;
    const crest = VIEW_H - (VIEW_H - mean(p[layer])) * f.amp;
    return VIEW_H - ((f.reveal * LAYER_SHARE[layer] + (f.lift ?? 0)) * vh) / pxPerUnit - crest;
  };

  const ys = {} as Profile;
  for (const layer of LAYERS) {
    const sink = lerp(sinkFor(a, pa, layer), sinkFor(b, pb, layer), t);
    ys[layer] = pa[layer].map((ya, i) => VIEW_H - (VIEW_H - lerp(ya, pb[layer][i], t)) * amp + sink);
  }
  // The route rides the near ridge, so it moves with it.
  const routeSink = lerp(sinkFor(a, pa, "near"), sinkFor(b, pb, "near"), t);
  ys.route = pa.route.map((ya, i) => VIEW_H - (VIEW_H - lerp(ya, pb.route[i], t)) * amp + routeSink);

  return {
    far: fillPath(XS.far, ys.far),
    mid: fillPath(XS.mid, ys.mid),
    near: fillPath(XS.near, ys.near),
    route: linePath(XS.route, ys.route),
    stops: STOP_X.map((x) => [x, yAt(XS.route, ys.route, x)] as Pt),
    crest: (x: number) => yAt(XS.far, ys.far, x),
    farTop: Math.min(...ys.far),
  };
}

/**
 * How far the tallest crest of a frame's far ridge stands above the bottom of the viewport, in px, over every phase
 * the ridges' drift can reach. This is what content must clear to sit fully above the land: a frame's `reveal` is only
 * the *average* crest, and the relief stands well above it (a third more at 1280 x 720).
 * `pxPerUnit` is the rendered scale of the viewBox and `vh` the viewport height.
 */
export function ridgeRise(frame: LandFrame, pxPerUnit: number, vh: number): number {
  let top = Infinity;
  for (let phase = 0; phase <= 14; phase += 0.2) top = Math.min(top, geometry(frame, frame, 0, phase, pxPerUnit, vh).farTop);
  return (VIEW_H - top) * pxPerUnit;
}

const VERTICAL_COST = 8;
const BACKWARD_COST = 6;

export interface Box {
  l: number;
  t: number;
  r: number;
  b: number;
}

/**
 * Where a disc of radius `r` centered at (x, y) should sit to stay clear of the boxes (each grown by `pad`): where it
 * is if it already is, otherwise the nearest spot beside, above or below one of them that is clear of all of them and
 * inside `bounds`. The sun uses it to slide past the shelf's heading instead of crossing it.
 */
export function clearOf(x: number, y: number, r: number, boxes: Box[], pad: number, bounds: Box): [number, number] {
  const grown = boxes.map((b) => ({ l: b.l - pad, t: b.t - pad, r: b.r + pad, b: b.b + pad }));
  const hits = (cx: number, cy: number) =>
    grown.some((b) => {
      const dx = Math.max(b.l - cx, 0, cx - b.r);
      const dy = Math.max(b.t - cy, 0, cy - b.b);
      return dx * dx + dy * dy < r * r;
    });
  if (!hits(x, y)) return [x, y];
  const inside = (cx: number, cy: number) => cx - r >= bounds.l && cx + r <= bounds.r && cy - r >= bounds.t && cy + r <= bounds.b;
  // Every spot lined up with a box's edge, in either direction (so the disc can move along one axis, or both).
  const xs = [x, ...grown.flatMap((b) => [b.r + r, b.l - r])];
  const ys = [y, ...grown.flatMap((b) => [b.b + r, b.t - r])];
  let best: [number, number] | null = null;
  let bestDist = Infinity;
  for (const cx of xs) {
    for (const cy of ys) {
      if (!inside(cx, cy) || hits(cx, cy)) continue;
      // Sideways is preferred to up or down: a sun that stays in the open sky reads better than one that sinks behind
      // the cards, so a vertical move counts several times as much. The sun travels left to right, so it slides
      // ahead of a heading rather than back behind it.
      const d = (cx < x ? BACKWARD_COST : 1) * Math.abs(cx - x) + VERTICAL_COST * Math.abs(cy - y);
      if (d < bestDist) {
        best = [cx, cy];
        bestDist = d;
      }
    }
  }
  return best ?? [x, y];
}

/** How far the hero's highest peak rises above the far ridge's average, in viewBox units at stretch `amp`. */
export function peakRise(amp: number): number {
  return (mean(PEAKS.far) - Math.min(...PEAKS.far)) * amp;
}

/** Share of the page where the travelling body has set and the closing body starts to rise from the same spot. */
export const HANDOFF = 0.86;

/** How far below the ridge, in radii, a body sits when it is fully set: just out of sight. */
export const SET_DEPTH = 1.25;

/**
 * The sky's story, as the page scrolls from the top (0) to the closing scene (1). The travelling body (the sun
 * by day, the moon in the dark theme) comes up out of the ridges, arcs over the sky and goes back down behind
 * them at the spot where the closing body rests, which then rises from that same point.
 *
 * `p` is progress along the arc (0 rising, 1 set), `h` its height from 0 on the horizon to 1 at the top, and
 * `below` how far behind the ridge it has dipped, in radii (SET_DEPTH at either end).
 */
export function skyArc(s: number): { p: number; h: number; below: number } {
  const p = clamp(s / HANDOFF);
  const rising = 1 - smoothstep(clamp(p / 0.15));
  const setting = smoothstep(clamp((p - 0.85) / 0.15));
  return { p, h: Math.sin(Math.PI * p), below: SET_DEPTH * Math.max(rising, setting) };
}

/** How far the closing body (the moon by day, the sun at night) has risen from the handoff point, 0 to 1. */
export function finaleRise(s: number): number {
  return smoothstep(clamp((s - HANDOFF) / (1 - HANDOFF)));
}

export type RGB = [number, number, number];

/** Relative brightness, 0 (black) to 1 (white), for deciding whether text over the sky should be light or dark. */
export const luminance = ([r, g, b]: RGB) => (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;

export const mixRGB = (a: RGB, b: RGB, t: number): RGB => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];

/** Parses `#rrggbb` or `rgb(r g b)` / `rgb(r, g, b)`; alpha is ignored. */
export function parseColor(value: string): RGB {
  const v = value.trim();
  if (v.startsWith("#") && v.length >= 7) return [1, 3, 5].map((i) => parseInt(v.slice(i, i + 2), 16)) as RGB;
  const nums = v.match(/[\d.]+/g)?.map(Number) ?? [0, 0, 0];
  return [nums[0] ?? 0, nums[1] ?? 0, nums[2] ?? 0];
}

export const rgbString = ([r, g, b]: RGB) => `rgb(${Math.round(r)} ${Math.round(g)} ${Math.round(b)})`;

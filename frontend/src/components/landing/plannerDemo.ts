/**
 * Day 2 of the Lisbon premade trip, used by the landing page's planner tour. Places, coordinates and photos
 * are real; times and the forecast are sample values shaped like the planner's output.
 */

export interface DemoPhoto {
  src: string;
  width: number;
  height: number;
  alt: string;
  credit: string;
  license: string;
  source: string;
}

export interface DemoPlace {
  id: string;
  name: string;
  kind: string;
  area: string;
  /** One line in the voice of the place's Wikipedia summary. */
  about: string;
  /** Sample opening hours. */
  hours: string;
  lat: number;
  lon: number;
  photo: DemoPhoto;
}

const photo = (file: string, width: number, height: number, alt: string, credit: string, license: string, source: string): DemoPhoto => ({
  src: `/landing/places/${file}.jpg`,
  width,
  height,
  alt,
  credit,
  license,
  source: `https://commons.wikimedia.org/wiki/File:${source}`,
});

export const PLACES = {
  jeronimos: {
    id: "jeronimos",
    name: "Jerónimos Monastery",
    kind: "Monument",
    area: "Belém",
    about: "Built over the 1500s in the Manueline style. A UNESCO World Heritage Site with Belém Tower since 1983.",
    hours: "9:30 – 17:30, closed Mondays",
    lat: 38.6979,
    lon: -9.2068,
    photo: photo("jeronimos", 720, 540, "The long limestone south front of the Jerónimos Monastery in Belém", "Vitor Oliveira", "CC BY 2.0", "Jeronimos-SouthFacade.jpg"),
  },
  pasteis: {
    id: "pasteis",
    name: "Pastéis de Belém",
    kind: "Café",
    area: "Belém",
    about: "Has baked custard tarts since 1837, from a recipe that came out of the monastery next door.",
    hours: "8:00 – 23:00 daily",
    lat: 38.6975,
    lon: -9.2032,
    photo: photo("pasteis", 720, 540, "Custard tarts dusted with cinnamon at Pastéis de Belém", "Heather Cowper", "CC BY 2.0", "Pasteis_de_Belem_(4128575449).jpg"),
  },
  tower: {
    id: "tower",
    name: "Belém Tower",
    kind: "Landmark",
    area: "Belém",
    about: "A fortress from the early 1500s at the edge of the Tagus, listed by UNESCO with the monastery.",
    hours: "9:30 – 17:30, closed Mondays",
    lat: 38.6916,
    lon: -9.216,
    photo: photo("belem-tower", 720, 687, "Belém Tower, a limestone fortress at the edge of the Tagus", "Alvesgaspar", "CC BY-SA 3.0", "Torre_Bel%C3%A9m_April_2009-4a.jpg"),
  },
  padrao: {
    id: "padrao",
    name: "Padrão dos Descobrimentos",
    kind: "Monument",
    area: "Belém",
    about: "The Monument to the Discoveries, rebuilt in stone in 1960. A lift runs up to a viewing deck.",
    hours: "10:00 – 18:00 daily",
    lat: 38.6936,
    lon: -9.2057,
    photo: photo("padrao", 720, 816, "The Monument of the Discoveries on the riverbank in Belém", "Ingo Mehling", "CC BY-SA 4.0", "Belem_-_Padrao_dos_Descobrimentos.jpg"),
  },
  maat: {
    id: "maat",
    name: "MAAT",
    kind: "Museum",
    area: "Belém",
    about: "The Museum of Art, Architecture and Technology, opened in 2016, with a roof you can walk over.",
    hours: "10:00 – 19:00, closed Tuesdays",
    lat: 38.6957,
    lon: -9.1945,
    photo: photo("maat", 720, 480, "The curved, tiled riverside building of MAAT in Lisbon", "SIryn", "CC BY-SA 4.0", "MAAT_Museum_of_Art_Architecture_and_Technology_Lisbon.jpg"),
  },
  lxfactory: {
    id: "lxfactory",
    name: "LX Factory",
    kind: "Restaurants",
    area: "Alcântara",
    about: "A 19th-century industrial complex under the 25 de Abril Bridge, now shops, studios and restaurants.",
    hours: "Restaurants open late",
    lat: 38.7036,
    lon: -9.1784,
    photo: photo("lxfactory", 720, 480, "A street inside LX Factory, the converted industrial complex in Alcântara", "Andrzej Otrębski", "CC BY-SA 4.0", "Lisboa_LX_Factory_1.jpg"),
  },
} satisfies Record<string, DemoPlace>;

export type PlaceId = keyof typeof PLACES;

export interface DemoStop {
  place: DemoPlace;
  time: string;
}

/**
 * The tour's beats, in order. Each one is a state of the planner, so jumping to any beat (or playing
 * them back) needs no history.
 */
export const BEATS = 10;

/** How long the tour holds each beat while it plays, in ms. */
export const BEAT_MS = [700, 700, 700, 2200, 3800, 2600, 2400, 1500, 2800, 4200];

/** The first beat of each caption step. */
export const STEP_START = [0, 4, 5, 7];

/** The beat that best shows each step on its own, for jumping without playing (reduced motion). */
export const STEP_SHOWCASE = [3, 4, 5, 8];

export interface TourState {
  /** Caption step, 0 to 3. */
  step: number;
  /** How many of the day's first four stops are on the map. */
  shown: number;
  selected: PlaceId | null;
  swapOpen: boolean;
  swapped: boolean;
  /** 0 closed, 1 question asked, 2 answered. */
  chat: 0 | 1 | 2;
  added: boolean;
}

export function tourState(beat: number): TourState {
  const b = Math.max(0, Math.min(BEATS - 1, beat));
  return {
    step: b < 4 ? 0 : b < 5 ? 1 : b < 7 ? 2 : 3,
    shown: Math.min(4, b + 1),
    selected: b === 4 ? "jeronimos" : null,
    swapOpen: b === 5,
    swapped: b >= 6,
    chat: b >= 8 ? 2 : b >= 7 ? 1 : 0,
    added: b >= 9,
  };
}

/** Beats in a step, as [first, last]. */
export function stepBeats(step: number): [number, number] {
  return [STEP_START[step], (STEP_START[step + 1] ?? BEATS) - 1];
}

/** The day as the planner would show it in state `s`. Swapping the tower moves the afternoon earlier. */
export function dayStops(s: TourState): DemoStop[] {
  const stops: DemoStop[] = [
    { place: PLACES.jeronimos, time: "10:00 – 11:15" },
    { place: PLACES.pasteis, time: "11:25 – 11:55" },
    s.swapped ? { place: PLACES.padrao, time: "12:05 – 12:35" } : { place: PLACES.tower, time: "12:20 – 13:05" },
    { place: PLACES.maat, time: s.swapped ? "13:00 – 15:00" : "13:30 – 15:30" },
  ];
  if (s.added) stops.push({ place: PLACES.lxfactory, time: "19:00 – 21:00" });
  return stops;
}

/** Straight-line distance in km. */
export function distanceKm(a: DemoPlace, b: DemoPlace): number {
  const rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad;
  const dLon = (b.lon - a.lon) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

/** Walking minutes between two places: straight line plus 30% for streets, at 5 km/h. */
export function walkMinutes(a: DemoPlace, b: DemoPlace): number {
  return Math.max(1, Math.round(((distanceKm(a, b) * 1.3) / 5) * 60));
}

export const ALL_PHOTOS: DemoPhoto[] = Object.values(PLACES).map((p) => p.photo);

// ---------- Map ----------

export type LonLat = [lon: number, lat: number];

/** Km per degree at Lisbon's latitude. */
const KM_PER_LON = 111.32 * Math.cos((38.697 * Math.PI) / 180);
const KM_PER_LAT = 110.95;

export interface MapView {
  lon: number;
  lat: number;
  /** Pixels per km. */
  k: number;
}

export interface MapSize {
  w: number;
  h: number;
  /** Space kept clear on each side, in px: top, right, bottom, left. */
  pad: [number, number, number, number];
}

/** The view that fits `points` inside the padded map. */
export function fitView(points: LonLat[], size: MapSize): MapView {
  const lons = points.map((p) => p[0]);
  const lats = points.map((p) => p[1]);
  const [top, right, bottom, left] = size.pad;
  const spanX = (Math.max(...lons) - Math.min(...lons)) * KM_PER_LON || 0.5;
  const spanY = (Math.max(...lats) - Math.min(...lats)) * KM_PER_LAT || 0.5;
  const k = Math.min((size.w - left - right) / spanX, (size.h - top - bottom) / spanY);
  // Center the bounds inside the padded box, not the whole map.
  const cx = (Math.min(...lons) + Math.max(...lons)) / 2 + (right - left) / (2 * k * KM_PER_LON);
  const cy = (Math.min(...lats) + Math.max(...lats)) / 2 + (top - bottom) / (2 * k * KM_PER_LAT);
  return { lon: cx, lat: cy, k };
}

export function project([lon, lat]: LonLat, view: MapView, size: MapSize): [number, number] {
  return [size.w / 2 + (lon - view.lon) * KM_PER_LON * view.k, size.h / 2 - (lat - view.lat) * KM_PER_LAT * view.k];
}

export function lerpView(a: MapView, b: MapView, t: number): MapView {
  // Zoom moves in log space so it feels even, the center linearly.
  return { lon: a.lon + (b.lon - a.lon) * t, lat: a.lat + (b.lat - a.lat) * t, k: Math.exp(Math.log(a.k) + (Math.log(b.k) - Math.log(a.k)) * t) };
}

/** North bank of the Tagus, west to east. */
const SHORE: LonLat[] = [
  [-9.4, 38.6845], [-9.3, 38.6872], [-9.26, 38.6888], [-9.235, 38.6898], [-9.222, 38.6908], [-9.216, 38.6913], [-9.21, 38.6923], [-9.2057, 38.693],
  [-9.2, 38.6938], [-9.1945, 38.6951], [-9.188, 38.6966], [-9.182, 38.6984], [-9.1775, 38.6997], [-9.172, 38.7011],
  [-9.165, 38.7029], [-9.155, 38.7049], [-9.145, 38.7059], [-9.12, 38.7072], [-9.0, 38.709],
];

const shift = (line: LonLat[], dLat: number): LonLat[] => line.map(([lon, lat]) => [lon, lat + dLat]);

export const MAP = {
  /** The river, closed along the bottom. */
  river: [...SHORE, [-9.0, 38.6], [-9.4, 38.6]] as LonLat[],
  /** Main roads, drawn wider. */
  roads: [
    shift(SHORE, 0.0008),
    [[-9.235, 38.6996], [-9.214, 38.6983], [-9.2068, 38.6982], [-9.2032, 38.6978], [-9.198, 38.6973], [-9.19, 38.6985], [-9.182, 38.701], [-9.1784, 38.7029], [-9.17, 38.7048], [-9.155, 38.7075]],
  ] as LonLat[][],
  /** Side streets. */
  streets: [
    shift(SHORE, 0.0021),
    [[-9.235, 38.7025], [-9.215, 38.7019], [-9.2, 38.7022], [-9.185, 38.7038], [-9.17, 38.7062], [-9.15, 38.709]],
    [[-9.2105, 38.6936], [-9.2108, 38.705]],
    [[-9.2005, 38.6946], [-9.199, 38.7055]],
    [[-9.1945, 38.6962], [-9.193, 38.707]],
    [[-9.186, 38.6978], [-9.185, 38.7075]],
    [[-9.1725, 38.7022], [-9.174, 38.711]],
    [[-9.162, 38.7044], [-9.163, 38.712]],
  ] as LonLat[][],
  /** Gardens: Praça do Império, Jardim Vasco da Gama, the tropical botanical garden, and Tapada da Ajuda above. */
  parks: [
    [[-9.2095, 38.6951], [-9.2047, 38.6951], [-9.2047, 38.6969], [-9.2095, 38.6969]],
    [[-9.2041, 38.6953], [-9.2006, 38.6957], [-9.2006, 38.6969], [-9.2041, 38.6969]],
    [[-9.2046, 38.6984], [-9.201, 38.6984], [-9.201, 38.6999], [-9.2046, 38.6999]],
    [[-9.192, 38.7045], [-9.181, 38.7052], [-9.18, 38.712], [-9.193, 38.712]],
  ] as LonLat[][],
  /** The 25 de Abril Bridge: from the riverside road at Alcântara out across the Tagus, past the edge of the map. */
  bridge: [[-9.1772, 38.7008], [-9.1655, 38.655]] as LonLat[],
  /** Where its label sits, beside the span over the water. */
  bridgeLabel: [-9.1745, 38.6935] as LonLat,
};

/** A gently bent path between two points, like a routed leg. */
export function legPath(a: [number, number], b: [number, number]): string {
  const mx = (a[0] + b[0]) / 2;
  const my = (a[1] + b[1]) / 2;
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const bend = 0.18;
  return `M${a[0].toFixed(1)} ${a[1].toFixed(1)} Q${(mx - dy * bend).toFixed(1)} ${(my + dx * bend).toFixed(1)} ${b[0].toFixed(1)} ${b[1].toFixed(1)}`;
}

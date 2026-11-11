/**
 * The land mass a place name puts a road-trip stop on, when the name says: a quick check before asking the backend
 * whether there's a road, so a trip across an ocean is refused at once. Mirrors _region_bucket in
 * backend/app/services/trips.py. Only whole words count ("Wales" in "Cardiff, Wales", never "sc" in "Scotland"),
 * and a country named in the text wins over a city or US state that shares a name with one elsewhere.
 */

const US_STATE_CODES = new Set([
  "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga",
  "id", "il", "in", "ia", "ks", "ky", "la", "me", "md", "ma",
  "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm",
  "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc", "sd",
  "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc",
]);

const US_STATE_NAMES = [
  "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
  "connecticut", "delaware", "florida", "georgia", "idaho", "illinois",
  "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine",
  "maryland", "massachusetts", "michigan", "minnesota", "mississippi",
  "missouri", "montana", "nebraska", "nevada", "new hampshire",
  "new jersey", "new mexico", "new york", "north carolina", "north dakota",
  "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island",
  "south carolina", "south dakota", "tennessee", "texas", "utah",
  "vermont", "virginia", "washington", "west virginia", "wisconsin",
  "wyoming", "district of columbia",
];

const NORTH_AMERICA_CITIES = [
  "washington", "philadelphia", "new york", "chicago", "los angeles",
  "san francisco", "san diego", "san jose", "seattle", "boston", "miami",
  "austin", "dallas", "houston", "nashville", "new orleans", "denver",
  "las vegas", "atlanta", "portland", "detroit", "phoenix", "baltimore",
  "pittsburgh", "toronto", "vancouver", "montreal", "ottawa", "calgary",
  "mexico city", "guadalajara", "monterrey", "cancun", "west lafayette",
  "indianapolis",
];

const HAWAII = ["honolulu", "hawaii", "maui", "kauai", "oahu"];
const JAPAN = ["japan", "tokyo", "kyoto", "osaka", "hokkaido", "hiroshima", "fukuoka", "sapporo"];
const OCEANIA = [
  "australia", "sydney", "melbourne", "brisbane", "perth", "adelaide", "new zealand", "auckland", "wellington",
  "christchurch", "canberra", "gold coast", "hobart", "tasmania",
];
const EURASIA_COUNTRIES = [
  "uk", "united kingdom", "great britain", "england", "scotland", "wales", "spain", "france", "germany", "italy",
  "portugal", "netherlands", "switzerland", "austria", "greece", "china", "india", "thailand", "korea",
];
const EURASIA_CITIES = ["paris", "london", "barcelona", "rome", "berlin", "madrid", "amsterdam"];

function escape(word: string): string {
  return word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Whether the text names one of these as whole words. */
function namesAny(lower: string, names: string[]): boolean {
  return names.some((name) => new RegExp(`\\b${escape(name)}\\b`).test(lower));
}

export function getRegionBucket(text: string): string | null {
  const lower = text.toLowerCase().trim();
  if (!lower) return null;
  // The parts after the first ("Austin, TX" -> "tx"): a two-letter state code only counts as a part on its own.
  const parts = lower.split(",").slice(1).map((part) => part.trim());
  if (namesAny(lower, HAWAII) || parts.includes("hi")) return "hawaii";
  if (namesAny(lower, ["puerto rico"]) || parts.includes("pr")) return "puerto_rico";
  if (namesAny(lower, JAPAN)) return "japan";
  if (namesAny(lower, OCEANIA)) return "oceania";
  if (namesAny(lower, ["iceland", "reykjavik"])) return "iceland";
  if (namesAny(lower, EURASIA_COUNTRIES)) return "eurasia";
  if (namesAny(lower, ["usa", "united states", "canada", "mexico"])) return "north_america";
  if (parts.some((part) => US_STATE_CODES.has(part))) return "north_america";
  if (namesAny(lower, US_STATE_NAMES) || namesAny(lower, NORTH_AMERICA_CITIES)) return "north_america";
  if (namesAny(lower, EURASIA_CITIES)) return "eurasia";
  return null;
}

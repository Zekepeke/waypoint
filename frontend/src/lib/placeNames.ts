/** Countries whose full names don't fit on a card, as people write them. */
const SHORT_COUNTRIES: Record<string, string> = {
  "united states of america": "USA",
  "united states": "USA",
  "united kingdom": "UK",
  "united arab emirates": "UAE",
  "czech republic": "Czechia",
  "democratic republic of the congo": "DR Congo",
};

function shortCountry(name: string): string {
  return SHORT_COUNTRIES[name.toLowerCase()] ?? name;
}

/**
 * Where a trip goes, short enough for a card. A road trip names just its towns ("San Diego, CA, United States of
 * America → Seattle, WA, United States of America" is "San Diego → Seattle"); one place keeps its town and country
 * ("Glasgow, Scotland, United Kingdom" is "Glasgow, UK"), or its state when that's all it has ("Chicago, Illinois").
 */
export function shortPlaces(summary: string): string {
  const places = summary.split(/\s*(?:→|->)\s*/).map((p) => p.trim()).filter(Boolean);
  if (places.length === 0) return summary.trim();
  const parts = (place: string) => place.split(",").map((p) => p.trim()).filter(Boolean);
  if (places.length > 1) return places.map((place) => parts(place)[0] ?? place).join(" → ");
  const [town, ...rest] = parts(places[0]);
  if (!town) return places[0];
  if (rest.length === 0) return town;
  return `${town}, ${shortCountry(rest[rest.length - 1])}`;
}

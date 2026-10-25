import React from "react";

export type PlaceFactsProps = {
  /** Why the planner picked it; the first says how it lines up with the traveler's preferences. */
  reasons?: string[] | null;
  /** The planner's score for it, 0-5. */
  score?: number | null;
  /** A meal spot (meals are planned on every trip, whatever the styles picked). */
  isMeal?: boolean;
  /** A paragraph on what the place is. */
  about?: string | null;
  address?: string | null;
  openingHours?: string | null;
  /** "tomtom" when the hours came from TomTom, which asks to be credited; otherwise they're OpenStreetMap's. */
  hoursSource?: string | null;
  phone?: string | null;
  website?: string | null;
  wikipediaUrl?: string | null;
};

/** "https://www.sagradafamilia.org/en/" -> "sagradafamilia.org". */
function siteLabel(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** OSM writes websites with or without a scheme; links need one. */
function absolute(url: string): string {
  return /^https?:\/\//i.test(url) ? url : `https://${url}`;
}

/** OSM hours are written for machines ("Mo-Fr 09:00-18:00; Sa 10:00-14:00"); one rule per line reads better. */
function hoursLines(hours: string): string[] {
  return hours
    .split(";")
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => (part === "24/7" ? "Open 24 hours" : part));
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3 text-xs leading-relaxed">
      <dt className="w-16 shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 flex-1 break-words">{children}</dd>
    </div>
  );
}

const linkClass = "font-semibold text-amber hover:underline break-all";

// How a place lines up with the traveler's preferences, as the backend words it (always its first reason).
const PREFERENCE_LINE =
  /^(On your must-visit list|Matches your .+ preference|One of the area's top sights|Planned as a meal stop|Fits the trip you described)/;

/** The preference line, also for trips planned before the backend always wrote one first. */
function preferenceLine(reasons: string[], isMeal: boolean): string | null {
  const line = reasons.find((reason) => PREFERENCE_LINE.test(reason));
  if (line) return line;
  if (isMeal) {
    const cuisine = reasons.find((reason) => reason.startsWith("Local cuisine: "));
    return cuisine ? `Planned as a meal stop: local ${cuisine.slice("Local cuisine: ".length)} cuisine` : "Planned as a meal stop";
  }
  return reasons.length > 0 ? "Fits the trip you described" : null;
}

/** Everything Waypoint knows about a place, so the traveler doesn't have to look it up elsewhere. */
export default function PlaceFacts({
  reasons,
  score,
  isMeal = false,
  about,
  address,
  openingHours,
  hoursSource,
  phone,
  website,
  wikipediaUrl,
}: PlaceFactsProps) {
  const hasFacts = Boolean(address || openingHours || phone || website || wikipediaUrl);
  // The score the planner gave it, which of the traveler's preferences it lines up with and, when there is one,
  // the next strongest reason it was picked ("One of the area's top sights", "A well-known local spot").
  const preference = preferenceLine(reasons ?? [], isMeal);
  const alsoBecause =
    (reasons ?? []).find((reason) => reason !== preference && !PREFERENCE_LINE.test(reason) &&
      !reason.startsWith("Local cuisine: ")) ?? null;
  const why = [
    score != null && Number.isFinite(score) ? `Scored ${score.toFixed(1)} out of 5 for your trip` : null,
    preference,
    alsoBecause,
  ].filter((line): line is string => Boolean(line));
  return (
    <div className="space-y-4">
      {why.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Why it&apos;s in your plan</h3>
          <ul className="mt-1.5 space-y-1">
            {why.map((line) => (
              <li key={line} className="flex items-start gap-2 text-xs leading-relaxed">
                <span className="mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full bg-amber" aria-hidden="true" />
                <span>{line}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {about && (
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">About</h3>
          <p className="mt-1.5 text-xs leading-relaxed">{about}</p>
        </div>
      )}

      {hasFacts && (
        <dl className="space-y-1.5">
          {address && <Row label="Address">{address}</Row>}
          {openingHours && (
            <Row label="Hours">
              {hoursLines(openingHours).map((line) => (
                <span key={line} className="block">
                  {line}
                </span>
              ))}
              {hoursSource === "tomtom" && <span className="block text-muted">Hours from TomTom</span>}
            </Row>
          )}
          {phone && (
            <Row label="Phone">
              <a href={`tel:${phone.replace(/[^\d+]/g, "")}`} className={linkClass}>
                {phone}
              </a>
            </Row>
          )}
          {website && (
            <Row label="Website">
              <a href={absolute(website)} target="_blank" rel="noopener noreferrer" className={linkClass}>
                {siteLabel(absolute(website))}
              </a>
            </Row>
          )}
          {wikipediaUrl && (
            <Row label="More">
              <a href={wikipediaUrl} target="_blank" rel="noopener noreferrer" className={linkClass}>
                Wikipedia
              </a>
            </Row>
          )}
        </dl>
      )}
    </div>
  );
}

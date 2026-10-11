import React from "react";

export type PlaceFactsProps = {
  /** Why the planner picked it. */
  reasons?: string[] | null;
  /** A paragraph on what the place is. */
  about?: string | null;
  address?: string | null;
  openingHours?: string | null;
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

/** Everything Waypoint knows about a place, so the traveler doesn't have to look it up elsewhere. */
export default function PlaceFacts({
  reasons,
  about,
  address,
  openingHours,
  phone,
  website,
  wikipediaUrl,
}: PlaceFactsProps) {
  const hasFacts = Boolean(address || openingHours || phone || website || wikipediaUrl);
  return (
    <div className="space-y-4">
      {reasons && reasons.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Why it&apos;s in your plan</h3>
          <ul className="mt-1.5 space-y-1">
            {reasons.map((reason) => (
              <li key={reason} className="flex items-start gap-2 text-xs leading-relaxed">
                <span className="mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full bg-amber" aria-hidden="true" />
                <span>{reason}</span>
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

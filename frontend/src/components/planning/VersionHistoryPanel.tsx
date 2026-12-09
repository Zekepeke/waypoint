"use client";

import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui";
import { ApiError, getTripVersions, type TripVersion } from "@/lib/api";

// The version list by trip and the trip version it was read at (a new edit is a new version, so a new list), and
// the reads on their way: the panel shows a list it has at once, and the trip menu starts one before it's opened.
type KeptVersions = { at: number | undefined; list?: TripVersion[]; pending?: Promise<TripVersion[]> };
const keptVersions = new Map<string, KeptVersions>();

/** The version list read at this trip version, if this tab has it. */
function peekTripVersions(tripId: string, tripVersion: number | undefined): TripVersion[] | null {
  const kept = keptVersions.get(tripId);
  return kept && kept.at === tripVersion && kept.list ? kept.list : null;
}

/** The version list at this trip version: the one kept or on its way, else read now (and kept). */
function loadTripVersions(tripId: string, tripVersion: number | undefined): Promise<TripVersion[]> {
  const kept = keptVersions.get(tripId);
  if (kept && kept.at === tripVersion) {
    if (kept.list) return Promise.resolve(kept.list);
    if (kept.pending) return kept.pending;
  }
  const entry: KeptVersions = { at: tripVersion };
  entry.pending = getTripVersions(tripId).then(
    (list) => {
      if (keptVersions.get(tripId) === entry) keptVersions.set(tripId, { at: tripVersion, list });
      return list;
    },
    (err: unknown) => {
      if (keptVersions.get(tripId) === entry) keptVersions.delete(tripId);
      throw err;
    },
  );
  keptVersions.set(tripId, entry);
  return entry.pending;
}

/** Start reading the version list before the panel opens (the trip menu was opened). Never throws. */
export function prefetchTripVersions(tripId: string, tripVersion: number | undefined): void {
  try {
    loadTripVersions(tripId, tripVersion).catch(() => {});
  } catch {
    // The panel loads it itself
  }
}

/** Forget every kept list (tests). */
export function forgetTripVersions(): void {
  keptVersions.clear();
}

interface VersionHistoryPanelProps {
  tripId: string;
  /** The trip's version on screen: the list loads again when someone changes the trip. */
  tripVersion?: number;
  /** The version being previewed on the planner, marked in the list. */
  previewingVersion?: number | null;
  /** Show an earlier version on the planner (the trip doesn't change). */
  onPreview: (version: TripVersion) => void;
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/** "Nov 9, 3:12 PM" (with the year when it isn't this one). */
export function formatVersionTime(at?: string | null): string {
  if (!at) return "";
  const when = new Date(at);
  if (isNaN(when.getTime())) return "";
  const sameYear = when.getFullYear() === new Date().getFullYear();
  return when.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    ...(sameYear ? {} : { year: "numeric" }),
    hour: "numeric",
    minute: "2-digit",
  });
}

/** What a version's edit did, in lines: a restore names the version it put back. */
export function versionSummary(version: TripVersion, all: TripVersion[]): string[] {
  if (version.restoredFrom == null) return version.summary.length > 0 ? version.summary : ["Edited the trip"];
  const from = all.find((v) => v.version === version.restoredFrom);
  const when = formatVersionTime(from?.at);
  return [when ? `Restored the version from ${when}` : "Restored an earlier version"];
}

/** Every version of the trip, newest first, each with who made it, when and what it changed; an earlier one can be
 * previewed on the planner, and restored from there. Owners and editors only. */
export default function VersionHistoryPanel({ tripId, tripVersion, previewingVersion, onPreview }: VersionHistoryPanelProps) {
  // The list as read at this trip version (opened before, or started from the trip menu): drawn at once.
  const [versions, setVersions] = useState<TripVersion[] | null>(() => peekTripVersions(tripId, tripVersion));
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setVersions(await getTripVersions(tripId));
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, "Couldn't load the version history. Please try again."));
    }
  }, [tripId]);

  // When the panel opens, and again when the trip changes under it (an edit here, or another member's).
  useEffect(() => {
    let cancelled = false;
    loadTripVersions(tripId, tripVersion)
      .then((listing) => {
        if (!cancelled) {
          setVersions(listing);
          setLoadError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setLoadError(errorMessage(err, "Couldn't load the version history. Please try again."));
      });
    return () => {
      cancelled = true;
    };
  }, [tripId, tripVersion]);

  if (!versions && !loadError) {
    return (
      <div role="status" aria-label="Loading versions" className="flex flex-col" style={{ gap: "var(--space-3)" }}>
        {[0, 1, 2].map((i) => (
          <div key={i} className="wp-skeleton" style={{ height: "3.25rem" }} />
        ))}
      </div>
    );
  }

  if (!versions) {
    return (
      <div className="wp-state" role="alert">
        <p style={{ marginBottom: "var(--space-4)" }}>{loadError}</p>
        <Button variant="secondary" size="sm" onClick={() => void load()}>
          Try again
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-col" style={{ gap: "var(--space-4)" }}>
      <p className="wp-meta">
        Preview an earlier version to see what&apos;s changed since, then restore it if you want it back. Restoring
        adds a new version, so nothing here is lost.
      </p>
      <ol aria-label="Versions" className="flex flex-col">
        {versions.map((version) => {
          const who = version.byName ? `@${version.byName}` : "Someone";
          const when = formatVersionTime(version.at);
          const previewing = previewingVersion === version.version;
          return (
            <li
              key={version.version}
              className="flex items-start justify-between"
              style={{
                gap: "var(--space-3)",
                padding: "var(--space-3) 0",
                borderBottom: "var(--border-hairline) solid var(--color-border)",
              }}
            >
              <div className="min-w-0">
                <p className="text-sm font-semibold text-ink">
                  {who}
                  {when && <span className="wp-meta font-normal"> · {when}</span>}
                  {version.isCurrent && (
                    <span className="wp-tag ml-2 align-middle" style={{ fontSize: "0.6875rem" }}>
                      Current
                    </span>
                  )}
                </p>
                <ul className="mt-0.5 text-sm leading-snug text-ink">
                  {versionSummary(version, versions).map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
              </div>
              {!version.isCurrent && (
                <Button
                  size="sm"
                  variant={previewing ? "primary" : "secondary"}
                  onClick={() => onPreview(version)}
                  aria-label={`Preview the version from ${when || `#${version.version}`}`}
                >
                  {previewing ? "Previewing" : "Preview"}
                </Button>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

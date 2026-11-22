import { describe, expect, it } from "vitest";

import type { FlightRouteResult } from "@/lib/api";
import { landingOf, landingText } from "@/lib/flightLanding";

describe("a flight's landing", () => {
  it("is its last segment's arrival, read in the clock time it lands at", () => {
    const flight = { segments: [{ arrivingAt: "2026-06-02T08:55:00" }, { arrivingAt: "2026-06-02T20:30:00+02:00" }] };
    const lands = landingOf(flight as unknown as FlightRouteResult);
    expect(lands).toBe("2026-06-02T20:30:00+02:00");
    expect(landingText(lands!)).toBe("Tue, Jun 2 at 8:30 PM");
  });

  it("is unknown for a flight with no times", () => {
    expect(landingOf({ segments: [] } as unknown as FlightRouteResult)).toBeNull();
    expect(landingOf(null)).toBeNull();
  });
});

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  API_CONNECTION_MESSAGE,
  ApiError,
  generateTripPlan,
  getTrip,
  isPlanGenerationFailed,
  PLAN_GENERATION_FAILED_MESSAGE,
  rememberTripVersion,
} from "@/lib/api";

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null } }));

function respond(body: unknown, status: number) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

describe("connection errors", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("says the API couldn't be reached when a request times out or never arrives", async () => {
    fetchMock.mockImplementationOnce(() => Promise.reject(new DOMException("The operation was aborted.", "AbortError")));
    await expect(getTrip("t1")).rejects.toMatchObject({ message: API_CONNECTION_MESSAGE });
    fetchMock.mockImplementationOnce(() => Promise.reject(new TypeError("NetworkError when attempting to fetch resource.")));
    await expect(getTrip("t1")).rejects.toBeInstanceOf(ApiError);
  });

  it("says the same when a service behind the backend timed out or is down", async () => {
    for (const code of ["PLACES_UNAVAILABLE", "SERVICE_UNAVAILABLE"]) {
      fetchMock.mockImplementationOnce(() => respond({ error: { code, message: "We couldn't reach the places service." } }, 503));
      await expect(getTrip("t1")).rejects.toMatchObject({ message: API_CONNECTION_MESSAGE });
    }
  });

  it("keeps the backend's words for a rate limit and for capacity: they say when, or what to try instead", async () => {
    const said = [
      ["RATE_LIMITED", 429, "You've planned a lot of trips in the last hour. You can plan another in about 12 minutes."],
      ["AT_CAPACITY", 503, "We're at capacity for new cities today. Try one of these: Chicago, Rome."],
    ] as const;
    for (const [code, status, message] of said) {
      fetchMock.mockImplementationOnce(() => respond({ error: { code, message } }, status));
      await expect(getTrip("t1")).rejects.toMatchObject({ code, message });
    }
  });

  it("keeps a failed generation's own message: the plan couldn't be made, not the server couldn't be reached", async () => {
    fetchMock.mockImplementationOnce(() =>
      respond({ error: { code: "plan_generation_failed", message: PLAN_GENERATION_FAILED_MESSAGE } }, 502),
    );
    rememberTripVersion("t1", 3); // as loading the trip does, before anything edits it
    const err = await generateTripPlan("t1").catch((e: unknown) => e);
    expect(isPlanGenerationFailed(err)).toBe(true);
    expect(err).toMatchObject({ status: 502, message: "We couldn't generate your plan. Try again." });
  });

  it("keeps other errors as the backend wrote them", async () => {
    fetchMock.mockImplementationOnce(() => respond({ error: { code: "TRIP_NOT_FOUND", message: "Trip not found" } }, 404));
    await expect(getTrip("t1")).rejects.toMatchObject({ message: "Trip not found" });
  });
});

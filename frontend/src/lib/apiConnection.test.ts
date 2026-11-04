import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { API_CONNECTION_MESSAGE, ApiError, getTrip } from "@/lib/api";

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

  it("says the same when a service behind the backend timed out or is over its limits", async () => {
    for (const code of ["PLACES_UNAVAILABLE", "SERVICE_UNAVAILABLE", "RATE_LIMITED"]) {
      fetchMock.mockImplementationOnce(() => respond({ error: { code, message: "We couldn't reach the places service." } }, 503));
      await expect(getTrip("t1")).rejects.toMatchObject({ message: API_CONNECTION_MESSAGE });
    }
  });

  it("keeps other errors as the backend wrote them", async () => {
    fetchMock.mockImplementationOnce(() => respond({ error: { code: "TRIP_NOT_FOUND", message: "Trip not found" } }, 404));
    await expect(getTrip("t1")).rejects.toMatchObject({ message: "Trip not found" });
  });
});

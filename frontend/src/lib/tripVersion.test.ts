import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  currentTripVersion,
  getTrip,
  isTripConflict,
  onTripConflict,
  rememberTripVersion,
  savePlanDays,
  updateTripName,
} from "@/lib/api";

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null } }));

function trip(id: string, version: number) {
  return { id, version, name: "Rome" };
}

function respond(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

describe("trip versions", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("remembers the version a read returns and sends it with the next edit", async () => {
    fetchMock.mockImplementationOnce(() => respond(trip("t-send", 4)));
    await getTrip("t-send");
    expect(currentTripVersion("t-send")).toBe(4);

    fetchMock.mockImplementationOnce(() => respond(trip("t-send", 5)));
    await updateTripName("t-send", "Roma");
    expect(fetchMock.mock.calls[1][0]).toContain("/trips/t-send/name?expectedVersion=4");
    expect(currentTripVersion("t-send")).toBe(5);
  });

  it("chained plan saves each send the version the previous one returned", async () => {
    rememberTripVersion("t-chain", 1);
    fetchMock
      .mockImplementationOnce(() => respond({ days: [], version: 2 }))
      .mockImplementationOnce(() => respond({ days: [], version: 3 }));
    await savePlanDays("t-chain", []);
    await savePlanDays("t-chain", []);
    expect(fetchMock.mock.calls[0][0]).toContain("expectedVersion=1");
    expect(fetchMock.mock.calls[1][0]).toContain("expectedVersion=2");
    expect(currentTripVersion("t-chain")).toBe(3);
  });

  it("never goes back to an older version", () => {
    rememberTripVersion("t-old", 7);
    rememberTripVersion("t-old", 3);
    expect(currentTripVersion("t-old")).toBe(7);
  });

  it("refuses to edit a trip it hasn't loaded, without calling the backend", async () => {
    await expect(updateTripName("t-never-loaded", "x")).rejects.toMatchObject({ code: "expected_version_required" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("a 409 trip_conflict takes the current version, tells listeners, and is not retried", async () => {
    rememberTripVersion("t-409", 2);
    const heard: string[] = [];
    const off = onTripConflict((id) => heard.push(id));
    fetchMock.mockImplementationOnce(() =>
      respond({ error: { code: "trip_conflict", message: "This trip was just updated by someone else.", currentVersion: 5 } }, 409),
    );
    const err = await updateTripName("t-409", "Mine").catch((e: unknown) => e);
    off();
    expect(isTripConflict(err)).toBe(true);
    expect((err as ApiError).currentVersion).toBe(5);
    expect(currentTripVersion("t-409")).toBe(5);
    expect(heard).toEqual(["t-409"]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

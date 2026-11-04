import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PersonalPlan } from "@/lib/personalPlans";
import { usePersonalPlans } from "@/lib/usePersonalPlans";

const api = vi.hoisted(() => ({
  fetchPersonalPlans: vi.fn(),
  createPersonalPlan: vi.fn(),
  savePersonalPlan: vi.fn(),
  deletePersonalPlan: vi.fn(),
}));
vi.mock("@/lib/personalPlans", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/personalPlans")>()), ...api }));

const plan = (day: string, stopChanged = false): PersonalPlan => ({
  dayId: day, stopName: "Rome", groupStopName: stopChanged ? "Florence" : "Rome", stopChanged, activities: [], updatedAt: "",
});

beforeEach(() => Object.values(api).forEach((fn) => fn.mockReset()));

describe("usePersonalPlans", () => {
  it("fetches again when the trip's version moves, so a regeneration updates the note and drops removed days", async () => {
    api.fetchPersonalPlans.mockResolvedValueOnce([plan("2026-11-02"), plan("2026-11-03")]);
    const { result, rerender } = renderHook(({ v }) => usePersonalPlans("t1", true, v), { initialProps: { v: 1 } });
    await waitFor(() => expect(result.current.planFor("2026-11-03")).not.toBeNull());

    api.fetchPersonalPlans.mockResolvedValueOnce([plan("2026-11-02", true)]);
    rerender({ v: 2 });
    await waitFor(() => expect(result.current.planFor("2026-11-02")?.stopChanged).toBe(true));
    expect(result.current.planFor("2026-11-03")).toBeNull();
    expect(api.fetchPersonalPlans).toHaveBeenCalledTimes(2);
  });

  it("never fetches for someone who isn't on the trip", () => {
    const { result } = renderHook(() => usePersonalPlans("t1", false, 1));
    expect(result.current.enabled).toBe(false);
    expect(api.fetchPersonalPlans).not.toHaveBeenCalled();
  });

  it("reads again after a running save instead of over it", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan("2026-11-02")]);
    const { result, rerender } = renderHook(({ v }) => usePersonalPlans("t1", true, v), { initialProps: { v: 1 } });
    await waitFor(() => expect(result.current.planFor("2026-11-02")).not.toBeNull());

    let finish: (p: PersonalPlan) => void = () => {};
    api.savePersonalPlan.mockReturnValue(new Promise<PersonalPlan>((resolve) => (finish = resolve)));
    let saving: Promise<boolean> = Promise.resolve(false);
    act(() => { saving = result.current.save("2026-11-02", []); });
    rerender({ v: 2 }); // a live bump arrives mid-save
    expect(api.fetchPersonalPlans).toHaveBeenCalledTimes(1);
    await act(async () => { finish(plan("2026-11-02")); await saving; });
    await waitFor(() => expect(api.fetchPersonalPlans).toHaveBeenCalledTimes(2));
  });
});

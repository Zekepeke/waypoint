import { beforeEach, describe, expect, it, vi } from "vitest";

import * as assistant from "@/lib/assistant";
import {
  cachedConversations,
  clearAssistantCache,
  loadConversations,
  prefetchConversations,
  storeConversations,
} from "@/lib/assistantCache";

const signedIn = vi.hoisted(() => ({ currentUser: { uid: "u1" } as { uid: string } | null }));
vi.mock("@/lib/firebase", () => ({ auth: signedIn }));
vi.mock("@/lib/assistant", () => ({ listConversations: vi.fn(), getConversation: vi.fn() }));

const api = vi.mocked(assistant);
const dinner = { id: "c1", title: "Dinner plans", createdAt: "", updatedAt: "", messageCount: 2, questionCount: 1 };

beforeEach(() => {
  clearAssistantCache();
  localStorage.clear();
  vi.clearAllMocks();
  signedIn.currentUser = { uid: "u1" };
});

describe("assistantCache", () => {
  it("keeps the list across a reload, so the chat can show it before any request returns", async () => {
    api.listConversations.mockResolvedValue([dinner]);
    await loadConversations("trip-1");
    clearAssistantCache(); // a reload: memory is gone, localStorage isn't
    expect(cachedConversations("trip-1")).toEqual([dinner]);
  });

  it("still refreshes a stored list when the page prefetches", async () => {
    storeConversations("trip-1", [dinner]);
    clearAssistantCache();
    api.listConversations.mockResolvedValue([{ ...dinner, title: "Day 2 dinner" }]);
    prefetchConversations("trip-1");
    expect(cachedConversations("trip-1")?.[0].title).toBe("Dinner plans"); // shown meanwhile
    await vi.waitFor(() => expect(cachedConversations("trip-1")?.[0].title).toBe("Day 2 dinner"));
  });

  it("keeps each member's conversations to themselves", async () => {
    api.listConversations.mockResolvedValue([dinner]);
    await loadConversations("trip-1");
    signedIn.currentUser = { uid: "u2" };
    expect(cachedConversations("trip-1")).toBeUndefined();
  });

  it("doesn't let an older request overwrite a rename made meanwhile", async () => {
    let respond: (list: (typeof dinner)[]) => void = () => undefined;
    api.listConversations.mockReturnValue(new Promise((resolve) => (respond = resolve)));
    const pending = loadConversations("trip-1");
    storeConversations("trip-1", [{ ...dinner, title: "Renamed" }]);
    respond([dinner]);
    await pending;
    expect(cachedConversations("trip-1")?.[0].title).toBe("Renamed");
  });
});

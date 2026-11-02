import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AssistantPanel from "@/components/assistant/AssistantPanel";
import * as assistant from "@/lib/assistant";
import { clearAssistantCache, prefetchConversations } from "@/lib/assistantCache";
import type { AssistantMessage, AssistantStreamHandlers } from "@/lib/assistant";

vi.mock("@/lib/assistant", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistant")>();
  return {
    ...real,
    listConversations: vi.fn(),
    createConversation: vi.fn(),
    getConversation: vi.fn(),
    renameConversation: vi.fn(),
    deleteConversation: vi.fn(),
    streamAssistantMessage: vi.fn(),
  };
});

const api = vi.mocked(assistant);

const conversation = {
  id: "c1",
  title: "",
  createdAt: "2026-10-26T10:00:00Z",
  updatedAt: "2026-10-26T10:00:00Z",
  messageCount: 0,
  questionCount: 0,
};

function answer(content: string): AssistantMessage {
  return { id: "m2", seq: 1, role: "assistant", content, createdAt: "2026-10-26T10:00:01Z" };
}

function renderPanel(overrides: Partial<React.ComponentProps<typeof AssistantPanel>> = {}) {
  const props = {
    tripId: "trip-1",
    onClose: vi.fn(),
    canOpenPlace: (id: string) => id === "p_rodin",
    onOpenPlace: vi.fn(),
    ...overrides,
  };
  render(<AssistantPanel {...props} />);
  return props;
}

beforeEach(() => {
  clearAssistantCache();
  vi.clearAllMocks();
  api.listConversations.mockResolvedValue([]);
  api.createConversation.mockResolvedValue(conversation);
});

describe("AssistantPanel", () => {
  it("opens on a new conversation with suggested questions that are asked as soon as they're tapped", async () => {
    api.streamAssistantMessage.mockImplementationOnce(async (_t, _c, _q, handlers: AssistantStreamHandlers) => {
      handlers.onDone(answer("Day 2 looks sunny, around 18°C."), {
        promptTokens: 1, cachedTokens: 0, completionTokens: 1, model: "m", latencyMs: 1,
      });
    });
    renderPanel();
    expect(screen.getByRole("heading", { name: "Ask about this trip" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "What's the weather on day 2?" }));
    expect(api.streamAssistantMessage).toHaveBeenCalledWith(
      "trip-1", "c1", "What's the weather on day 2?", expect.anything(), expect.anything(), []);
    expect(await screen.findByText("Day 2 looks sunny, around 18°C.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Ask about this trip" })).toHaveValue(""); // nothing left to send
  });

  it("streams an answer, shows lookups while they run, and links places to the trip page", async () => {
    let finish: (() => void) | undefined;
    api.streamAssistantMessage.mockImplementation(async (_trip, _id, _q, handlers: AssistantStreamHandlers) => {
      handlers.onToolStart({ callId: "t1", name: "get_day", label: "Checking day 3" });
      await new Promise<void>((resolve) => {
        finish = resolve;
      });
      handlers.onToolEnd({ callId: "t1", name: "get_day", ok: true });
      handlers.onDone(answer("Your first stop is [[place:p_rodin|Musée Rodin]] at 10:00."), {
        promptTokens: 1, cachedTokens: 0, completionTokens: 1, model: "m", latencyMs: 1,
      });
    });
    const props = renderPanel();

    await userEvent.type(screen.getByRole("textbox", { name: "Ask about this trip" }), "First stop on day 3?{Enter}");

    expect(await screen.findByText(/Checking day 3/)).toBeInTheDocument();
    expect(api.createConversation).toHaveBeenCalledWith("trip-1");
    expect(api.streamAssistantMessage).toHaveBeenCalledWith("trip-1", "c1", "First stop on day 3?", expect.anything(), expect.anything(), []);
    finish?.();
    const link = await screen.findByRole("button", { name: "Musée Rodin" });
    await userEvent.click(link);
    expect(props.onOpenPlace).toHaveBeenCalledWith("p_rodin");
    expect(screen.getByText("First stop on day 3?")).toBeInTheDocument();
  });

  it("keeps the question after a failure and retries it without retyping", async () => {
    api.streamAssistantMessage.mockImplementationOnce(async (_t, _c, _q, handlers: AssistantStreamHandlers) => {
      handlers.onError({ code: "ASSISTANT_BUSY", message: "The assistant is busy right now.", retryable: true });
    });
    renderPanel();
    const box = screen.getByRole("textbox", { name: "Ask about this trip" });
    await userEvent.type(box, "What's on day 2?{Enter}");

    expect(await screen.findByRole("alert")).toHaveTextContent("The assistant is busy right now.");
    expect(box).toHaveValue("What's on day 2?");

    api.streamAssistantMessage.mockImplementationOnce(async (_t, _c, _q, handlers: AssistantStreamHandlers) => {
      handlers.onDone(answer("Day 2 starts at the Eiffel Tower."), {
        promptTokens: 1, cachedTokens: 0, completionTokens: 1, model: "m", latencyMs: 1,
      });
    });
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Day 2 starts at the Eiffel Tower.")).toBeInTheDocument();
    expect(api.streamAssistantMessage).toHaveBeenLastCalledWith("trip-1", "c1", "What's on day 2?", expect.anything(), expect.anything(), []);
  });

  it("opens an earlier conversation from the switcher", async () => {
    api.listConversations.mockResolvedValue([{ ...conversation, title: "Dinner plans", messageCount: 4, questionCount: 1 }]);
    api.getConversation.mockResolvedValue({
      conversation,
      messages: [
        { id: "m1", seq: 0, role: "user", content: "Where's dinner?", createdAt: "" },
        { id: "m2", seq: 3, role: "assistant", content: "Dinner Place at 19:00.", createdAt: "" },
      ],
    });
    renderPanel();
    // The "new" button is always available, even on a conversation that's already new.
    expect(screen.getByRole("button", { name: /New conversation/ })).toBeEnabled();
    await userEvent.click(await screen.findByRole("button", { name: /Past conversations/ }));
    const list = screen.getByRole("list", { name: "Past conversations" });
    expect(list.textContent).toBe("Dinner plans"); // titles only: no counts, no "new" entry
    await userEvent.click(screen.getByRole("button", { name: "Dinner plans" }));
    expect(await screen.findByText("Dinner Place at 19:00.")).toBeInTheDocument();
    expect(api.getConversation).toHaveBeenCalledWith("trip-1", "c1");
    expect(screen.getByRole("button", { name: /New conversation/ })).toBeEnabled();
  });

  it("renames a conversation from its pencil in the list", async () => {
    api.listConversations.mockResolvedValue([{ ...conversation, title: "Dinner plans", messageCount: 4, questionCount: 1 }]);
    api.renameConversation.mockResolvedValue({ ...conversation, title: "Day 2 dinner", messageCount: 4, questionCount: 1 });
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: /Past conversations/ }));
    await userEvent.click(screen.getByRole("button", { name: "Rename Dinner plans" }));
    const box = screen.getByRole("textbox", { name: "Conversation name" });
    await userEvent.clear(box);
    await userEvent.type(box, "Day 2 dinner{Enter}");
    expect(api.renameConversation).toHaveBeenCalledWith("trip-1", "c1", "Day 2 dinner");
    expect(await screen.findByRole("button", { name: "Day 2 dinner" })).toBeInTheDocument();
  });

  it("asks in its own dialog before deleting, and Escape there keeps the assistant open", async () => {
    const confirmSpy = vi.spyOn(window, "confirm");
    api.listConversations.mockResolvedValue([{ ...conversation, title: "Dinner plans", messageCount: 4, questionCount: 1 }]);
    api.deleteConversation.mockResolvedValue(undefined);
    const props = renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: /Past conversations/ }));
    await userEvent.click(screen.getByRole("button", { name: "Delete Dinner plans" }));

    const dialog = await screen.findByRole("dialog", { name: "Delete this conversation?" });
    expect(dialog).toHaveTextContent("“Dinner plans” and its messages will be deleted.");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Delete this conversation?" })).toBeNull());
    expect(props.onClose).not.toHaveBeenCalled();
    expect(api.deleteConversation).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: /Past conversations/ }));
    await userEvent.click(screen.getByRole("button", { name: "Delete Dinner plans" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(api.deleteConversation).toHaveBeenCalledWith("trip-1", "c1");
    expect(confirmSpy).not.toHaveBeenCalled(); // no browser pop-up
  });

  it("lists past conversations the trip page prefetched as soon as it opens", async () => {
    api.listConversations.mockResolvedValue([{ ...conversation, title: "Dinner plans", messageCount: 4, questionCount: 1 }]);
    prefetchConversations("trip-1");
    await waitFor(() => expect(api.listConversations).toHaveBeenCalledTimes(1));
    await Promise.resolve();
    renderPanel();
    // Synchronously there: no wait for a request on opening.
    expect(screen.getByRole("button", { name: /Past conversations/ })).toBeInTheDocument();
  });

  it("opens a conversation loaded ahead (on hover) without a loading state", async () => {
    api.listConversations.mockResolvedValue([{ ...conversation, title: "Dinner plans", messageCount: 4, questionCount: 1 }]);
    api.getConversation.mockResolvedValue({
      conversation,
      messages: [{ id: "m2", seq: 1, role: "assistant", content: "Dinner Place at 19:00.", createdAt: "" }],
    });
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: /Past conversations/ }));
    await userEvent.hover(screen.getByRole("button", { name: "Dinner plans" }));
    await waitFor(() => expect(api.getConversation).toHaveBeenCalledTimes(1));
    await Promise.resolve();
    await userEvent.click(screen.getByRole("button", { name: "Dinner plans" }));
    expect(screen.getByText("Dinner Place at 19:00.")).toBeInTheDocument();
    expect(screen.queryByText("Loading conversation…")).toBeNull();
  });

  it("closes on Escape", async () => {
    const props = renderPanel();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(props.onClose).toHaveBeenCalled());
  });
});

describe("AssistantPanel's size", () => {
  it("offers a larger view, and Escape goes back to the usual size before closing", async () => {
    const onToggleExpanded = vi.fn();
    const { onClose } = renderPanel({ expanded: true, onToggleExpanded });
    const toggle = screen.getByRole("button", { name: "Make the assistant smaller" });
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(toggle);
    expect(onToggleExpanded).toHaveBeenCalledTimes(1);
    await userEvent.keyboard("{Escape}");
    expect(onToggleExpanded).toHaveBeenCalledTimes(2);
    expect(onClose).not.toHaveBeenCalled();
  });

  it("closes on Escape at its usual size, and has no size button when the page can't resize it", async () => {
    const { onClose } = renderPanel();
    expect(screen.queryByRole("button", { name: /Make the assistant/ })).not.toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });
});

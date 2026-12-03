import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AssistantPanel, { type AssistantPanelHandle } from "@/components/assistant/AssistantPanel";
import ChangeSetCard from "@/components/assistant/ChangeSetCard";
import * as assistant from "@/lib/assistant";
import { API_CONNECTION_CODE, ApiError } from "@/lib/api";
import { clearAssistantCache } from "@/lib/assistantCache";
import type { AssistantChangeSet, AssistantMessage, AssistantStreamHandlers } from "@/lib/assistant";

vi.mock("@/lib/assistant", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistant")>();
  return {
    ...real,
    listConversations: vi.fn(),
    createConversation: vi.fn(),
    getConversation: vi.fn(),
    streamAssistantMessage: vi.fn(),
    applyAssistantChange: vi.fn(),
    discardAssistantChange: vi.fn(),
    undoAssistantChange: vi.fn(),
  };
});

const api = vi.mocked(assistant);

const relaxDay1: AssistantChangeSet = {
  id: "a".repeat(32),
  status: "pending",
  summary: ["Make day 1 more relaxed: drop Musée d'Orsay"],
  preview: {
    days: [
      {
        date: "2026-11-02",
        dayNumber: 1,
        stopName: "Paris",
        before: [
          { placeId: "p_louvre", name: "Louvre Museum", category: "museum", start: "09:00", end: "11:30", isMeal: false, mustVisit: true },
          { placeId: "p_orsay", name: "Musée d'Orsay", category: "museum", start: "15:00", end: "17:00", isMeal: false, mustVisit: false, change: "removed" },
        ],
        after: [
          { placeId: "p_louvre", name: "Louvre Museum", category: "museum", start: "09:00", end: "11:30", isMeal: false, mustVisit: true },
        ],
      },
    ],
    fields: [],
  },
  createdAt: "2026-10-30T10:00:00Z",
};

function proposal(): AssistantMessage {
  return {
    id: "m2", seq: 1, role: "assistant", content: "I've drafted a lighter day 1.", createdAt: "2026-10-30T10:00:01Z",
    change: relaxDay1,
  };
}

async function askAndGetProposal(props: Partial<React.ComponentProps<typeof AssistantPanel>> = {}) {
  api.streamAssistantMessage.mockImplementationOnce(async (_t, _c, _q, handlers: AssistantStreamHandlers) => {
    handlers.onDone(proposal(), { promptTokens: 1, cachedTokens: 0, completionTokens: 1, model: "m", latencyMs: 1 });
  });
  const all = {
    tripId: "trip-1", onClose: vi.fn(), canOpenPlace: () => false, onOpenPlace: vi.fn(), canEdit: true, ...props,
  };
  render(<AssistantPanel {...all} />);
  await userEvent.type(screen.getByRole("textbox", { name: "Ask about this trip" }), "Relax day 1{Enter}");
  await screen.findByText("Make day 1 more relaxed: drop Musée d'Orsay");
  return all;
}

beforeEach(() => {
  clearAssistantCache();
  vi.clearAllMocks();
  api.listConversations.mockResolvedValue([]);
  api.createConversation.mockResolvedValue({
    id: "c1", title: "", createdAt: "2026-10-30T10:00:00Z", updatedAt: "2026-10-30T10:00:00Z", messageCount: 0,
    questionCount: 0,
  });
});

describe("ChangeSetCard", () => {
  it("offers Apply and Discard only while pending, and only to members who can edit", () => {
    const { rerender } = render(
      <ChangeSetCard change={relaxDay1} deciding={null} error={null} canDecide onApply={vi.fn()} onDiscard={vi.fn()} />,
    );
    expect(screen.getByRole("button", { name: "Apply change" })).toBeInTheDocument();
    expect(screen.getByText("Nothing changes until you apply it.")).toBeInTheDocument();

    rerender(
      <ChangeSetCard change={relaxDay1} deciding={null} error={null} canDecide={false} onApply={vi.fn()} onDiscard={vi.fn()} />,
    );
    expect(screen.queryByRole("button", { name: "Apply change" })).not.toBeInTheDocument();

    rerender(
      <ChangeSetCard change={{ ...relaxDay1, status: "applied" }} deciding={null} error={null} canDecide
        onApply={vi.fn()} onDiscard={vi.fn()} />,
    );
    expect(screen.getByText("Applied")).toBeInTheDocument();
    expect(screen.getByTestId("change-record")).toHaveClass("opacity-60");
    expect(screen.queryByRole("button", { name: "Apply change" })).not.toBeInTheDocument();
  });

  it("shows what a pending change runs into, and still offers to apply it", () => {
    const warned = { ...relaxDay1, warnings: ["Louvre Museum is closed on Tuesdays (Hours: Mo,We-Su 09:00-18:00)."] };
    const { rerender } = render(
      <ChangeSetCard change={warned} deciding={null} error={null} canDecide onApply={vi.fn()} onDiscard={vi.fn()} />,
    );
    expect(screen.getByLabelText("Heads up")).toHaveTextContent("closed on Tuesdays");
    expect(screen.getByRole("button", { name: "Apply change" })).toBeInTheDocument();

    rerender(
      <ChangeSetCard change={{ ...warned, status: "applied" }} deciding={null} error={null} canDecide
        onApply={vi.fn()} onDiscard={vi.fn()} />,
    );
    expect(screen.queryByLabelText("Heads up")).not.toBeInTheDocument();
  });
});

describe("ChangeSetCard's day timeline", () => {
  it("shows each changed day with what's new and what leaves, and toggles the trip-page preview", async () => {
    const onPreview = vi.fn();
    const { rerender } = render(
      <ChangeSetCard change={relaxDay1} deciding={null} error={null} canDecide onApply={vi.fn()} onDiscard={vi.fn()}
        onPreview={onPreview} />,
    );
    expect(screen.getByText("Day 1 · Paris")).toBeInTheDocument();
    expect(screen.getByText("Musée d'Orsay")).toHaveClass("line-through");
    expect(screen.getByText("removed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Preview on trip" }));
    expect(onPreview).toHaveBeenCalled();

    rerender(
      <ChangeSetCard change={relaxDay1} deciding={null} error={null} canDecide onApply={vi.fn()} onDiscard={vi.fn()}
        onPreview={onPreview} previewing />,
    );
    expect(screen.getByRole("button", { name: "Hide preview" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("AssistantPanel with a proposed change", () => {
  it("applies it after saving pending edits, then tells the trip page", async () => {
    const order: string[] = [];
    const beforeApply = vi.fn(async () => {
      order.push("saved");
    });
    api.applyAssistantChange.mockImplementationOnce(async () => {
      order.push("applied");
      return { ...relaxDay1, status: "applied", appliedAt: "2026-10-30T10:01:00Z" };
    });
    const props = await askAndGetProposal({ beforeApply, onTripChanged: vi.fn() });

    await userEvent.click(screen.getByRole("button", { name: "Apply change" }));
    expect(await screen.findByText("Applied")).toBeInTheDocument();
    expect(order).toEqual(["saved", "applied"]);
    expect(api.applyAssistantChange).toHaveBeenCalledWith("trip-1", relaxDay1.id);
    expect(props.onTripChanged).toHaveBeenCalledWith(expect.objectContaining({ status: "applied" }));
  });

  it("discards it without touching the trip", async () => {
    api.discardAssistantChange.mockResolvedValueOnce({ ...relaxDay1, status: "discarded" });
    const props = await askAndGetProposal({ onTripChanged: vi.fn() });
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(await screen.findByText("Discarded")).toBeInTheDocument();
    expect(api.applyAssistantChange).not.toHaveBeenCalled();
    expect(props.onTripChanged).not.toHaveBeenCalled();
  });

  it("starts a trip-page preview, and ends it when the previewed change is applied from the page's banner", async () => {
    api.applyAssistantChange.mockResolvedValueOnce({ ...relaxDay1, status: "applied" });
    const ref = React.createRef<AssistantPanelHandle>();
    const onPreviewChange = vi.fn();
    await askAndGetProposal({ onPreviewChange, previewingId: null, ref });
    await userEvent.click(screen.getByRole("button", { name: "Preview on trip" }));
    expect(onPreviewChange).toHaveBeenLastCalledWith(relaxDay1);

    cleanup();
    clearAssistantCache();
    onPreviewChange.mockClear();
    await askAndGetProposal({ onPreviewChange, previewingId: relaxDay1.id, ref });
    await act(async () => {
      await ref.current?.decide(relaxDay1, "apply");
    });
    expect(await screen.findByText("Applied")).toBeInTheDocument();
    expect(onPreviewChange).toHaveBeenCalledWith(null);
  });

  it("keeps it pending and says why when the trip changed since it was proposed", async () => {
    api.applyAssistantChange.mockRejectedValueOnce(
      new ApiError(409, "CHANGE_STALE", "The trip changed after this was proposed, so it wasn't applied."),
    );
    await askAndGetProposal();
    await userEvent.click(screen.getByRole("button", { name: "Apply change" }));
    // Story 12: the card says the trip changed and offers to ask again (applying would be refused again).
    expect(await screen.findByRole("alert")).toHaveTextContent("This trip changed since this proposal.");
    await waitFor(() => expect(screen.getByRole("button", { name: "Re-propose" })).toBeEnabled());
  });

  // Applying a settings change plans the trip again, which can outlast the request: the card asks the stored
  // conversation how the change stands before calling it failed.
  const stored = (change: AssistantChangeSet) => ({
    conversation: {
      id: "c1", title: "Relax day 1", createdAt: "2026-10-30T10:00:00Z", updatedAt: "2026-10-30T10:01:00Z",
      messageCount: 2, questionCount: 1,
    },
    messages: [{ ...proposal(), change }],
  });
  const cutOff = () => new ApiError(0, API_CONNECTION_CODE, "API connection error. Try Again Later.");

  it("shows an apply whose request was cut off as applied when the server applied it", async () => {
    api.applyAssistantChange.mockRejectedValueOnce(cutOff());
    api.getConversation.mockResolvedValueOnce(stored({ ...relaxDay1, status: "applied" }));
    const { onTripChanged } = { onTripChanged: vi.fn() };
    await askAndGetProposal({ onTripChanged });
    await userEvent.click(screen.getByRole("button", { name: "Apply change" }));
    expect(await screen.findByRole("button", { name: "Undo" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(onTripChanged).toHaveBeenCalledWith(expect.objectContaining({ id: relaxDay1.id, status: "applied" }));
  });

  it("still says an apply failed when the request was cut off before it reached the server", async () => {
    api.applyAssistantChange.mockRejectedValueOnce(cutOff());
    api.getConversation.mockResolvedValueOnce(stored(relaxDay1));
    await askAndGetProposal();
    await userEvent.click(screen.getByRole("button", { name: "Apply change" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("API connection error");
    await waitFor(() => expect(screen.getByRole("button", { name: "Apply change" })).toBeEnabled());
  });
});


describe("Undo", () => {
  it("shows Undo on an applied change, kept out of the greyed record", () => {
    render(
      <ChangeSetCard change={{ ...relaxDay1, status: "applied" }} deciding={null} error={null} canDecide
        onApply={vi.fn()} onDiscard={vi.fn()} onUndo={vi.fn()} />,
    );
    const undo = screen.getByRole("button", { name: "Undo" });
    expect(screen.getByTestId("change-record")).not.toContainElement(undo);
  });

  it("undoes an applied change and tells the trip page, which highlights the stops put back", async () => {
    api.applyAssistantChange.mockResolvedValueOnce({ ...relaxDay1, status: "applied" });
    api.undoAssistantChange.mockResolvedValueOnce({ ...relaxDay1, status: "undone", undoneAt: "2026-10-30T10:02:00Z" });
    const props = await askAndGetProposal({ onTripChanged: vi.fn(), beforeApply: vi.fn(async () => undefined) });
    await userEvent.click(screen.getByRole("button", { name: "Apply change" }));
    await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Undone")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
    expect(props.beforeApply).toHaveBeenCalledTimes(2);
    expect(props.onTripChanged).toHaveBeenLastCalledWith(expect.objectContaining({ status: "undone" }));
    expect(assistant.changedPlaceIds({ ...relaxDay1, status: "undone" })).toEqual(["p_orsay"]);
    expect(assistant.changedPlaceIds({ ...relaxDay1, status: "applied" })).toEqual([]);
  });

  it("says why when the trip changed since it was applied", async () => {
    api.applyAssistantChange.mockResolvedValueOnce({ ...relaxDay1, status: "applied" });
    api.undoAssistantChange.mockRejectedValueOnce(
      new ApiError(409, "CHANGE_STALE", "The trip changed after this was applied, so undoing it would also undo the newer changes."),
    );
    await askAndGetProposal();
    await userEvent.click(screen.getByRole("button", { name: "Apply change" }));
    await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The trip changed since, so Undo isn't available."); // Story 12
    expect(screen.getByText("Applied")).toBeInTheDocument();
  });
});


describe("A settings change", () => {
  const pushBack: AssistantChangeSet = {
    ...relaxDay1,
    id: "b".repeat(32),
    summary: ["Change the dates to Mon Nov 9 - Wed Nov 11"],
    preview: { days: [], fields: [{ field: "dates", label: "Dates", before: "Mon Nov 2 - Wed Nov 4", after: "Mon Nov 9 - Wed Nov 11" }] },
    replans: true,
  };

  it("shows each setting before and after, says applying plans again, and has nothing to preview on the trip", () => {
    render(
      <ChangeSetCard change={pushBack} deciding={null} error={null} canDecide onApply={vi.fn()} onDiscard={vi.fn()}
        onPreview={vi.fn()} />,
    );
    expect(screen.getByText("Dates")).toBeInTheDocument();
    expect(screen.getByText("Mon Nov 2 - Wed Nov 4")).toHaveClass("line-through");
    expect(screen.getByText("Mon Nov 9 - Wed Nov 11")).toBeInTheDocument();
    expect(screen.getByText(/plans your itinerary again/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Preview on trip" })).not.toBeInTheDocument();
  });
});

describe("An answer written again", () => {
  it("drops the text streamed before a reset, so only the rewritten answer shows", async () => {
    let finish: (() => void) | undefined;
    api.streamAssistantMessage.mockImplementationOnce(async (_t, _c, _q, handlers: AssistantStreamHandlers) => {
      handlers.onDelta("Here's the draft change: Escribà.");
      handlers.onReset?.();
      handlers.onDelta("Proposed: Escribà instead.");
      await new Promise<void>((resolve) => {
        finish = resolve;
      });
      handlers.onDone(proposal(), { promptTokens: 1, cachedTokens: 0, completionTokens: 1, model: "m", latencyMs: 1 });
    });
    render(<AssistantPanel tripId="trip-1" onClose={vi.fn()} canOpenPlace={() => false} onOpenPlace={vi.fn()} canEdit />);
    await userEvent.type(screen.getByRole("textbox", { name: "Ask about this trip" }), "yes, draft it{Enter}");
    expect(await screen.findByText("Proposed: Escribà instead.")).toBeInTheDocument();
    expect(screen.queryByText(/Here's the draft change/)).not.toBeInTheDocument();
    await act(async () => finish?.());
  });
});

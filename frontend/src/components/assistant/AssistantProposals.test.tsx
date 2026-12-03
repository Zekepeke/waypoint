import { cleanup, render, screen, within } from "@testing-library/react";
import React from "react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AssistantPanel from "@/components/assistant/AssistantPanel";
import AssistantSteps, { CHECK_TOOL, stepFinished, stepStarted, type AssistantStep } from "@/components/assistant/AssistantSteps";
import ChangeSetCard from "@/components/assistant/ChangeSetCard";
import * as assistant from "@/lib/assistant";
import { ApiError } from "@/lib/api";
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
const USAGE = { promptTokens: 1, cachedTokens: 0, completionTokens: 1, model: "m", latencyMs: 1 };
const QUESTION = "Redo Saturday and add the symphony on Friday";

/** "Redo Saturday (relaxed, indoors) and add the symphony on Friday", as the API sends it (Story 12). */
const proposal: AssistantChangeSet = {
  id: "b".repeat(32),
  status: "pending",
  summary: ["Plan day 2 again (relaxed, indoors)", "Add Evening Symphony on day 1 at 19:30"],
  lines: [
    {
      kind: "replan", text: "Plan day 2 again (relaxed, indoors)", onDate: "2026-11-07", dayNumber: 2,
      pace: "relaxed", indoorOnly: true,
      reasons: [{ code: "regenerated", params: { pace: "relaxed", indoor_only: true } }],
    },
    {
      kind: "event", text: "Add Evening Symphony on day 1 at 19:30", onDate: "2026-11-06", dayNumber: 1,
      event: { title: "Evening Symphony", start: "19:30", end: "22:00", venue: "Symphony Hall", sample: true },
    },
  ],
  leftOut: ["Plan day 3 again (it also changes Sun Nov 8, which you didn't ask to change)"],
  preview: {
    days: [
      {
        date: "2026-11-07", dayNumber: 2, stopName: "Barcelona",
        before: [
          { placeId: "p_park", name: "Park Güell", category: "park", start: "10:00", end: "12:00", isMeal: false, mustVisit: true, source: "planner" },
          { placeId: "p_old", name: "Old Market", category: "market", start: "13:00", end: "14:00", isMeal: false, mustVisit: false, change: "removed", source: "planner" },
        ],
        after: [
          { placeId: "p_park", name: "Park Güell", category: "park", start: "10:00", end: "12:00", isMeal: false, mustVisit: true, source: "planner" },
          { placeId: "p_new", name: "Picasso Museum", category: "museum", start: "13:00", end: "15:00", isMeal: false, mustVisit: false, change: "added", source: "planner" },
          { placeId: null, name: "Jazz night", category: "event", start: "21:00", end: "23:00", isMeal: false, mustVisit: false, source: "pinned" },
        ],
      },
    ],
    fields: [],
  },
  createdAt: "2026-11-01T10:00:00Z",
};

function card(props: Partial<React.ComponentProps<typeof ChangeSetCard>> = {}) {
  return render(
    <ChangeSetCard change={proposal} deciding={null} error={null} canDecide onApply={vi.fn()} onDiscard={vi.fn()} {...props} />,
  );
}

beforeEach(() => {
  clearAssistantCache();
  vi.clearAllMocks();
  api.listConversations.mockResolvedValue([]);
  api.createConversation.mockResolvedValue({
    id: "c1", title: "", createdAt: "2026-11-01T10:00:00Z", updatedAt: "2026-11-01T10:00:00Z", messageCount: 0,
    questionCount: 0,
  });
});

afterEach(cleanup);

describe("the checklist", () => {
  const run = (events: Array<["start" | "end", string, string, string?, boolean?]>): AssistantStep[] =>
    events.reduce<AssistantStep[]>((steps, [kind, callId, name, label, ok]) =>
      kind === "start" ? stepStarted(steps, { callId, name, label }) : stepFinished(steps, { callId, name, ok }), []);

  it("shows each step running, then done or failed", () => {
    const steps = run([
      ["start", "a", "find_events", "Finding events Friday"],
      ["start", "b", "replan_day", "Replanning Saturday: relaxed, indoor only"],
      ["end", "a", "find_events", undefined, true],
      ["end", "b", "replan_day", undefined, false],
    ]);
    expect(steps.map((s) => [s.label, s.state])).toEqual([
      ["Finding events Friday", "done"],
      ["Replanning Saturday: relaxed, indoor only", "failed"],
    ]);
    render(<AssistantSteps steps={run([["start", "a", "find_events", "Finding events Friday"]])} />);
    const row = screen.getByText("Finding events Friday").closest("li");
    expect(row).toHaveAttribute("data-state", "running");
    expect(row?.querySelector(".wp-spinner")).not.toBeNull();
  });

  it("shows the proposal check once however often it runs: fixed after a repair, or part left out", () => {
    const fixed = run([
      ["start", `${CHECK_TOOL}-1`, CHECK_TOOL, "Checking the proposal"], ["end", `${CHECK_TOOL}-1`, CHECK_TOOL, undefined, false],
      ["start", `${CHECK_TOOL}-2`, CHECK_TOOL, "Checking the proposal"], ["end", `${CHECK_TOOL}-2`, CHECK_TOOL, undefined, true],
    ]);
    expect(fixed.map((s) => [s.label, s.state])).toEqual([["Checking the proposal", "fixed"]]);
    const dropped = run([
      ["start", `${CHECK_TOOL}-1`, CHECK_TOOL, "Checking the proposal"], ["end", `${CHECK_TOOL}-1`, CHECK_TOOL, undefined, false],
    ]);
    render(<AssistantSteps steps={dropped} />);
    expect(screen.getByText("part left out")).toBeInTheDocument();
  });

  it("stays under the reply once the answer is done", async () => {
    api.streamAssistantMessage.mockImplementationOnce(async (_t, _c, _q, handlers: AssistantStreamHandlers) => {
      handlers.onToolStart({ callId: "a", name: "find_events", label: "Finding events Friday" });
      handlers.onToolEnd({ callId: "a", name: "find_events", ok: true });
      handlers.onToolStart({ callId: `${CHECK_TOOL}-1`, name: CHECK_TOOL, label: "Checking the proposal" });
      handlers.onToolEnd({ callId: `${CHECK_TOOL}-1`, name: CHECK_TOOL, ok: true });
      handlers.onDone({ id: "m2", seq: 1, role: "assistant", content: "Two events that night.", createdAt: "x" }, USAGE);
    });
    render(<AssistantPanel tripId="trip-1" onClose={vi.fn()} canOpenPlace={() => false} onOpenPlace={vi.fn()} canEdit />);
    await userEvent.type(screen.getByRole("textbox", { name: "Ask about this trip" }), "Events Friday?{Enter}");
    const steps = await screen.findByRole("list", { name: "What the assistant did" });
    expect(within(steps).getAllByRole("listitem").map((li) => li.getAttribute("data-state"))).toEqual(["done", "done"]);
    expect(within(steps).getByText("Checking the proposal")).toBeInTheDocument();
  });
});

describe("the proposal card", () => {
  it("lists each change with its settings, reasons, time and venue, and marks sample events", () => {
    card();
    const changes = screen.getByRole("list", { name: "Changes in this proposal" });
    expect(within(changes).getByText("Replan Saturday, day 2")).toBeInTheDocument();
    expect(within(changes).getByText("Relaxed")).toBeInTheDocument();
    expect(within(changes).getByText("Indoor only")).toBeInTheDocument();
    expect(within(changes).getByText("Day rebuilt at a relaxed pace, indoors only.")).toBeInTheDocument();
    expect(within(changes).getByText("Add Evening Symphony")).toBeInTheDocument();
    expect(within(changes).getByText("Sample")).toBeInTheDocument();
    expect(within(changes).getByText("Friday, day 1, 7:30 PM to 10 PM at Symphony Hall")).toBeInTheDocument();
  });

  it("marks what a replanned day kept, and says what couldn't be included", () => {
    card();
    const park = screen.getByText("Park Güell").closest("li");
    const jazz = screen.getByText("Jazz night").closest("li");
    expect(park).toHaveTextContent("kept");
    expect(jazz).toHaveTextContent("kept");
    expect(screen.getByText("Picasso Museum").closest("li")).toHaveTextContent("new");
    expect(screen.getByLabelText("Left out")).toHaveTextContent(
      "I couldn't include Plan day 3 again (it also changes Sun Nov 8, which you didn't ask to change).");
  });

  it("offers Apply and Cancel to owners and editors only", () => {
    const { rerender } = card();
    expect(screen.getByRole("button", { name: "Apply change" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    rerender(<ChangeSetCard change={proposal} deciding={null} error={null} canDecide={false} onApply={vi.fn()} onDiscard={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Apply change" })).not.toBeInTheDocument();
  });

  it("says the trip changed and offers Re-propose (to owners and editors only) instead of Apply", () => {
    const onRepropose = vi.fn();
    const { rerender } = card({ stale: true, onRepropose });
    expect(screen.getByText("This trip changed since this proposal.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Apply change" })).not.toBeInTheDocument();
    screen.getByRole("button", { name: "Re-propose" }).click();
    expect(onRepropose).toHaveBeenCalledOnce();
    rerender(<ChangeSetCard change={proposal} deciding={null} error={null} canDecide={false} onApply={vi.fn()}
      onDiscard={vi.fn()} stale onRepropose={onRepropose} />);
    expect(screen.getByText("This trip changed since this proposal.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Re-propose" })).not.toBeInTheDocument();
  });
});

describe("applying a proposal in the chat", () => {
  async function propose(canEdit = true) {
    api.streamAssistantMessage.mockImplementationOnce(async (_t, _c, _q, handlers: AssistantStreamHandlers) => {
      const answer: AssistantMessage = {
        id: "m2", seq: 1, role: "assistant", content: "I'd redo Saturday and add the symphony.", createdAt: "x",
        change: proposal,
      };
      handlers.onDone(answer, USAGE);
    });
    render(<AssistantPanel tripId="trip-1" onClose={vi.fn()} canOpenPlace={() => false} onOpenPlace={vi.fn()}
      canEdit={canEdit} onTripChanged={vi.fn()} />);
    await userEvent.type(screen.getByRole("textbox", { name: "Ask about this trip" }), `${QUESTION}{Enter}`);
    await screen.findByText("Replan Saturday, day 2");
  }

  it("shows an Undo toast after Apply, and says when Undo isn't available any more", async () => {
    await propose();
    api.applyAssistantChange.mockResolvedValueOnce({ ...proposal, status: "applied" });
    await userEvent.click(screen.getByRole("button", { name: "Apply change" }));
    const toast = await screen.findByRole("status");
    expect(toast).toHaveTextContent("Change applied.");

    api.undoAssistantChange.mockRejectedValueOnce(new ApiError(409, "CHANGE_STALE", "The trip changed after this was applied."));
    await userEvent.click(within(toast).getByRole("button", { name: "Undo the change just applied" }));
    expect(await screen.findAllByText("The trip changed since, so Undo isn't available.")).not.toHaveLength(0);
    expect(api.undoAssistantChange).toHaveBeenCalledWith("trip-1", proposal.id);
  });

  it("on a stale proposal, Re-propose sends the same message again against the trip as it is", async () => {
    await propose();
    api.applyAssistantChange.mockRejectedValueOnce(new ApiError(409, "CHANGE_STALE", "The trip changed after this was proposed."));
    await userEvent.click(screen.getByRole("button", { name: "Apply change" }));
    expect(await screen.findByText("This trip changed since this proposal.")).toBeInTheDocument();
    expect(screen.queryByText("The trip changed after this was proposed.")).not.toBeInTheDocument();

    api.discardAssistantChange.mockResolvedValueOnce({ ...proposal, status: "discarded" });
    api.streamAssistantMessage.mockImplementationOnce(async (_t, _c, _q, handlers: AssistantStreamHandlers) => {
      handlers.onDone({ id: "m4", seq: 3, role: "assistant", content: "Here's an up-to-date proposal.", createdAt: "y" }, USAGE);
    });
    await userEvent.click(screen.getByRole("button", { name: "Re-propose" }));
    expect(await screen.findByText("Here's an up-to-date proposal.")).toBeInTheDocument();
    expect(api.discardAssistantChange).toHaveBeenCalledWith("trip-1", proposal.id);
    expect(api.streamAssistantMessage).toHaveBeenLastCalledWith("trip-1", "c1", QUESTION, expect.anything(),
      expect.anything(), []);
  });

  it("viewers see the proposal but no Apply", async () => {
    await propose(false);
    expect(screen.queryByRole("button", { name: "Apply change" })).not.toBeInTheDocument();
  });
});

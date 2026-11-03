import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AssistantPanel from "@/components/assistant/AssistantPanel";
import ChangeSetCard from "@/components/assistant/ChangeSetCard";
import { ApiError } from "@/lib/api";
import * as assistant from "@/lib/assistant";
import { clearAssistantCache } from "@/lib/assistantCache";
import type { AssistantAttachment, AssistantChangeSet, AssistantStreamHandlers } from "@/lib/assistant";

vi.mock("@/lib/assistant", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistant")>();
  return {
    ...real,
    listConversations: vi.fn(),
    createConversation: vi.fn(),
    getConversation: vi.fn(),
    streamAssistantMessage: vi.fn(),
    uploadAttachment: vi.fn(),
  };
});

const api = vi.mocked(assistant);

const dinner: AssistantAttachment = {
  id: "f".repeat(32),
  filename: "septime.ics",
  kind: "calendar",
  size: 420,
  items: [{ kind: "event", title: "Dinner at Septime", date: "2026-11-03", start: "19:30", end: "21:15", place: "Septime" }],
};

function file(name: string, type: string, size = 100): File {
  const made = new File(["x"], name, { type });
  Object.defineProperty(made, "size", { value: size });
  return made;
}

function renderPanel() {
  render(<AssistantPanel tripId="trip-1" onClose={vi.fn()} canOpenPlace={() => false} onOpenPlace={vi.fn()} />);
}

beforeEach(() => {
  clearAssistantCache();
  vi.clearAllMocks();
  api.listConversations.mockResolvedValue([]);
  api.createConversation.mockResolvedValue({
    id: "c1", title: "", createdAt: "2026-11-02T10:00:00Z", updatedAt: "2026-11-02T10:00:00Z",
    messageCount: 0, questionCount: 0,
  });
});

describe("Sharing files with the assistant", () => {
  it("sends a picked file, shows its progress, and asks with it even without a question", async () => {
    let finishUpload: ((value: AssistantAttachment) => void) | undefined;
    api.uploadAttachment.mockImplementation((_trip, _file, onProgress) => {
      onProgress?.(0.4);
      return new Promise((resolve) => {
        finishUpload = resolve;
      });
    });
    api.streamAssistantMessage.mockImplementationOnce(async (_t, _c, _q, handlers: AssistantStreamHandlers) => {
      handlers.onDone({ id: "m2", seq: 1, role: "assistant", content: "Dinner at Septime, day 2 at 19:30.",
        createdAt: "2026-11-02T10:00:01Z" }, { promptTokens: 1, cachedTokens: 0, completionTokens: 1, model: "m",
        latencyMs: 1 });
    });
    renderPanel();

    await userEvent.upload(screen.getByTestId("file-picker"), file("septime.ics", "text/calendar"));
    expect(api.uploadAttachment).toHaveBeenCalledWith("trip-1", expect.any(File), expect.any(Function), expect.anything());
    expect(screen.getByLabelText("Sending septime.ics")).toHaveTextContent("40%");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled(); // waits for the file to be read

    finishUpload?.(dinner);
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(api.streamAssistantMessage).toHaveBeenCalledWith(
      "trip-1", "c1", "", expect.anything(), expect.anything(), [dinner.id]);
    expect(await screen.findByText("Dinner at Septime, day 2 at 19:30.")).toBeInTheDocument();
    // The question shows the file it carried, and the box is empty again.
    expect(screen.getByLabelText("Shared files")).toHaveTextContent("septime.ics");
    expect(screen.queryByLabelText("Files to share")).not.toBeInTheDocument();
  });

  it("refuses a file of the wrong type or over 10 MB at once, without sending it", async () => {
    renderPanel();
    const picker = screen.getByTestId("file-picker");
    await userEvent.upload(picker, file("notes.txt", "text/plain"), { applyAccept: false });
    await userEvent.upload(picker, file("scan.pdf", "application/pdf", 12 * 1024 * 1024));
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("notes.txt: Only images (PNG, JPEG or WebP), PDFs and .ics calendar files can be shared.");
    expect(alert).toHaveTextContent("scan.pdf: That file is over 10 MB. Share a smaller one.");
    expect(api.uploadAttachment).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Remove notes.txt" }));
    expect(screen.getByRole("alert")).not.toHaveTextContent("notes.txt");
  });

  it("shows the reason the server refused a file", async () => {
    api.uploadAttachment.mockRejectedValue(
      new ApiError(415, "UNSUPPORTED_FILE", "Only images (PNG, JPEG or WebP), PDFs and .ics calendar files can be shared."));
    renderPanel();
    await userEvent.upload(screen.getByTestId("file-picker"), file("booking.pdf", "application/pdf"));
    expect(await screen.findByRole("alert")).toHaveTextContent("booking.pdf: Only images");
  });

  it("takes files dropped on the panel", async () => {
    api.uploadAttachment.mockResolvedValue(dinner);
    renderPanel();
    const panel = screen.getByRole("region", { name: "Ask about this trip" });
    const dropped = file("septime.ics", "text/calendar");
    fireEvent.dragOver(panel, { dataTransfer: { types: ["Files"], files: [dropped] } });
    expect(screen.getByText("Drop a booking, ticket, screenshot or calendar file")).toBeInTheDocument();
    fireEvent.drop(panel, { dataTransfer: { types: ["Files"], files: [dropped] } });
    await waitFor(() => expect(api.uploadAttachment).toHaveBeenCalledTimes(1));
    expect(screen.getByLabelText("Files to share")).toHaveTextContent("septime.ics");
  });
});

const louvreOnTuesday: AssistantChangeSet = {
  id: "c".repeat(32),
  status: "pending",
  summary: ["Move Louvre Museum from day 1 to day 2, 14:00-16:30"],
  warnings: ["Louvre Museum is closed on Tuesdays (Hours: We-Mo 09:00-18:00). It's planned for Day 2, 14:00-16:30."],
  conflicts: [{ kind: "closed", message: "Louvre Museum is closed on Tuesdays (Hours: We-Mo 09:00-18:00).", day: 2 }],
  alternatives: [{
    id: "a".repeat(32), label: "Louvre Museum at 11:50 on day 3 instead, when it's open", status: "pending",
    preview: { days: [{ date: "2026-11-04", dayNumber: 3, stopName: "Paris", before: [], after: [
      { name: "Louvre Museum", category: "museum", start: "11:50", end: "14:20", isMeal: false, mustVisit: true,
        change: "moved" }] }], fields: [] },
  }],
  preview: { days: [], fields: [] },
  createdAt: "2026-11-02T10:00:00Z",
};

describe("ChangeSetCard's conflicts and alternatives", () => {
  it("offers the alternative next to applying the change anyway", async () => {
    const onApply = vi.fn();
    const onApplyAlternative = vi.fn();
    render(<ChangeSetCard change={louvreOnTuesday} deciding={null} error={null} canDecide onApply={onApply}
      onDiscard={vi.fn()} onApplyAlternative={onApplyAlternative} />);
    expect(screen.getByLabelText("Heads up")).toHaveTextContent("closed on Tuesdays");
    expect(screen.getByLabelText("Alternatives")).toHaveTextContent("Louvre Museum at 11:50 on day 3 instead");
    await userEvent.click(screen.getByRole("button", { name: "Apply this instead" }));
    expect(onApplyAlternative).toHaveBeenCalledWith(expect.objectContaining({ id: "a".repeat(32) }));
    await userEvent.click(screen.getByRole("button", { name: "Apply anyway" }));
    expect(onApply).toHaveBeenCalled();
  });

  it("shows the applied alternative, with its own Undo", async () => {
    const onUndoAlternative = vi.fn();
    const applied: AssistantChangeSet = {
      ...louvreOnTuesday,
      status: "discarded",
      alternatives: [{ ...louvreOnTuesday.alternatives![0], status: "applied" }],
    };
    render(<ChangeSetCard change={applied} deciding={null} error={null} canDecide onApply={vi.fn()}
      onDiscard={vi.fn()} onUndoAlternative={onUndoAlternative} />);
    const card = screen.getByRole("region", { name: "Proposed change" });
    expect(card).toHaveAttribute("data-status", "applied");
    expect(card).toHaveTextContent("Louvre Museum at 11:50 on day 3 instead");
    expect(screen.queryByLabelText("Alternatives")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(onUndoAlternative).toHaveBeenCalledWith(expect.objectContaining({ id: "a".repeat(32) }));
  });
});

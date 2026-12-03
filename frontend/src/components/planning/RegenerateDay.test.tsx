import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RegenerateDayBanner, { RegenerateUndoToast } from "@/components/planning/RegenerateDayBanner";
import RegenerateDayControl, {
  STALE_MESSAGE,
  avoidableStops,
  type RegenerationPreview,
} from "@/components/planning/RegenerateDayControl";
import type { DayGroupedLocations, TripLocation } from "@/components/planning/types";
import { ApiError, type RegeneratedDay } from "@/lib/api";

const previewDayRegeneration = vi.fn();
const applyDayRegeneration = vi.fn();
const undoAssistantChange = vi.fn();
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  previewDayRegeneration: (...args: unknown[]) => previewDayRegeneration(...args),
  applyDayRegeneration: (...args: unknown[]) => applyDayRegeneration(...args),
}));
vi.mock("@/lib/assistant", async (original) => ({
  ...(await original<typeof import("@/lib/assistant")>()),
  undoAssistantChange: (...args: unknown[]) => undoAssistantChange(...args),
}));

const stop = (id: string, name: string, extra: Partial<TripLocation> = {}): TripLocation =>
  ({ id: `loc-${id}`, placeId: id, name, dayNumber: 2, source: "planner", ...extra }) as TripLocation;

const DAY: DayGroupedLocations = {
  dayNumber: 2,
  dayTitle: "Day 2 · Barcelona",
  planDate: "2026-11-03",
  kind: "explore",
  totalStops: 5,
  locations: [
    stop("park", "Park Güell", { mustVisit: true }),
    stop("deck", "Harbor Observation Deck"),
    stop("cafe", "Cafe Zurich", { isMeal: true }),
    stop("mine", "My bookshop", { source: "user" }),
    stop("nature", "Old National Park"),
  ],
};

const RESULT: RegeneratedDay = {
  day: {
    date: "2026-11-03", dayIndex: 1, kind: "explore", stopName: "Barcelona",
    activities: [
      { placeId: "museum", name: "Picasso Museum", category: "museum", startTime: "10:00", endTime: "12:00" },
      { placeId: "mine", name: "My bookshop", category: "shopping", startTime: "13:00", endTime: "14:00", source: "user" },
    ],
    reasons: [{ code: "regenerated", params: { pace: "relaxed", indoor_only: true } }],
  } as RegeneratedDay["day"],
  hash: "abc123",
  preview: { days: [] },
};

const PREVIEW: RegenerationPreview = {
  date: "2026-11-03", dayNumber: 2, dayLabel: "Day 2 · Barcelona",
  constraints: { pace: "relaxed", indoorOnly: true, avoid: { placeIds: [], categories: [] } },
  excludeIds: [], result: RESULT,
};

beforeEach(() => {
  previewDayRegeneration.mockReset();
  applyDayRegeneration.mockReset();
  undoAssistantChange.mockReset();
});

describe("RegenerateDayControl", () => {
  it("offers only the day's own planner stops to avoid", () => {
    expect(avoidableStops(DAY)).toEqual([
      { placeId: "deck", name: "Harbor Observation Deck" },
      { placeId: "nature", name: "Old National Park" },
    ]);
  });

  it("previews the day with the chosen pace, indoor only and stops to avoid", async () => {
    previewDayRegeneration.mockResolvedValue(RESULT);
    const onPreview = vi.fn();
    render(<RegenerateDayControl tripId="trip-1" day={DAY} onPreview={onPreview} />);
    await userEvent.click(screen.getByRole("button", { name: "Regenerate Day 2 · Barcelona" }));
    await userEvent.click(screen.getByRole("button", { name: "Relaxed" }));
    await userEvent.click(screen.getByRole("switch", { name: "Indoor only" }));
    await userEvent.click(screen.getByRole("button", { name: "Old National Park" }));
    expect(screen.getByRole("button", { name: "Old National Park" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Preview" }));

    const constraints = { pace: "relaxed", indoorOnly: true, avoid: { placeIds: ["nature"], categories: [] } };
    expect(previewDayRegeneration).toHaveBeenCalledWith("trip-1", "2026-11-03", constraints);
    expect(onPreview).toHaveBeenCalledWith({ ...PREVIEW, constraints, excludeIds: [] });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows the backend's reason and stays open", async () => {
    previewDayRegeneration.mockRejectedValue(
      new ApiError(400, "REGENERATE_PLACEHOLDER_PLAN", "This trip's plan was a placeholder. Regenerate the whole trip first."),
    );
    render(<RegenerateDayControl tripId="trip-1" day={DAY} onPreview={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Regenerate Day 2 · Barcelona" }));
    await userEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This trip's plan was a placeholder.");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("keeps clicks in the dialog from reaching the day header", async () => {
    const header = vi.fn();
    render(
      <div onClick={header} onKeyDown={header}>
        <RegenerateDayControl tripId="trip-1" day={DAY} onPreview={vi.fn()} />
      </div>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Regenerate Day 2 · Barcelona" }));
    await userEvent.click(screen.getByRole("button", { name: "Relaxed" }));
    await userEvent.keyboard(" ");
    expect(header).not.toHaveBeenCalled();
  });
});

describe("RegenerateDayBanner", () => {
  it("shows the new day's reasons and applies it with its hash", async () => {
    applyDayRegeneration.mockResolvedValue({ changeId: "c1", day: RESULT.day, version: 4 });
    const onApplied = vi.fn();
    render(<RegenerateDayBanner tripId="trip-1" preview={PREVIEW} onPreview={vi.fn()} onCancel={vi.fn()} onApplied={onApplied} />);
    expect(screen.getByText("Day rebuilt at a relaxed pace, indoors only.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(applyDayRegeneration).toHaveBeenCalledWith("trip-1", "2026-11-03", PREVIEW.constraints, [], "abc123");
    expect(onApplied).toHaveBeenCalledWith("c1");
  });

  it("tries another day without any place already shown", async () => {
    previewDayRegeneration.mockResolvedValue({ ...RESULT, hash: "def456" });
    const onPreview = vi.fn();
    render(<RegenerateDayBanner tripId="trip-1" preview={{ ...PREVIEW, excludeIds: ["old"] }} onPreview={onPreview}
                                onCancel={vi.fn()} onApplied={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Try another" }));
    expect(previewDayRegeneration).toHaveBeenCalledWith("trip-1", "2026-11-03", PREVIEW.constraints, ["old", "museum", "mine"]);
    expect(onPreview.mock.calls[0][0].excludeIds).toEqual(["old", "museum", "mine"]);
    expect(onPreview.mock.calls[0][0].result.hash).toBe("def456");
  });

  it("when the trip changed, says so and offers to preview again", async () => {
    applyDayRegeneration.mockRejectedValue(new ApiError(409, "REGENERATE_PREVIEW_CHANGED", "This day would come out differently now."));
    previewDayRegeneration.mockResolvedValue(RESULT);
    const onPreview = vi.fn();
    render(<RegenerateDayBanner tripId="trip-1" preview={PREVIEW} onPreview={onPreview} onCancel={vi.fn()} onApplied={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(STALE_MESSAGE);
    await userEvent.click(screen.getByRole("button", { name: "Preview again" }));
    expect(previewDayRegeneration).toHaveBeenCalledWith("trip-1", "2026-11-03", PREVIEW.constraints, []);
    expect(onPreview).toHaveBeenCalled();
  });

  it("never uses an em dash", () => {
    const { container } = render(
      <RegenerateDayBanner tripId="trip-1" preview={PREVIEW} onPreview={vi.fn()} onCancel={vi.fn()} onApplied={vi.fn()} />,
    );
    expect(container.textContent).not.toContain("—");
  });
});

describe("RegenerateUndoToast", () => {
  it("undoes the change set and reloads the plan", async () => {
    undoAssistantChange.mockResolvedValue({});
    const onUndone = vi.fn();
    const onDone = vi.fn();
    render(<RegenerateUndoToast tripId="trip-1" changeId="c1" dayLabel="Day 2 · Barcelona" onDone={onDone} onUndone={onUndone} />);
    expect(screen.getByText("Day 2 · Barcelona was regenerated.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(undoAssistantChange).toHaveBeenCalledWith("trip-1", "c1");
    expect(onUndone).toHaveBeenCalled();
    expect(onDone).toHaveBeenCalled();
  });

  it("says why when it can't be undone", async () => {
    undoAssistantChange.mockRejectedValue(new ApiError(409, "CHANGE_STALE", "The trip changed after this was applied."));
    render(<RegenerateUndoToast tripId="trip-1" changeId="c1" dayLabel="Day 2" onDone={vi.fn()} onUndone={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("The trip changed after this was applied.")).toBeInTheDocument();
  });
});

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import VersionHistoryPanel, {
  forgetTripVersions, formatVersionTime, prefetchTripVersions, versionSummary,
} from "@/components/planning/VersionHistoryPanel";
import { ApiError, type TripVersion } from "@/lib/api";

const api = vi.hoisted(() => ({ getTripVersions: vi.fn() }));

vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }));

const versions: TripVersion[] = [
  { version: 7, by: "ed", byName: "edgar", at: "2026-11-10T15:12:00Z", summary: ["Restored an earlier version"],
    restoredFrom: 3, isCurrent: true },
  { version: 5, by: "ed", byName: "edgar", at: "2026-11-09T18:00:00Z", summary: ["Removed Louvre from Day 1"] },
  { version: 3, by: "owner", byName: "olive", at: "2026-11-08T09:30:00Z", summary: ["Planned the itinerary"] },
  { version: 0, by: "gone", byName: null, at: "2026-11-08T09:00:00Z", summary: ["Created the trip"] },
];

beforeEach(() => {
  forgetTripVersions();
  api.getTripVersions.mockReset();
  api.getTripVersions.mockResolvedValue(versions);
});

describe("VersionHistoryPanel", () => {
  it("lists every version newest first with who made it, when and what changed", async () => {
    render(<VersionHistoryPanel tripId="t1" onPreview={vi.fn()} />);
    const items = within(await screen.findByRole("list", { name: "Versions" })).getAllByRole("listitem")
      .filter((item) => item.parentElement?.tagName === "OL");
    expect(items).toHaveLength(4);
    expect(items[0]).toHaveTextContent("@edgar");
    expect(items[0]).toHaveTextContent("Current");
    expect(items[0]).toHaveTextContent(`Restored the version from ${formatVersionTime(versions[2].at)}`);
    expect(items[1]).toHaveTextContent("Removed Louvre from Day 1");
    expect(items[2]).toHaveTextContent("@olive");
    expect(items[3]).toHaveTextContent("Someone");
  });

  it("offers a preview of earlier versions only, and says which one is showing", async () => {
    const onPreview = vi.fn();
    render(<VersionHistoryPanel tripId="t1" previewingVersion={3} onPreview={onPreview} />);
    await screen.findByRole("list", { name: "Versions" });
    expect(screen.getAllByRole("button", { name: /^Preview the version/ })).toHaveLength(3);
    expect(screen.getByRole("button", { name: `Preview the version from ${formatVersionTime(versions[2].at)}` }))
      .toHaveTextContent("Previewing");
    await userEvent.click(screen.getByRole("button", { name: `Preview the version from ${formatVersionTime(versions[1].at)}` }));
    expect(onPreview).toHaveBeenCalledWith(versions[1]);
  });

  it("loads again when the trip's version changes", async () => {
    const { rerender } = render(<VersionHistoryPanel tripId="t1" tripVersion={7} onPreview={vi.fn()} />);
    await screen.findByRole("list", { name: "Versions" });
    rerender(<VersionHistoryPanel tripId="t1" tripVersion={8} onPreview={vi.fn()} />);
    await vi.waitFor(() => expect(api.getTripVersions).toHaveBeenCalledTimes(2));
  });

  it("shows the error with a retry when the history can't load", async () => {
    api.getTripVersions.mockRejectedValueOnce(new ApiError(403, "not_a_member", "You are not a member of this trip."));
    render(<VersionHistoryPanel tripId="t1" onPreview={vi.fn()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("You are not a member of this trip.");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("list", { name: "Versions" })).toBeInTheDocument();
  });
});

describe("versionSummary", () => {
  it("names a restore by the version it put back, and falls back when that one isn't listed", () => {
    expect(versionSummary(versions[0], versions)).toEqual([`Restored the version from ${formatVersionTime(versions[2].at)}`]);
    expect(versionSummary(versions[0], [versions[0]])).toEqual(["Restored an earlier version"]);
  });

  it("says something for an edit with no summary", () => {
    expect(versionSummary({ version: 2, summary: [] }, [])).toEqual(["Edited the trip"]);
  });

  it("shows a list loaded ahead (the trip menu opened) at once, and reads it only once", async () => {
    prefetchTripVersions("t1", 7);
    await vi.waitFor(() => expect(api.getTripVersions).toHaveBeenCalledTimes(1));
    await Promise.resolve();
    render(<VersionHistoryPanel tripId="t1" tripVersion={7} onPreview={vi.fn()} />);
    expect(screen.getByRole("list", { name: "Versions" })).toBeInTheDocument(); // no loading state
    expect(api.getTripVersions).toHaveBeenCalledTimes(1);
  });
});

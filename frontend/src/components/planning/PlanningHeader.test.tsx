import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import PlanningHeader from "@/components/planning/PlanningHeader";

function renderHeader(props: Partial<React.ComponentProps<typeof PlanningHeader>> = {}) {
  render(
    <PlanningHeader
      tripTitle="Paris"
      saveStatus="Saved to cloud"
      onShare={vi.fn()}
      onFlushSave={vi.fn()}
      onBack={vi.fn()}
      {...props}
    />,
  );
}

describe("PlanningHeader must-visits button", () => {
  it("shows the count and opens the must-visits when clicked", async () => {
    const onMustVisits = vi.fn();
    renderHeader({ onMustVisits, mustVisitCount: 3 });
    await userEvent.click(screen.getByRole("button", { name: "Must-visits (3)" }));
    expect(onMustVisits).toHaveBeenCalledTimes(1);
  });

  it("shows 0 for a trip with none", () => {
    renderHeader({ onMustVisits: vi.fn() });
    expect(screen.getByRole("button", { name: "Must-visits (0)" })).toBeInTheDocument();
  });

  it("is not there for someone who isn't on the trip", () => {
    renderHeader({ mustVisitCount: 3 });
    expect(screen.queryByRole("button", { name: /^Must-visits/ })).not.toBeInTheDocument();
  });
});

describe("PlanningHeader version history button", () => {
  it("opens the version history when clicked", async () => {
    const onVersionHistory = vi.fn();
    renderHeader({ onVersionHistory });
    await userEvent.click(screen.getByRole("button", { name: "Version history" }));
    expect(onVersionHistory).toHaveBeenCalledTimes(1);
  });

  it("is not there for viewers and visitors, who can't restore a version", () => {
    renderHeader();
    expect(screen.queryByRole("button", { name: "Version history" })).not.toBeInTheDocument();
  });
});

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

describe("PlanningHeader must-visits", () => {
  it("has no must-visits button: they're on Additional Activities' Must-Visit tab", () => {
    renderHeader();
    expect(screen.queryByRole("button", { name: /^Must-visits/ })).not.toBeInTheDocument();
  });
});

describe("PlanningHeader traveler count", () => {
  it("says how many travelers are on the trip", () => {
    const members = ["a", "b", "c"].map((u) => ({ userId: u, username: u, role: "editor" })) as never;
    renderHeader({ startDate: "2026-06-01", endDate: "2026-06-05", members });
    expect(screen.getByText(/3 travelers/)).toBeInTheDocument();
  });

  it("counts one traveler, not a made-up four, before the members load", () => {
    renderHeader({ startDate: "2026-06-01", endDate: "2026-06-05" });
    expect(screen.getByText(/1 traveler\b/)).toBeInTheDocument();
  });

  it("shows the budget per traveler and the group's total beside it", () => {
    const members = ["a", "b"].map((u) => ({ userId: u, username: u, role: "editor" })) as never;
    const budgetSummary = {
      budgetUsd: 1500, status: "within", totalUsd: 1200, activitiesUsd: 0, mealsUsd: 0, localTransitUsd: 0,
      transport: { kind: "flight", usd: 600, note: "" }, fitted: false, days: [], lodgingIncluded: false, message: "",
    } as never;
    renderHeader({ startDate: "2026-06-01", endDate: "2026-06-05", members, budgetSummary, totalUsd: 1250 });
    expect(screen.getByText(/\$1,250/)).toBeInTheDocument(); // per traveler, not divided again
    expect(screen.getByText(/\$2,500 for the group/)).toBeInTheDocument();
  });

  it("leaves it out for a community trip opened from Browse Trips", () => {
    renderHeader({ startDate: "2026-06-01", endDate: "2026-06-05", hideTravelers: true });
    expect(screen.queryByText(/travelers?/)).not.toBeInTheDocument();
    expect(screen.getByText(/Jun 1/)).toBeInTheDocument();
  });
});

describe("PlanningHeader budget dropdown", () => {
  const summary = { budgetUsd: 5000, status: "within", totalUsd: 2165 } as React.ComponentProps<typeof PlanningHeader>["budgetSummary"];

  it("shows the breakdown below the budget button when open", () => {
    renderHeader({ budgetSummary: summary, budgetOpen: true, budgetPanel: <p>Breakdown</p>, onCloseBudget: vi.fn() });
    const button = screen.getByRole("button", { name: "Hide budget breakdown" });
    expect(button).toHaveAttribute("aria-expanded", "true");
    const panel = screen.getByRole("dialog", { name: "Trip budget" });
    expect(panel).toHaveTextContent("Breakdown");
    expect(button.parentElement).toContainElement(panel); // anchored to the button, not floating on the map
  });

  it("is closed until opened", () => {
    renderHeader({ budgetSummary: summary, budgetOpen: false, budgetPanel: <p>Breakdown</p> });
    expect(screen.getByRole("button", { name: "View budget breakdown" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("dialog", { name: "Trip budget" })).not.toBeInTheDocument();
  });

  it("closes on Escape or a click outside it, but not on a click inside it", async () => {
    const onCloseBudget = vi.fn();
    renderHeader({ budgetSummary: summary, budgetOpen: true, budgetPanel: <button>Inside</button>, onCloseBudget });
    await userEvent.click(screen.getByRole("button", { name: "Inside" }));
    expect(onCloseBudget).not.toHaveBeenCalled();
    await userEvent.keyboard("{Escape}");
    expect(onCloseBudget).toHaveBeenCalledTimes(1);
    await userEvent.click(document.body);
    expect(onCloseBudget).toHaveBeenCalledTimes(2);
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

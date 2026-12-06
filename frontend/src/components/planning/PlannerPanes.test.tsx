import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import PlannerPanes from "@/components/planning/PlannerPanes";

const renderPanes = () =>
  render(<PlannerPanes itinerary={<p>the itinerary</p>} map={<p>the map</p>} />);

describe("PlannerPanes", () => {
  it("opens on the itinerary, with both panes mounted", () => {
    renderPanes();
    expect(screen.getByRole("button", { name: "Itinerary" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Map" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText("the itinerary").parentElement).toHaveAttribute("data-shown");
    // The map stays mounted (it keeps its place), only not shown below lg.
    expect(screen.getByText("the map").parentElement).not.toHaveAttribute("data-shown");
  });

  it("switches which pane is shown", () => {
    renderPanes();
    fireEvent.click(screen.getByRole("button", { name: "Map" }));
    expect(screen.getByRole("button", { name: "Map" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("the map").parentElement).toHaveAttribute("data-shown");
    expect(screen.getByText("the itinerary").parentElement).not.toHaveAttribute("data-shown");
  });

  it("never hides a pane with the hidden attribute, which would also hide it on desktop", () => {
    const { container } = renderPanes();
    expect(container.querySelector("[hidden]")).toBeNull();
  });
});

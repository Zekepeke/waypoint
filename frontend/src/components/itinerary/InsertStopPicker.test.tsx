import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import InsertStopPicker from "@/components/itinerary/InsertStopPicker";

const OPTION = { id: "s1", name: "Picasso Museum", category: "museum", isMeal: false, distanceKm: 1 };

function renderPicker(props: Partial<React.ComponentProps<typeof InsertStopPicker>> = {}) {
  const onAddAsMustVisit = vi.fn();
  render(
    <InsertStopPicker
      label="Between A and B"
      options={[OPTION] as never}
      onPick={vi.fn()}
      onClose={vi.fn()}
      onAddAsMustVisit={onAddAsMustVisit}
      {...props}
    />,
  );
  return { onAddAsMustVisit };
}

describe("InsertStopPicker with no matching suggestion", () => {
  it("explains it only searches the trip's suggestions and offers to add the typed text as a must-visit", async () => {
    const { onAddAsMustVisit } = renderPicker();
    await userEvent.type(screen.getByRole("searchbox"), "  Cafe de Flore ");
    expect(screen.getByText(/No suggestions match\. This only searches the places suggested for this trip\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add as a must-visit" }));
    expect(onAddAsMustVisit).toHaveBeenCalledWith("Cafe de Flore");
  });

  it("offers nothing while the box is empty or when a suggestion matches", async () => {
    renderPicker();
    expect(screen.queryByRole("button", { name: "Add as a must-visit" })).not.toBeInTheDocument();
    await userEvent.type(screen.getByRole("searchbox"), "picasso");
    expect(screen.getByText("Picasso Museum")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add as a must-visit" })).not.toBeInTheDocument();
  });

  it("offers it also when every suggestion is already planned", async () => {
    renderPicker({ options: [] });
    expect(screen.getByText(/Every suggested place is already in your plan\. This only searches/)).toBeInTheDocument();
    await userEvent.type(screen.getByRole("searchbox"), "louvre");
    expect(screen.getByRole("button", { name: "Add as a must-visit" })).toBeInTheDocument();
  });

  it("does not offer it to someone who can't change the must-visits", async () => {
    renderPicker({ onAddAsMustVisit: undefined });
    await userEvent.type(screen.getByRole("searchbox"), "zzz");
    expect(screen.getByText(/No suggestions match/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add as a must-visit" })).not.toBeInTheDocument();
  });
});

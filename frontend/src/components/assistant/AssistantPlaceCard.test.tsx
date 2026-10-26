import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import AssistantPlaceCard from "@/components/assistant/AssistantPlaceCard";

vi.mock("@/components/PlaceImage", () => ({ default: ({ name }: { name: string }) => <div>Photo of {name}</div> }));

const louvre = {
  id: "v1",
  placeId: "p_louvre",
  name: "Louvre Museum",
  category: "museum",
  summary: "The world's most-visited art museum.",
  openingHours: "Mo,Th,Sa,Su 09:00-18:00; We,Fr 09:00-21:00",
  website: "https://www.louvre.fr",
  estimatedCostUsd: 24,
};

describe("AssistantPlaceCard", () => {
  it("shows a planned stop up close: when it is, what it is, and its hours", () => {
    render(<AssistantPlaceCard place={louvre} when="Day 1 · 10:00 – 12:30" onClose={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "Louvre Museum" })).toBeInTheDocument();
    expect(screen.getByText("In your plan")).toBeInTheDocument();
    expect(screen.getByText("Day 1 · 10:00 – 12:30")).toBeInTheDocument();
    expect(screen.getByText("The world's most-visited art museum.")).toBeInTheDocument();
    expect(screen.getByText("Photo of Louvre Museum")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /louvre\.fr/i })).toHaveAttribute("href", "https://www.louvre.fr");
  });

  it("offers a suggestion's actions and closes from its button", async () => {
    const onClose = vi.fn();
    render(
      <AssistantPlaceCard
        place={louvre}
        when={null}
        actions={<button type="button">Add to plan</button>}
        onClose={onClose}
      />,
    );
    expect(screen.getByText("Not in your plan yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add to plan" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close Louvre Museum" }));
    expect(onClose).toHaveBeenCalled();
  });
});

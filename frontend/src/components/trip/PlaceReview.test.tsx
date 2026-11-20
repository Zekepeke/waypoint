import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import PlaceReview, { StarPicker } from "@/components/trip/PlaceReview";

describe("reviewing a place (Story 5)", () => {
  it("asks how it was, then saves the stars and the words", async () => {
    const onSave = vi.fn(async () => {});
    render(<PlaceReview placeName="Belém Tower" onSave={onSave} onCancel={vi.fn()} />);
    expect(screen.getByText("How was Belém Tower?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /^4 stars/ }));
    await userEvent.type(screen.getByLabelText("Your review of Belém Tower"), "  Worth the queue  ");
    await userEvent.click(screen.getByRole("button", { name: "Save review" }));
    expect(onSave).toHaveBeenCalledWith(4, "Worth the queue");
  });

  it("needs stars and some words before it saves", async () => {
    const onSave = vi.fn(async () => {});
    render(<PlaceReview placeName="Belém Tower" onSave={onSave} onCancel={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Save review" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Pick from 1 to 5 stars.");
    await userEvent.click(screen.getByRole("radio", { name: /^5 stars/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save review" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Write a few words about it.");
    expect(onSave).not.toHaveBeenCalled();
  });

  it("can be skipped", async () => {
    const onCancel = vi.fn();
    render(<PlaceReview placeName="Belém Tower" onSave={vi.fn()} onCancel={onCancel} />);
    await userEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(onCancel).toHaveBeenCalled();
  });

  it("edits a review already written, starting from it", async () => {
    const onSave = vi.fn(async () => {});
    render(<PlaceReview placeName="Belém Tower" prompt={false} initialStars={3} initialText="Fine"
      onSave={onSave} onCancel={vi.fn()} />);
    expect(screen.getByText("Edit your review of Belém Tower")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /^3 stars/ })).toHaveAttribute("aria-checked", "true");
    await userEvent.type(screen.getByLabelText("Your review of Belém Tower"), " and sunny");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(onSave).toHaveBeenCalledWith(3, "Fine and sunny");
  });

  it("says why when it didn't save", async () => {
    render(<PlaceReview placeName="Belém Tower" initialStars={5} initialText="Great"
      onSave={vi.fn(async () => { throw new Error("Check a place off before reviewing it."); })} onCancel={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Save review" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Check a place off before reviewing it.");
  });

  it("moves between stars with the arrow keys, from 1 to 5 only", async () => {
    const onChange = vi.fn();
    render(<StarPicker value={5} onChange={onChange} label="Stars" />);
    screen.getByRole("radio", { name: /^5 stars/ }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(onChange).toHaveBeenLastCalledWith(5);
    await userEvent.keyboard("{ArrowLeft}");
    expect(onChange).toHaveBeenLastCalledWith(4);
  });
});

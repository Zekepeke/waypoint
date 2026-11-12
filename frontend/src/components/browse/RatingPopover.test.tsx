import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RatingPopover from "@/components/browse/RatingPopover";
import { signedIn, signedOut } from "@/test/authContext";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));

function open(current: number | null = null) {
  const onPick = vi.fn();
  const onClose = vi.fn();
  render(<RatingPopover current={current} onPick={onPick} onClose={onClose} />);
  return { onPick, onClose };
}

describe("RatingPopover", () => {
  beforeEach(() => signedIn());

  it("is a small pop-up, not a dialog over the page", () => {
    open();
    const popup = screen.getByRole("dialog", { name: "Rate this trip" });
    expect(popup).toHaveClass("absolute");
    expect(popup.closest("[aria-modal]")).toBeNull();
  });

  it("rates in half stars from 1 to 5, and picking one is the decision", () => {
    const { onPick } = open();
    expect(screen.getAllByRole("radio").map((r) => r.getAttribute("aria-label"))).toEqual([
      "1 star", "1.5 stars", "2 stars", "2.5 stars", "3 stars", "3.5 stars", "4 stars", "4.5 stars", "5 stars"]);
    fireEvent.click(screen.getByRole("radio", { name: "3.5 stars" }));
    expect(onPick).toHaveBeenCalledWith(3.5); // no Save step
  });

  it("starts from the traveler's own rating", () => {
    open(4);
    expect(screen.getByRole("radio", { name: "4 stars" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("4.0")).toBeInTheDocument();
  });

  it("moves in half stars with the arrow keys, between 1 and 5, and Enter picks", () => {
    const { onPick } = open();
    const stars = screen.getByRole("radiogroup", { name: "Stars, 1 to 5" });
    expect(stars).toHaveFocus();
    fireEvent.keyDown(stars, { key: "ArrowLeft" });
    expect(screen.getByRole("radio", { name: "1 star" })).toHaveAttribute("aria-checked", "true"); // not under 1
    for (let i = 0; i < 12; i++) fireEvent.keyDown(stars, { key: "ArrowRight" });
    expect(screen.getByRole("radio", { name: "5 stars" })).toHaveAttribute("aria-checked", "true"); // not over 5
    fireEvent.keyDown(stars, { key: "ArrowLeft" });
    fireEvent.keyDown(stars, { key: "Enter" });
    expect(onPick).toHaveBeenCalledWith(4.5);
  });

  it("closes on a click outside it, or Escape", () => {
    const { onClose } = open();
    fireEvent.pointerDown(document.body);
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
    fireEvent.pointerDown(screen.getByRole("radio", { name: "2 stars" }));
    expect(onClose).toHaveBeenCalledTimes(2); // a click inside it doesn't
  });

  it("asks someone signed out to sign in first", () => {
    signedOut();
    open();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login?next=%2Fbrowse");
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });
});

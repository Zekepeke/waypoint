import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import PhotoCredit from "@/components/PhotoCredit";

describe("PhotoCredit", () => {
  afterEach(() => vi.restoreAllMocks());

  it("links to the photo's page in a new tab", () => {
    render(<PhotoCredit credit="Jane Doe, CC BY-SA 4.0" url="https://commons.wikimedia.org/wiki/File:Lisbon.jpg" />);
    const link = screen.getByRole("link", { name: "Jane Doe, CC BY-SA 4.0" });
    expect(link).toHaveAttribute("href", "https://commons.wikimedia.org/wiki/File:Lisbon.jpg");
    expect(link).toHaveAttribute("target", "_blank");
  });

  it("inside a card that's a link, opens the photo's page without following the card", () => {
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    const followed = vi.fn();
    render(
      <a href="/trip-planning?id=t1" aria-label="Open Lisbon" onClick={(e) => { if (!e.defaultPrevented) followed(); e.preventDefault(); }}>
        <PhotoCredit credit="Jane Doe" url="https://commons.wikimedia.org/x" insideLink />
      </a>,
    );
    expect(document.querySelectorAll("a a")).toHaveLength(0); // no link inside a link
    fireEvent.click(screen.getByRole("link", { name: "Jane Doe" }));
    expect(open).toHaveBeenCalledWith("https://commons.wikimedia.org/x", "_blank", "noopener,noreferrer");
    expect(followed).not.toHaveBeenCalled();
    fireEvent.keyDown(screen.getByRole("link", { name: "Jane Doe" }), { key: "Enter" });
    expect(open).toHaveBeenCalledTimes(2);
  });

  it("is plain text without a page to link to", () => {
    render(<PhotoCredit credit="Waypoint" />);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getByText("Waypoint")).toHaveClass("wp-card-credit");
  });
});

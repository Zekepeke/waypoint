import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import ViewingNow from "@/components/planning/ViewingNow";

const people = (n: number) => Array.from({ length: n }, (_, i) => ({ uid: `u${i}`, username: `user${i}` }));

describe("ViewingNow", () => {
  it("renders nothing when nobody else is here", () => {
    const { container } = render(<ViewingNow viewers={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("is a labelled row of initials, each with an accessible name", () => {
    render(<ViewingNow viewers={[{ uid: "a", username: "ana" }, { uid: "b", username: null }]} />);
    const row = screen.getByRole("group", { name: "Viewing now" });
    expect(row).toBeInTheDocument();
    const ana = screen.getByRole("img", { name: "@ana is viewing this trip" });
    expect(ana).toHaveTextContent("A");
    expect(ana).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("img", { name: "Another member is viewing this trip" })).toBeInTheDocument();
  });

  it("shows four and then +N", () => {
    render(<ViewingNow viewers={people(7)} />);
    expect(screen.getAllByRole("img", { name: /is viewing this trip/ })).toHaveLength(4);
    expect(screen.getByRole("img", { name: "3 more viewing this trip" })).toHaveTextContent("+3");
  });

  it("shows all four without a +N", () => {
    render(<ViewingNow viewers={people(4)} />);
    expect(screen.queryByText(/^\+/)).toBeNull();
  });
});

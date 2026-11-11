import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import LengthFilter from "@/components/browse/LengthFilter";

const slider = (which: "Shortest" | "Longest") => screen.getByRole("slider", { name: `${which} trip, days` });
const box = (which: "Shortest" | "Longest") => screen.getByRole("textbox", { name: `${which} trip, days (type)` });

describe("LengthFilter", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  function setUp(min = 1, max = 30) {
    const onChange = vi.fn();
    render(<LengthFilter min={min} max={max} onChange={onChange} />);
    return onChange;
  }

  it("starts at any length, from 1 to 30 days, in plain boxes with no up/down arrows", () => {
    setUp();
    expect(slider("Shortest")).toHaveAttribute("max", "30");
    expect(box("Shortest")).toHaveValue("1");
    expect(box("Longest")).toHaveValue("30");
    expect(box("Longest")).toHaveAttribute("type", "text");
    expect(box("Longest")).toHaveAttribute("inputmode", "numeric");
    expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
    expect(screen.queryByText("Any length")).not.toBeInTheDocument(); // the boxes say it
  });

  it("shows the handles' lengths in the boxes as they're dragged", () => {
    setUp();
    fireEvent.change(slider("Shortest"), { target: { value: "4" } });
    fireEvent.change(slider("Longest"), { target: { value: "9" } });
    expect(box("Shortest")).toHaveValue("4");
    expect(box("Longest")).toHaveValue("9");
  });

  it("moves a handle as soon as a length that fits is typed", () => {
    setUp();
    fireEvent.change(box("Longest"), { target: { value: "12" } });
    expect(slider("Longest")).toHaveValue("12");
    fireEvent.change(box("Shortest"), { target: { value: "5" } });
    expect(slider("Shortest")).toHaveValue("5");
  });

  it("waits until the box is left for a length that would pass the other end", () => {
    setUp(5, 20);
    fireEvent.change(box("Longest"), { target: { value: "1" } }); // on the way to "15"
    expect(slider("Shortest")).toHaveValue("5");
    expect(slider("Longest")).toHaveValue("20");
    fireEvent.change(box("Longest"), { target: { value: "15" } });
    expect(slider("Longest")).toHaveValue("15");
    fireEvent.change(box("Longest"), { target: { value: "3" } });
    fireEvent.blur(box("Longest")); // left at 3: the shortest comes down to it
    expect(slider("Shortest")).toHaveValue("3");
    expect(box("Longest")).toHaveValue("3");
  });

  it("hands on a change once it settles, not at every step", () => {
    const onChange = setUp();
    fireEvent.change(slider("Shortest"), { target: { value: "3" } });
    fireEvent.change(slider("Shortest"), { target: { value: "4" } });
    fireEvent.change(box("Longest"), { target: { value: "9" } });
    expect(onChange).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(400));
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith(4, 9);
  });

  it("takes digits only, and keeps a typed length within 1 to 30 days", () => {
    const onChange = setUp();
    fireEvent.change(box("Shortest"), { target: { value: "7d" } });
    expect(box("Shortest")).toHaveValue("7");
    fireEvent.change(box("Longest"), { target: { value: "45" } });
    fireEvent.blur(box("Longest"));
    expect(box("Longest")).toHaveValue("30");
    act(() => vi.advanceTimersByTime(400));
    expect(onChange).toHaveBeenLastCalledWith(7, 30);
  });

  it("never lets the shortest pass the longest", () => {
    const onChange = setUp(1, 10);
    fireEvent.change(slider("Shortest"), { target: { value: "14" } });
    act(() => vi.advanceTimersByTime(400));
    expect(onChange).toHaveBeenLastCalledWith(14, 14);
    expect(box("Longest")).toHaveValue("14");
  });

  it("leaves a cleared box as it was", () => {
    const onChange = setUp(3, 12);
    fireEvent.change(box("Shortest"), { target: { value: "" } });
    fireEvent.blur(box("Shortest"));
    expect(box("Shortest")).toHaveValue("3");
    act(() => vi.advanceTimersByTime(400));
    expect(onChange).not.toHaveBeenCalled();
  });
});

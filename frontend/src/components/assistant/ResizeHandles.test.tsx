import { fireEvent, render, screen } from "@testing-library/react";
import React, { useRef } from "react";
import { describe, expect, it, vi } from "vitest";

import ResizeHandles, { type BoxSize } from "@/components/assistant/ResizeHandles";

function Box({ onResize, onResizeEnd }: { onResize: (s: BoxSize) => void; onResizeEnd?: (s: BoxSize) => void }) {
  const box = useRef<HTMLDivElement>(null);
  return (
    <div
      ref={(element) => {
        box.current = element;
        // jsdom lays nothing out: the box is 400 x 500.
        if (element) element.getBoundingClientRect = () => ({ width: 400, height: 500 }) as DOMRect;
      }}
    >
      <ResizeHandles box={box} min={{ width: 320, height: 360 }} limits={() => ({ width: 900, height: 700 })}
        onResize={onResize} onResizeEnd={onResizeEnd} />
    </div>
  );
}

function dragBy(handle: HTMLElement, dx: number, dy: number) {
  fireEvent.pointerDown(handle, { button: 0, clientX: 500, clientY: 500, pointerId: 1 });
  fireEvent.pointerMove(handle, { clientX: 500 + dx, clientY: 500 + dy, pointerId: 1 });
  fireEvent.pointerUp(handle, { clientX: 500 + dx, clientY: 500 + dy, pointerId: 1 });
}

describe("ResizeHandles", () => {
  it("widens the box when its left edge is dragged left, and remembers the size when the drag ends", () => {
    const onResize = vi.fn();
    const onResizeEnd = vi.fn();
    render(<Box onResize={onResize} onResizeEnd={onResizeEnd} />);
    dragBy(screen.getByTestId("resize-left"), -150, 40);
    expect(onResize).toHaveBeenLastCalledWith({ width: 550, height: 500 }); // the left edge leaves the height alone
    expect(onResizeEnd).toHaveBeenCalledWith({ width: 550, height: 500 });
  });

  it("makes the box taller from its bottom edge, and both from the corner", () => {
    const onResize = vi.fn();
    render(<Box onResize={onResize} />);
    dragBy(screen.getByTestId("resize-bottom"), -80, 120);
    expect(onResize).toHaveBeenLastCalledWith({ width: 400, height: 620 });
    dragBy(screen.getByTestId("resize-corner"), -100, 50);
    expect(onResize).toHaveBeenLastCalledWith({ width: 500, height: 550 });
  });

  it("keeps the box within its smallest size and the room it has", () => {
    const onResize = vi.fn();
    render(<Box onResize={onResize} />);
    dragBy(screen.getByTestId("resize-corner"), 300, -400);
    expect(onResize).toHaveBeenLastCalledWith({ width: 320, height: 360 });
    dragBy(screen.getByTestId("resize-corner"), -2000, 2000);
    expect(onResize).toHaveBeenLastCalledWith({ width: 900, height: 700 });
  });

  it("resizes with the arrow keys too", () => {
    const onResize = vi.fn();
    render(<Box onResize={onResize} />);
    fireEvent.keyDown(screen.getByRole("separator", { name: "Resize the assistant's width" }), { key: "ArrowLeft" });
    expect(onResize).toHaveBeenLastCalledWith({ width: 424, height: 500 });
    fireEvent.keyDown(screen.getByRole("separator", { name: "Resize the assistant's height" }), { key: "ArrowDown" });
    expect(onResize).toHaveBeenLastCalledWith({ width: 400, height: 524 });
  });
});

describe("ResizeHandles, clicked without dragging", () => {
  it("doesn't count a click on an edge as a resize", () => {
    const onResizeEnd = vi.fn();
    render(<Box onResize={vi.fn()} onResizeEnd={onResizeEnd} />);
    const edge = screen.getByTestId("resize-bottom");
    fireEvent.pointerDown(edge, { button: 0, clientX: 10, clientY: 10, pointerId: 1 });
    fireEvent.pointerUp(edge, { clientX: 10, clientY: 10, pointerId: 1 });
    expect(onResizeEnd).not.toHaveBeenCalled();
  });
});

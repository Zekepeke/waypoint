"use client";

import React, { useRef } from "react";
import { cx } from "@/components/ui/cx";

export type BoxSize = { width: number; height: number };

/** The edges the traveler can drag. The box is pinned top-right, so its left edge and bottom edge are the ones that
 * move (and the corner between them, for both at once). */
type Edge = "left" | "bottom" | "corner";

export type ResizeHandlesProps = {
  /** The box being resized (its current size is read when a drag starts). */
  box: React.RefObject<HTMLElement | null>;
  /** The largest the box can be right now (it fits the space it's in). */
  limits: () => BoxSize;
  /** The smallest it can be. */
  min: BoxSize;
  /** Each move of a drag (or arrow-key step), with the new size already kept within `min` and `limits()`. */
  onResize: (size: BoxSize) => void;
  /** A drag ended (after moving): a good time to keep and remember the size. */
  onResizeEnd?: (size: BoxSize) => void;
};

const KEY_STEP = 24; // px per arrow key press

function clamp(value: number, low: number, high: number): number {
  return Math.round(Math.min(Math.max(value, low), Math.max(low, high)));
}

/** Drag handles on a box's left edge, bottom edge and bottom-left corner. They're also focusable separators that
 * the arrow keys resize, for people not using a pointer. Put them inside the (relatively positioned) box. */
export default function ResizeHandles({ box, limits, min, onResize, onResizeEnd }: ResizeHandlesProps) {
  const drag = useRef<{ edge: Edge; x: number; y: number; start: BoxSize; last: BoxSize; moved: boolean } | null>(null);

  const sizeNow = (): BoxSize | null => {
    const rect = box.current?.getBoundingClientRect();
    return rect ? { width: rect.width, height: rect.height } : null;
  };

  const fit = (size: BoxSize): BoxSize => {
    const max = limits();
    return { width: clamp(size.width, min.width, max.width), height: clamp(size.height, min.height, max.height) };
  };

  const start = (edge: Edge) => (event: React.PointerEvent<HTMLDivElement>) => {
    const size = sizeNow();
    if (!size || event.button !== 0) return;
    event.preventDefault(); // no text selection while dragging
    event.currentTarget.setPointerCapture?.(event.pointerId);
    drag.current = { edge, x: event.clientX, y: event.clientY, start: size, last: size, moved: false };
  };

  const move = (event: React.PointerEvent<HTMLDivElement>) => {
    const current = drag.current;
    if (!current) return;
    const dx = current.x - event.clientX; // pinned on the right: dragging left makes it wider
    const dy = event.clientY - current.y;
    const next = fit({
      width: current.edge === "bottom" ? current.start.width : current.start.width + dx,
      height: current.edge === "left" ? current.start.height : current.start.height + dy,
    });
    current.last = next;
    current.moved = true;
    onResize(next);
  };

  const end = (event: React.PointerEvent<HTMLDivElement>) => {
    const current = drag.current;
    if (!current) return;
    drag.current = null;
    event.currentTarget.releasePointerCapture?.(event.pointerId);
    if (current.moved) onResizeEnd?.(current.last); // a click on an edge isn't a resize
  };

  const key = (edge: Edge) => (event: React.KeyboardEvent<HTMLDivElement>) => {
    const size = sizeNow();
    if (!size) return;
    const step = {
      ArrowLeft: edge !== "bottom" ? { width: KEY_STEP, height: 0 } : null,
      ArrowRight: edge !== "bottom" ? { width: -KEY_STEP, height: 0 } : null,
      ArrowDown: edge !== "left" ? { width: 0, height: KEY_STEP } : null,
      ArrowUp: edge !== "left" ? { width: 0, height: -KEY_STEP } : null,
    }[event.key];
    if (!step) return;
    event.preventDefault();
    const next = fit({ width: size.width + step.width, height: size.height + step.height });
    onResize(next);
    onResizeEnd?.(next);
  };

  const handle = (edge: Edge, label: string, className: string) => (
    <div
      role="separator"
      aria-orientation={edge === "bottom" ? "horizontal" : "vertical"}
      aria-label={label}
      tabIndex={0}
      data-testid={`resize-${edge}`}
      data-sheet-hide // nothing to resize in the phone sheet (PhoneSheet)
      className={cx(
        "absolute z-20 touch-none select-none outline-none focus-visible:bg-(--color-accent)/30 hover:bg-(--color-accent)/20",
        className,
      )}
      onPointerDown={start(edge)}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
      onKeyDown={key(edge)}
    />
  );

  return (
    <>
      {handle("left", "Resize the assistant's width", "inset-y-3 left-0 w-1.5 cursor-ew-resize")}
      {handle("bottom", "Resize the assistant's height", "inset-x-3 bottom-0 h-1.5 cursor-ns-resize")}
      {handle("corner", "Resize the assistant", "bottom-0 left-0 h-3.5 w-3.5 cursor-nesw-resize rounded-bl-2xl")}
    </>
  );
}

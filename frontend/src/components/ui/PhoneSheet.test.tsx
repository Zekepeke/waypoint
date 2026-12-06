import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import PhoneSheet from "@/components/ui/PhoneSheet";

function screenIs(phone: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: phone,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.style.overflow = "";
});

describe("PhoneSheet", () => {
  it("leaves the panel where it is on wider screens", () => {
    screenIs(false);
    const { container } = render(<PhoneSheet label="Trip assistant" onClose={() => {}}><p>chat</p></PhoneSheet>);
    expect(container).toHaveTextContent("chat");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("moves it into a full-screen dialog on phones, stopping the page from scrolling", () => {
    screenIs(true);
    const { container, unmount } = render(
      <PhoneSheet label="Trip assistant" onClose={() => {}}><p>chat</p></PhoneSheet>,
    );
    const sheet = screen.getByRole("dialog", { name: "Trip assistant" });
    expect(sheet).toHaveClass("wp-sheet");
    expect(sheet).toHaveTextContent("chat");
    expect(container).not.toHaveTextContent("chat");
    expect(document.body.style.overflow).toBe("hidden");
    unmount();
    expect(document.body.style.overflow).toBe("");
  });

  it("closes on Escape on phones", () => {
    screenIs(true);
    const onClose = vi.fn();
    render(<PhoneSheet label="Additional activities" onClose={onClose}><p>list</p></PhoneSheet>);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

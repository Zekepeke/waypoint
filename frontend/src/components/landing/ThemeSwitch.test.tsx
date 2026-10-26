import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ThemeSwitch, { THEME_KEY } from "@/components/landing/ThemeSwitch";

describe("ThemeSwitch", () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.theme;
    // jsdom has neither; the switch falls back to a plain cross-fade without them.
    window.matchMedia = vi.fn().mockReturnValue({ matches: false }) as unknown as typeof window.matchMedia;
  });
  afterEach(() => {
    delete document.documentElement.dataset.theme;
  });

  it("starts in day mode and flips to night and back, remembering the choice", async () => {
    render(<ThemeSwitch />);
    const user = userEvent.setup();
    const sw = screen.getByRole("switch", { name: "Night mode" });
    expect(sw).toHaveAttribute("aria-checked", "false");

    await user.click(sw);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(sw).toHaveAttribute("aria-checked", "true");
    expect(localStorage.getItem(THEME_KEY)).toBe("dark");

    await user.click(sw);
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(sw).toHaveAttribute("aria-checked", "false");
    expect(localStorage.getItem(THEME_KEY)).toBe("light");
  });

  it("applies a saved night choice, and gives the light theme back when the landing unmounts", async () => {
    localStorage.setItem(THEME_KEY, "dark");
    const { unmount } = render(<ThemeSwitch />);
    expect(document.documentElement.dataset.theme).toBe("dark");
    // The switch hears about the change through a MutationObserver, a tick later.
    await waitFor(() => expect(screen.getByRole("switch", { name: "Night mode" })).toHaveAttribute("aria-checked", "true"));
    unmount();
    expect(document.documentElement.dataset.theme).toBeUndefined();
  });
});

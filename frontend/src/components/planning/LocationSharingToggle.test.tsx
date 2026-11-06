import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import LocationSharingToggle from "@/components/planning/LocationSharingToggle";
import type { LocationSharingStatus } from "@/lib/useLocationSharing";

const toggle = () => screen.getByRole("switch", { name: "Share my location with trip members" });

function renderToggle(enabled: boolean, status: LocationSharingStatus, onToggle = vi.fn()) {
  const { container } = render(<LocationSharingToggle enabled={enabled} status={status} onToggle={onToggle} />);
  return { hint: () => (container.firstChild as HTMLElement).getAttribute("title"), onToggle };
}

describe("LocationSharingToggle", () => {
  it("is off until sharing is turned on, and turns it on", () => {
    const { hint, onToggle } = renderToggle(false, "off");
    expect(toggle()).toHaveAttribute("aria-checked", "false");
    expect(screen.getByText("Location off")).toBeInTheDocument();
    expect(hint()).toBe("Share your live location with this trip's members while the planner is open");
    fireEvent.click(toggle());
    expect(onToggle).toHaveBeenCalledTimes(1);
  });

  it("shows when it's sharing, and turns sharing off", () => {
    const { hint, onToggle } = renderToggle(true, "sharing");
    expect(toggle()).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("Sharing location")).toBeInTheDocument();
    expect(hint()).toBe("Trip members can see where you are. Turn off to stop sharing.");
    fireEvent.click(toggle());
    expect(onToggle).toHaveBeenCalledTimes(1);
  });

  it("waits on the browser's permission", () => {
    const { hint } = renderToggle(true, "requesting");
    expect(screen.getByText("Locating…")).toBeInTheDocument();
    expect(hint()).toBe("Waiting for your browser's location permission");
  });

  it.each([
    ["denied", "Location blocked"],
    ["unavailable", "Location unavailable"],
  ] as const)("says the location is %s, and that members still see the last one sent", (status, text) => {
    const { hint } = renderToggle(true, status);
    expect(screen.getByText(text)).toHaveClass("text-red-600");
    expect(hint()).toMatch(/Members still see your last shared location until you turn sharing off\.$/);
    expect(toggle()).toBeEnabled();
  });

  it("doesn't mention a last location when sharing is off", () => {
    const { hint } = renderToggle(false, "denied");
    expect(hint()).toBe("Allow location for this site in your browser settings to keep it updated");
  });

  it("can't be turned on where the browser can't share its location, but can still be turned off", () => {
    renderToggle(false, "unsupported");
    expect(screen.getByText("Location not supported")).toBeInTheDocument();
    expect(toggle()).toBeDisabled();

    cleanup();
    renderToggle(true, "unsupported");
    expect(toggle()).toBeEnabled();
  });
});

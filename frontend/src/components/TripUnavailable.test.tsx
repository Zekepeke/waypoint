import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import TripUnavailable from "@/components/TripUnavailable";

const base = { loginHref: "/login?next=%2Ftrip-planning%3Fid%3Dx", onRetry: vi.fn(), onBack: vi.fn() };

describe("TripUnavailable", () => {
  it("keeps the signed-in wording and action for a trip you can't open", () => {
    render(<TripUnavailable {...base} reason="private" signedIn />);
    expect(screen.getByText("You don't have access to this trip")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back to My Trips" })).toBeInTheDocument();
  });

  it("tells a signed-out visitor a private trip is private and offers login, coming back to it", () => {
    render(<TripUnavailable {...base} reason="private" signedIn={false} />);
    expect(screen.getByText("This trip is private")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute("href", base.loginHref);
    expect(screen.getByRole("link", { name: "Browse trips" })).toHaveAttribute("href", "/browse");
    expect(screen.queryByText(/My Trips/)).not.toBeInTheDocument();
  });

  it("tells a signed-out visitor a missing trip is missing, without asking them to log in", () => {
    render(<TripUnavailable {...base} reason="missing" signedIn={false} />);
    expect(screen.getByText("We can't find this trip")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Log in" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to home" })).toHaveAttribute("href", "/");
  });

  it("offers a retry when a trip fails to load, to anyone", async () => {
    const onRetry = vi.fn();
    const { rerender } = render(<TripUnavailable {...base} onRetry={onRetry} reason="load-failed" signedIn={false} />);
    expect(screen.getByText("We couldn't load this trip")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("link", { name: "Back to home" })).toBeInTheDocument();

    rerender(<TripUnavailable {...base} onRetry={onRetry} reason="load-failed" signedIn />);
    expect(screen.getByRole("button", { name: "Back to My Trips" })).toBeInTheDocument();
  });
});

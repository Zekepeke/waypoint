import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { signedIn } from "@/test/authContext";
import { router, setPathname } from "@/test/navigation";
import { routes } from "@/lib/routes";

import ProfilePage from "./page";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

const tab = (name: RegExp) => screen.getByRole("button", { name });

beforeEach(() => {
  router.replace.mockReset();
  signedIn({ preferences: { styles: ["food", "museums", "nightlife"] } as never });
});

describe("the profile page", () => {
  it("opens on the tab the link names, and on Account & username with none", async () => {
    setPathname("/profile", "tab=preferences");
    const { unmount } = render(<ProfilePage />);
    expect(await screen.findByRole("button", { name: /Trip Preferences/i })).toHaveAttribute("aria-pressed", "true");
    unmount();

    setPathname("/profile");
    render(<ProfilePage />);
    expect(await screen.findByRole("button", { name: /Account & Username/i })).toHaveAttribute("aria-pressed", "true");
  });

  it("puts the tab picked in the URL, so the account menu's Account & username link goes back to it", async () => {
    setPathname("/profile");
    render(<ProfilePage />);
    await userEvent.click(await screen.findByRole("button", { name: /Trip Preferences/i }));
    expect(tab(/Trip Preferences/i)).toHaveAttribute("aria-pressed", "true");
    expect(router.replace).toHaveBeenLastCalledWith("/profile?tab=preferences", { scroll: false });
    expect(routes.account).toBe("/profile?tab=username");
  });

  it("has no New Itinerary button and no count of trip styles under the username", async () => {
    setPathname("/profile");
    render(<ProfilePage />);
    await screen.findByRole("button", { name: /Account & Username/i });
    expect(screen.queryByRole("link", { name: /New Itinerary/i })).toBeNull();
    expect(screen.queryByText(/trip styles? favored/i)).toBeNull();
  });
});

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import SiteHeader from "@/components/SiteHeader";
import { auth, authLoading, needsProfile, signedIn, signedOut } from "@/test/authContext";
import { setPathname } from "@/test/navigation";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

const primaryNav = () => screen.getByRole("navigation", { name: "Primary" });

describe("SiteHeader", () => {
  it("isn't shown over the trip planner, which has its own way back, but is everywhere else", () => {
    signedIn();
    setPathname("/trip-planning", "id=trip-1");
    const { container, unmount } = render(<SiteHeader />);
    expect(container).toBeEmptyDOMElement();
    unmount();
    setPathname("/trip-album", "id=trip-1");
    render(<SiteHeader />);
    expect(screen.getByRole("navigation", { name: "Primary" })).toBeInTheDocument();
  });

  it("signed out: shows Log in and Sign up, and no app links", () => {
    signedOut();
    setPathname("/");
    render(<SiteHeader />);
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Sign up" })).toHaveAttribute("href", "/register");
    expect(screen.queryByRole("link", { name: "My Trips" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Log out" })).not.toBeInTheDocument();
  });

  it("signed in: shows My Trips, Create Trip and the account menu, not Log in / Sign up", () => {
    signedIn();
    setPathname("/trips");
    render(<SiteHeader />);
    const links = within(primaryNav());
    expect(links.getByRole("link", { name: "My Trips" })).toHaveAttribute("href", "/trips");
    expect(links.getByRole("link", { name: "Create Trip" })).toHaveAttribute("href", "/trips/create");
    expect(links.getByRole("link", { name: "Browse Trips" })).toHaveAttribute("href", "/browse");
    // Settings moved into the account menu.
    expect(links.queryByRole("link", { name: "Settings" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Account: traveler" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "Log in" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign up" })).not.toBeInTheDocument();
  });

  it("opens the account menu with the profile link and Log out", async () => {
    signedIn();
    setPathname("/trips");
    render(<SiteHeader />);
    const user = userEvent.setup();
    const account = screen.getByRole("button", { name: "Account: traveler" });
    // The mobile menu has its own copy, hidden until the Menu button opens it.
    expect(screen.queryByRole("button", { name: "Log out" })).not.toBeInTheDocument();

    await user.click(account);
    expect(account).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: "Account & username" })).toHaveAttribute("href", "/profile");
    expect(screen.getByRole("link", { name: "Trip preferences" })).toHaveAttribute("href", "/profile?tab=preferences");
    expect(screen.getByRole("link", { name: "Password & security" })).toHaveAttribute("href", "/profile?tab=password");
    await user.click(screen.getByRole("button", { name: "Log out" }));
    expect(auth.logout).toHaveBeenCalled();
  });

  it("closes the account menu with Escape and returns focus to it", async () => {
    signedIn();
    setPathname("/trips");
    render(<SiteHeader />);
    const user = userEvent.setup();
    const account = screen.getByRole("button", { name: "Account: traveler" });
    await user.click(account);
    await user.keyboard("{Escape}");
    expect(account).toHaveAttribute("aria-expanded", "false");
    expect(account).toHaveFocus();
  });

  it("while auth is loading, renders both sets of buttons, each marked for the data-auth CSS to pick", () => {
    authLoading();
    setPathname("/trips");
    render(<SiteHeader />);
    // The app links are there from the first frame, shown only to a browser marked signed in (<html data-auth="in">).
    const myTrips = within(primaryNav()).getByRole("link", { name: "My Trips" });
    expect(myTrips.closest(".wp-auth-in")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Menu" })).toHaveClass("wp-auth-in");
    // Log in / Sign up are there too, shown only when the browser isn't marked.
    expect(screen.getByRole("link", { name: "Log in" }).closest(".wp-auth-out")).not.toBeNull();
    expect(screen.getByRole("link", { name: "Sign up" }).closest(".wp-auth-out")).not.toBeNull();
  });

  it("while auth is loading, the account chip shows this browser's saved profile", () => {
    localStorage.setItem(
      "waypoint-auth",
      JSON.stringify({ uid: "uid-1", profile: { userId: "uid-1", username: "saved-name", email: "s@example.com",
        profilePictureUrl: null, authProvider: "password" } }),
    );
    authLoading();
    setPathname("/trips");
    render(<SiteHeader />);
    expect(screen.getByRole("button", { name: "Account: saved-name" }).closest(".wp-auth-in")).not.toBeNull();
    localStorage.clear();
  });

  it("once auth has answered, renders only the true set, unmarked", () => {
    signedIn();
    setPathname("/trips");
    render(<SiteHeader />);
    expect(document.querySelector(".wp-auth-in, .wp-auth-out")).toBeNull();
    expect(screen.queryByRole("link", { name: "Log in" })).not.toBeInTheDocument();
  });

  it("hides the app links until the profile exists", () => {
    needsProfile();
    setPathname("/complete-profile");
    render(<SiteHeader />);
    expect(screen.queryByRole("navigation", { name: "Primary" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Menu" })).not.toBeInTheDocument();
  });

  it.each([
    ["/trips", "My Trips"],
    ["/trips/create", "Create Trip"],
    ["/browse", "Browse Trips"],
    ["/game", "Play"],
  ])("marks the active route with aria-current: %s -> %s", (path, label) => {
    signedIn();
    setPathname(path);
    render(<SiteHeader />);
    const current = within(primaryNav()).getAllByRole("link").filter((a) => a.hasAttribute("aria-current"));
    expect(current.map((a) => a.textContent)).toEqual([label]);
    expect(current[0]).toHaveAttribute("aria-current", "page");
  });

  it("marks nothing on a route that is not in the nav", () => {
    signedIn();
    setPathname("/somewhere-else");
    render(<SiteHeader />);
    expect(document.querySelector("[aria-current]")).toBeNull();
  });

  it("marks the account menu as current on the profile page", () => {
    signedIn();
    setPathname("/profile");
    render(<SiteHeader />);
    expect(screen.getByRole("button", { name: "Account: traveler" })).toHaveAttribute("aria-current", "page");
    expect(document.querySelectorAll("[aria-current]")).toHaveLength(1);
  });

  it.each(["/weather", "/calendar", "/trip-album"])("shows the app nav on %s too", (path) => {
    signedIn();
    setPathname(path);
    render(<SiteHeader />);
    expect(within(primaryNav()).getByRole("link", { name: "My Trips" })).toBeInTheDocument();
  });

  describe("mobile menu", () => {
    it("opens from the Menu button and closes with Escape, returning focus to the button", async () => {
      signedIn();
      setPathname("/trips");
      render(<SiteHeader />);
      const user = userEvent.setup();
      const button = screen.getByRole("button", { name: "Menu" });
      const menu = screen.getByRole("navigation", { name: "Mobile", hidden: true }).parentElement as HTMLElement;

      expect(button).toHaveAttribute("aria-expanded", "false");
      expect(menu).not.toBeVisible();

      await user.click(button);
      expect(button).toHaveAttribute("aria-expanded", "true");
      expect(menu).toBeVisible();
      expect(within(menu).getByRole("link", { name: "Create Trip" })).toBeVisible();

      await user.keyboard("{Escape}");
      expect(button).toHaveAttribute("aria-expanded", "false");
      expect(menu).not.toBeVisible();
      expect(button).toHaveFocus();
    });

    it("closes when the Menu button is pressed again", async () => {
      signedIn();
      setPathname("/trips");
      render(<SiteHeader />);
      const user = userEvent.setup();
      const button = screen.getByRole("button", { name: "Menu" });
      await user.click(button);
      await user.click(button);
      expect(button).toHaveAttribute("aria-expanded", "false");
    });

    it("closes on a pointer press outside the header", async () => {
      signedIn();
      setPathname("/trips");
      render(<SiteHeader />);
      const user = userEvent.setup();
      const button = screen.getByRole("button", { name: "Menu" });
      await user.click(button);
      await user.click(document.body);
      expect(button).toHaveAttribute("aria-expanded", "false");
    });
  });
});

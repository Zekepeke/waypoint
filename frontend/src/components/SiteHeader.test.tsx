import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import SiteHeader from "@/components/SiteHeader";
import { authLoading, needsProfile, signedIn, signedOut } from "@/test/authContext";
import { setPathname } from "@/test/navigation";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

const primaryNav = () => screen.getByRole("navigation", { name: "Primary" });

describe("SiteHeader", () => {
  it("signed out: shows Log in and Sign up, and no app links", () => {
    signedOut();
    setPathname("/");
    render(<SiteHeader />);
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Sign up" })).toHaveAttribute("href", "/register");
    expect(screen.queryByRole("link", { name: "My Trips" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Log out" })).not.toBeInTheDocument();
  });

  it("signed in: shows My Trips, Create Trip, Settings and the user menu, not Log in / Sign up", () => {
    signedIn();
    setPathname("/trips");
    render(<SiteHeader />);
    const links = within(primaryNav());
    expect(links.getByRole("link", { name: "My Trips" })).toHaveAttribute("href", "/trips");
    expect(links.getByRole("link", { name: "Create Trip" })).toHaveAttribute("href", "/trips/create");
    expect(links.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/profile?tab=preferences");
    // UserMenu is rendered for desktop and again in the mobile menu.
    expect(screen.getAllByRole("link", { name: /traveler/ })[0]).toHaveAttribute("href", "/profile");
    expect(screen.getAllByRole("button", { name: "Log out" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("link", { name: "Log in" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign up" })).not.toBeInTheDocument();
  });

  it("renders no auth-dependent controls while auth is loading", () => {
    authLoading();
    setPathname("/");
    render(<SiteHeader />);
    expect(screen.queryByRole("link", { name: "Log in" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "My Trips" })).not.toBeInTheDocument();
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
    ["/profile", "Settings"],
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

  it.each(["/weather", "/calendar", "/trip-planning", "/trip-planning/abc"])("renders nothing on %s, which draws its own header", (path) => {
    signedIn();
    setPathname(path);
    const { container } = render(<SiteHeader />);
    expect(container).toBeEmptyDOMElement();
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

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import RequireAuth from "@/components/auth/RequireAuth";
import { auth, authLoading, needsProfile, profileFailed, signedIn, signedOut } from "@/test/authContext";
import { router, setPathname } from "@/test/navigation";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

function renderGuarded() {
  return render(
    <RequireAuth>
      <p>Secret trips</p>
    </RequireAuth>,
  );
}

describe("RequireAuth", () => {
  it("redirects a signed-out user to login, remembering where they were going", () => {
    signedOut();
    setPathname("/trips", "?tab=past");
    renderGuarded();
    expect(router.replace).toHaveBeenCalledWith(`/login?next=${encodeURIComponent("/trips?tab=past")}`);
    expect(screen.queryByText("Secret trips")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toBeInTheDocument();
  });

  it("shows the page to a signed-in user without redirecting", () => {
    signedIn();
    setPathname("/trips");
    renderGuarded();
    expect(screen.getByText("Secret trips")).toBeInTheDocument();
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("shows the skeleton while auth loads, renders nothing protected, and does not redirect yet", () => {
    authLoading();
    setPathname("/trips");
    renderGuarded();
    expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading...")).toBeInTheDocument();
    expect(screen.queryByText("Secret trips")).not.toBeInTheDocument();
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("sends a signed-in user with no profile to finish signup", () => {
    needsProfile();
    setPathname("/trips");
    renderGuarded();
    expect(router.replace).toHaveBeenCalledWith(`/complete-profile?next=${encodeURIComponent("/trips")}`);
    expect(screen.queryByText("Secret trips")).not.toBeInTheDocument();
  });

  it("offers a retry when the profile could not be loaded", async () => {
    profileFailed();
    setPathname("/trips");
    renderGuarded();
    expect(screen.getByRole("alert")).toHaveTextContent("couldn't load your profile");
    expect(screen.queryByText("Secret trips")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(auth.refreshProfile).toHaveBeenCalledTimes(1);
  });
});

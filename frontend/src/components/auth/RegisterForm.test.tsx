import { FirebaseError } from "firebase/app";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import RegisterForm from "@/components/auth/RegisterForm";
import { ApiError, createProfile, isUsernameAvailable } from "@/lib/api";
import { auth } from "@/test/authContext";
import { router } from "@/test/navigation";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  createProfile: vi.fn(),
  isUsernameAvailable: vi.fn(),
}));

async function fill({ email = "new@example.com", username = "  Trip_Fan ", password = "secret1", confirm = "secret1" } = {}) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email address"), email);
  await user.type(screen.getByLabelText("Username"), username);
  await user.type(screen.getByLabelText("Password"), password);
  await user.type(screen.getByLabelText("Confirm password"), confirm);
  await user.click(screen.getByRole("button", { name: "Create account" }));
}

describe("RegisterForm", () => {
  it("shows a validation error for a short password and creates nothing", async () => {
    render(<RegisterForm />);
    await fill({ password: "abc", confirm: "abc" });
    expect(screen.getByText("Password must be at least 6 characters.")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInvalid();
    expect(auth.createAccount).not.toHaveBeenCalled();
    expect(createProfile).not.toHaveBeenCalled();
  });

  it("shows an error when the passwords differ", async () => {
    render(<RegisterForm />);
    await fill({ confirm: "different" });
    expect(screen.getByText("Passwords do not match.")).toBeInTheDocument();
    expect(auth.createAccount).not.toHaveBeenCalled();
  });

  it("shows the username rules for a bad username", async () => {
    render(<RegisterForm />);
    await fill({ username: "A!" });
    expect(screen.getByLabelText("Username")).toBeInvalid();
    expect(screen.getByRole("alert")).toHaveTextContent("3-20 characters");
    expect(auth.createAccount).not.toHaveBeenCalled();
  });

  it("on success creates the Auth account, then the profile with the normalized username, then redirects", async () => {
    vi.mocked(isUsernameAvailable).mockResolvedValue(true);
    vi.mocked(createProfile).mockResolvedValue({} as never);
    render(<RegisterForm />);
    await fill();

    expect(isUsernameAvailable).toHaveBeenCalledWith("trip_fan");
    expect(auth.createAccount).toHaveBeenCalledWith("new@example.com", "secret1");
    expect(createProfile).toHaveBeenCalledWith("trip_fan");
    expect(auth.refreshProfile).toHaveBeenCalledTimes(1);
    expect(router.replace).toHaveBeenCalledWith("/trips");
    // Order matters: no profile without an account, and no redirect before the profile is loaded.
    const order = [auth.createAccount, createProfile, auth.refreshProfile, router.replace].map(
      (fn) => vi.mocked(fn).mock.invocationCallOrder[0],
    );
    expect(order).toEqual([...order].sort((a, b) => a - b));
  });

  it("does not create an Auth account when the username is taken", async () => {
    vi.mocked(isUsernameAvailable).mockResolvedValue(false);
    render(<RegisterForm />);
    await fill();
    expect(await screen.findByText("That username is taken. Choose a different username.")).toBeInTheDocument();
    expect(auth.createAccount).not.toHaveBeenCalled();
  });

  it("says a username isn't allowed, before any account is made", async () => {
    vi.mocked(isUsernameAvailable).mockRejectedValue(
      new ApiError(422, "CONTENT_NOT_ALLOWED", "That username isn't allowed. Choose a different one.", "username"));
    render(<RegisterForm />);
    await fill();
    expect(await screen.findByText("That username isn't allowed. Choose a different one.")).toBeInTheDocument();
    expect(auth.createAccount).not.toHaveBeenCalled();
  });

  it("shows an email error when the email is already in use", async () => {
    vi.mocked(isUsernameAvailable).mockResolvedValue(true);
    auth.createAccount.mockRejectedValueOnce(new FirebaseError("auth/email-already-in-use", "in use"));
    render(<RegisterForm />);
    await fill();
    expect(await screen.findByText("This email is already in use.")).toBeInTheDocument();
    expect(createProfile).not.toHaveBeenCalled();
  });

  it("discards the Auth account when the profile call fails on the server", async () => {
    vi.mocked(isUsernameAvailable).mockResolvedValue(true);
    vi.mocked(createProfile).mockRejectedValue(new ApiError(500, "SERVER", "boom"));
    render(<RegisterForm />);
    await fill();
    expect(await screen.findByRole("alert")).toHaveTextContent("We couldn't create your account.");
    expect(auth.discardAccount).toHaveBeenCalledTimes(1);
    expect(router.replace).not.toHaveBeenCalled();
  });
});

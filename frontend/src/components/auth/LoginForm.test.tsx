import { FirebaseError } from "firebase/app";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import LoginForm from "@/components/auth/LoginForm";
import { auth } from "@/test/authContext";
import { router, setPathname } from "@/test/navigation";

vi.mock("@/context/AuthContext", () => import("@/test/authContext"));
vi.mock("next/navigation", () => import("@/test/navigation"));

async function fillAndSubmit(email = " me@example.com ", password = "hunter22") {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email address"), email);
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("LoginForm", () => {
  it("submits the trimmed email and the password to login, then goes to My Trips", async () => {
    render(<LoginForm />);
    await fillAndSubmit();
    expect(auth.login).toHaveBeenCalledWith("me@example.com", "hunter22");
    expect(router.replace).toHaveBeenCalledWith("/trips");
  });

  it("redirects to the safe ?next= destination after success", async () => {
    setPathname("/login", "?next=/trips/create");
    render(<LoginForm />);
    await fillAndSubmit();
    expect(router.replace).toHaveBeenCalledWith("/trips/create");
  });

  it("ignores an off-site ?next=", async () => {
    setPathname("/login", "?next=//evil.example");
    render(<LoginForm />);
    await fillAndSubmit();
    expect(router.replace).toHaveBeenCalledWith("/trips");
  });

  it("shows the error and stays put on a bad password", async () => {
    auth.login.mockRejectedValueOnce(new FirebaseError("auth/invalid-credential", "bad"));
    render(<LoginForm />);
    await fillAndSubmit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.");
    expect(router.replace).not.toHaveBeenCalled();
    // The form is usable again.
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });

  it("asks for both fields without calling login when one is empty", async () => {
    render(<LoginForm />);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter your email and password.");
    expect(auth.login).not.toHaveBeenCalled();
  });

  it("starts the Google flow from the Google button and routes on its result", async () => {
    auth.loginWithGoogle.mockResolvedValueOnce("ready");
    render(<LoginForm />);
    await userEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect(auth.loginWithGoogle).toHaveBeenCalledTimes(1);
    expect(auth.login).not.toHaveBeenCalled();
    expect(router.replace).toHaveBeenCalledWith("/trips");
  });

  it("sends a new Google user to finish their profile", async () => {
    auth.loginWithGoogle.mockResolvedValueOnce("needsProfile");
    render(<LoginForm />);
    await userEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect(router.replace).toHaveBeenCalledWith("/complete-profile");
  });

  it("shows a message when the Google popup is closed", async () => {
    auth.loginWithGoogle.mockRejectedValueOnce(new FirebaseError("auth/popup-closed-by-user", "closed"));
    render(<LoginForm />);
    await userEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Sign-in canceled.");
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("Forgot password calls the handler when given, else goes to the page", async () => {
    const onForgotPassword = vi.fn();
    const { unmount } = render(<LoginForm onForgotPassword={onForgotPassword} />);
    await userEvent.click(screen.getByRole("button", { name: "Forgot password?" }));
    expect(onForgotPassword).toHaveBeenCalledTimes(1);
    unmount();

    render(<LoginForm />);
    await userEvent.click(screen.getByRole("button", { name: "Forgot password?" }));
    expect(router.push).toHaveBeenCalledWith("/forgot-password");
  });
});

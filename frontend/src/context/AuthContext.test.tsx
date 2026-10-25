import { act, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AuthProvider, useAuth } from "@/context/AuthContext";
import { getMe } from "@/lib/api";
import { emitUser, firebaseUser, listenerCount, unsubscribe } from "@/test/firebaseAuth";

vi.mock("firebase/auth", () => import("@/test/firebaseAuth"));
vi.mock("@/lib/api", () => ({ getMe: vi.fn() }));

const profile = {
  userId: "uid-1",
  username: "traveler",
  email: "traveler@example.com",
  profilePictureUrl: null,
  authProvider: "password" as const,
};

function Probe() {
  const { loading, firebaseUser, profile, needsProfile } = useAuth();
  return (
    <p data-testid="state">
      {JSON.stringify({ loading, uid: firebaseUser?.uid ?? null, username: profile?.username ?? null, needsProfile })}
    </p>
  );
}

const readState = () => JSON.parse(screen.getByTestId("state").textContent ?? "{}");

function renderProvider() {
  return render(
    <AuthProvider>
      <Probe />
    </AuthProvider>,
  );
}

describe("AuthProvider", () => {
  it("is loading until Firebase reports, then exposes the signed-in user and their profile", async () => {
    vi.mocked(getMe).mockResolvedValue(profile);
    renderProvider();
    expect(readState()).toMatchObject({ loading: true, uid: null });

    act(() => emitUser(firebaseUser("uid-1")));
    // Firebase has answered, but the profile fetch has not settled, so it is still loading.
    expect(readState()).toMatchObject({ loading: true, uid: "uid-1", username: null });

    await waitFor(() => expect(readState()).toMatchObject({ loading: false, uid: "uid-1", username: "traveler" }));
    expect(getMe).toHaveBeenCalledTimes(1);
  });

  it("settles to signed out when Firebase reports no user", () => {
    renderProvider();
    act(() => emitUser(null));
    expect(readState()).toEqual({ loading: false, uid: null, username: null, needsProfile: false });
    expect(getMe).not.toHaveBeenCalled();
  });

  it("flags needsProfile when the user is signed in but has no profile yet", async () => {
    vi.mocked(getMe).mockResolvedValue(null);
    renderProvider();
    act(() => emitUser(firebaseUser()));
    await waitFor(() => expect(readState()).toMatchObject({ loading: false, uid: "uid-1", needsProfile: true }));
  });

  it("does not refetch the profile on a token refresh for the same user", async () => {
    vi.mocked(getMe).mockResolvedValue(profile);
    renderProvider();
    act(() => emitUser(firebaseUser("uid-1")));
    await waitFor(() => expect(readState().loading).toBe(false));

    act(() => emitUser(firebaseUser("uid-1")));
    expect(getMe).toHaveBeenCalledTimes(1);
    expect(readState()).toMatchObject({ loading: false, username: "traveler" });
  });

  it("clears the user when Firebase reports a sign out", async () => {
    vi.mocked(getMe).mockResolvedValue(profile);
    renderProvider();
    act(() => emitUser(firebaseUser()));
    await waitFor(() => expect(readState().username).toBe("traveler"));

    act(() => emitUser(null));
    expect(readState()).toEqual({ loading: false, uid: null, username: null, needsProfile: false });
  });

  it("removes its Firebase listener on unmount", () => {
    const { unmount } = renderProvider();
    expect(listenerCount()).toBe(1);
    unmount();
    expect(unsubscribe).toHaveBeenCalledTimes(1);
    expect(listenerCount()).toBe(0);
  });

  it("throws a clear error when useAuth is used outside the provider", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<Probe />)).toThrow("useAuth must be used inside <AuthProvider>.");
    spy.mockRestore();
  });
});

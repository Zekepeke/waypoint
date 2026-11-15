import { act, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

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
  const { loading, firebaseUser, profile, needsProfile, profileConfirmed } = useAuth();
  return (
    <>
      <p data-testid="state">
        {JSON.stringify({ loading, uid: firebaseUser?.uid ?? null, username: profile?.username ?? null, needsProfile })}
      </p>
      <p data-testid="confirmed">{String(profileConfirmed)}</p>
    </>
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

const saveProfile = (uid: string, username: string) =>
  localStorage.setItem("waypoint-auth", JSON.stringify({ uid, profile: { ...profile, userId: uid, username } }));
const savedHint = () => JSON.parse(localStorage.getItem("waypoint-auth") ?? "null");

beforeEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset.auth;
});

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

  it("saves the profile for the next load and marks the page signed in", async () => {
    vi.mocked(getMe).mockResolvedValue(profile);
    renderProvider();
    act(() => emitUser(firebaseUser("uid-1")));
    await waitFor(() => expect(readState().loading).toBe(false));
    expect(savedHint()).toMatchObject({ uid: "uid-1", profile: { username: "traveler" } });
    expect(document.documentElement.dataset.auth).toBe("in");
    expect(screen.getByTestId("confirmed").textContent).toBe("true");
  });

  it("a returning user is ready as soon as Firebase reports them, from the saved profile, then refreshed", async () => {
    saveProfile("uid-1", "saved-name");
    let answer: (value: typeof profile) => void = () => {};
    vi.mocked(getMe).mockReturnValue(new Promise((resolve) => (answer = resolve)));
    renderProvider();

    act(() => emitUser(firebaseUser("uid-1")));
    // No wait on the backend: the saved profile is used at once, marked unconfirmed.
    expect(readState()).toMatchObject({ loading: false, uid: "uid-1", username: "saved-name", needsProfile: false });
    expect(screen.getByTestId("confirmed").textContent).toBe("false");

    await act(async () => answer(profile));
    expect(readState()).toMatchObject({ loading: false, username: "traveler" });
    expect(screen.getByTestId("confirmed").textContent).toBe("true");
    expect(savedHint().profile.username).toBe("traveler");
  });

  it("ignores a profile saved for a different user", () => {
    saveProfile("someone-else", "other");
    vi.mocked(getMe).mockReturnValue(new Promise(() => {}));
    renderProvider();
    act(() => emitUser(firebaseUser("uid-1")));
    expect(readState()).toMatchObject({ loading: true, uid: "uid-1", username: null });
  });

  it("keeps the saved profile, unconfirmed, when the refresh fails", async () => {
    saveProfile("uid-1", "saved-name");
    vi.mocked(getMe).mockRejectedValue(new Error("offline"));
    renderProvider();
    act(() => emitUser(firebaseUser("uid-1")));
    await waitFor(() => expect(getMe).toHaveBeenCalled());
    await act(async () => {});
    expect(readState()).toMatchObject({ loading: false, username: "saved-name" });
    expect(screen.getByTestId("confirmed").textContent).toBe("false");
  });

  it("drops the saved profile when the backend says there is none", async () => {
    saveProfile("uid-1", "saved-name");
    vi.mocked(getMe).mockResolvedValue(null);
    renderProvider();
    act(() => emitUser(firebaseUser("uid-1")));
    await waitFor(() => expect(readState()).toMatchObject({ needsProfile: true, username: null }));
    expect(savedHint()).toBeNull();
  });

  it("forgets the saved profile and the saved trip lists on sign out", async () => {
    saveProfile("uid-1", "saved-name");
    localStorage.setItem("waypoint_my_trips:uid-1", JSON.stringify({ savedAt: Date.now(), trips: [] }));
    document.documentElement.dataset.auth = "in";
    renderProvider();
    act(() => emitUser(null));
    expect(savedHint()).toBeNull();
    expect(localStorage.getItem("waypoint_my_trips:uid-1")).toBeNull();
    expect(document.documentElement.dataset.auth).toBeUndefined();
  });

  it("throws a clear error when useAuth is used outside the provider", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<Probe />)).toThrow("useAuth must be used inside <AuthProvider>.");
    spy.mockRestore();
  });
});

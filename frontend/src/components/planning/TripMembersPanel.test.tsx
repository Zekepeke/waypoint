import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import TripMembersPanel from "@/components/planning/TripMembersPanel";
import { ApiError, type TripMembersResponse } from "@/lib/api";

const api = vi.hoisted(() => ({
  getTripMembers: vi.fn(),
  searchUsers: vi.fn(),
  inviteUser: vi.fn(),
  removeMember: vi.fn(),
}));

vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }));

const listing: TripMembersResponse = {
  members: [
    { uid: "owner", username: "olive", role: "owner", joinedAt: "2026-01-01T00:00:00Z" },
    { uid: "ed", username: "edgar", role: "editor", joinedAt: "2026-01-02T00:00:00Z" },
  ],
  pendingInvites: [{ uid: "pend", username: "penny" }],
};

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.getTripMembers.mockResolvedValue(listing);
  api.searchUsers.mockResolvedValue([]);
  api.removeMember.mockResolvedValue({});
});

describe("TripMembersPanel", () => {
  it("shows members with Owner / Editor badges and a Pending section", async () => {
    render(<TripMembersPanel tripId="t1" currentUserId="ed" />);
    expect(await screen.findByText("@olive")).toBeInTheDocument();
    const members = within(screen.getByRole("region", { name: /^Members/ }));
    expect(members.getByText("Owner")).toBeInTheDocument();
    expect(members.getByText("Editor")).toBeInTheDocument();
    const pending = within(screen.getByRole("region", { name: /^Pending/ }));
    expect(pending.getByText("@penny")).toBeInTheDocument();
    expect(pending.getByText("Invited")).toBeInTheDocument();
  });

  it("an editor gets no search and no Remove on others, only Leave on themself", async () => {
    render(<TripMembersPanel tripId="t1" currentUserId="ed" />);
    await screen.findByText("@olive");
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Remove/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Leave trip" })).toBeInTheDocument();
  });

  it("owner: searches after 2 characters (debounced) and marks invited users", async () => {
    api.searchUsers.mockResolvedValue([
      { uid: "u1", username: "zed", invited: false },
      { uid: "u2", username: "zoe", invited: true },
    ]);
    render(<TripMembersPanel tripId="t1" currentUserId="owner" />);
    const box = await screen.findByRole("searchbox");
    const user = userEvent.setup();

    await user.type(box, "z");
    await act(async () => { await new Promise((r) => setTimeout(r, 400)); });
    expect(api.searchUsers).not.toHaveBeenCalled();

    await user.type(box, "e");
    expect(await screen.findByText("@zed")).toBeInTheDocument();
    expect(api.searchUsers).toHaveBeenCalledTimes(1);
    expect(api.searchUsers).toHaveBeenCalledWith("ze", "t1");
    expect(screen.getByRole("button", { name: "Invite" })).toBeEnabled();
    expect(screen.getAllByRole("button", { name: "Invited" })[0]).toBeDisabled();
  });

  it("owner: shows 'No users found' for an empty result", async () => {
    render(<TripMembersPanel tripId="t1" currentUserId="owner" />);
    await userEvent.setup().type(await screen.findByRole("searchbox"), "qq");
    expect(await screen.findByText("No users found")).toBeInTheDocument();
  });

  it("owner: inviting calls the API once and refreshes the list", async () => {
    api.searchUsers.mockResolvedValue([{ uid: "u1", username: "zed", invited: false }]);
    api.inviteUser.mockResolvedValue({});
    render(<TripMembersPanel tripId="t1" currentUserId="owner" />);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("searchbox"), "ze");
    await user.click(await screen.findByRole("button", { name: "Invite" }));
    expect(api.inviteUser).toHaveBeenCalledWith("t1", "u1");
    expect(api.inviteUser).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(api.getTripMembers).toHaveBeenCalledTimes(2));
    expect(await screen.findAllByRole("button", { name: "Invited" })).not.toHaveLength(0);
  });

  it("owner: Remove asks for confirmation before calling the API, then refreshes", async () => {
    const onChanged = vi.fn();
    render(<TripMembersPanel tripId="t1" currentUserId="owner" onChanged={onChanged} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Remove @edgar" }));
    expect(api.removeMember).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Remove" }));
    expect(api.removeMember).toHaveBeenCalledWith("t1", "ed");
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(api.getTripMembers).toHaveBeenCalledTimes(2);
  });

  it("an editor leaving calls onLeft", async () => {
    const onLeft = vi.fn();
    render(<TripMembersPanel tripId="t1" currentUserId="ed" onLeft={onLeft} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Leave trip" }));
    await user.click(screen.getByRole("button", { name: "Leave" }));
    await waitFor(() => expect(onLeft).toHaveBeenCalled());
    expect(api.removeMember).toHaveBeenCalledWith("t1", "ed");
  });

  it("shows the API's message and a retry when the list can't load", async () => {
    api.getTripMembers.mockRejectedValueOnce(new ApiError(403, "not_a_member", "You are not a member of this trip."));
    render(<TripMembersPanel tripId="t1" currentUserId="ed" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("You are not a member of this trip.");
    await userEvent.setup().click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("@olive")).toBeInTheDocument();
  });
});

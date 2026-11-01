import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import InviteInbox from "@/components/InviteInbox";
import type { Invite } from "@/lib/api";
import { clearInvites, refreshInvites } from "@/lib/invites";

const api = vi.hoisted(() => ({ getMyInvites: vi.fn(), acceptInvite: vi.fn(), declineInvite: vi.fn() }));
vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }));

const invite = (id: string, tripName: string, from: string): Invite => ({
  id, tripId: id, tripName, fromUid: "f", fromUsername: from, toUid: "me", toUsername: "me",
  status: "pending", createdAt: "2026-01-01T00:00:00Z", respondedAt: null,
});

beforeEach(async () => {
  Object.values(api).forEach((fn) => fn.mockReset());
  clearInvites();
  api.getMyInvites.mockResolvedValue([invite("a_me", "Rome", "olive"), invite("b_me", "Oslo", "ned")]);
  await act(async () => { await refreshInvites(); });
});

describe("InviteInbox", () => {
  it("lists pending invites with the trip name and who sent them", () => {
    render(<InviteInbox onAccepted={() => {}} />);
    expect(screen.getByText("Rome")).toBeInTheDocument();
    expect(screen.getByText("from @olive")).toBeInTheDocument();
    expect(screen.getByText("Oslo")).toBeInTheDocument();
  });

  it("renders nothing when there are no invites", async () => {
    api.getMyInvites.mockResolvedValue([]);
    await act(async () => { await refreshInvites(); });
    const { container } = render(<InviteInbox onAccepted={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("Accept joins, removes the invite and tells My Trips to reload", async () => {
    api.acceptInvite.mockResolvedValue({});
    api.getMyInvites.mockResolvedValue([invite("b_me", "Oslo", "ned")]);
    const onAccepted = vi.fn();
    render(<InviteInbox onAccepted={onAccepted} />);
    await userEvent.setup().click(screen.getAllByRole("button", { name: "Accept" })[0]);
    expect(api.acceptInvite).toHaveBeenCalledWith("a_me");
    await waitFor(() => expect(onAccepted).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByText("Rome")).not.toBeInTheDocument());
  });

  it("Decline does not reload My Trips", async () => {
    api.declineInvite.mockResolvedValue({});
    api.getMyInvites.mockResolvedValue([invite("a_me", "Rome", "olive")]); // what the server returns afterwards
    const onAccepted = vi.fn();
    render(<InviteInbox onAccepted={onAccepted} />);
    await userEvent.setup().click(screen.getAllByRole("button", { name: "Decline" })[1]);
    expect(api.declineInvite).toHaveBeenCalledWith("b_me");
    await waitFor(() => expect(screen.queryByText("Oslo")).not.toBeInTheDocument());
    expect(onAccepted).not.toHaveBeenCalled();
  });
});

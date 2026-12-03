import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import BudgetOverview from "@/components/budget/BudgetOverview";
import PaymentHandlesForm from "@/components/budget/PaymentHandlesForm";
import RoomsCard from "@/components/budget/RoomsCard";
import type { GroupBudget } from "@/lib/budget";

// The group budget (Story S3-6): the group's estimate and my share with hotels split by room, arranging the rooms,
// and the Venmo/PayPal names members pay each other back with.
const updateProfile = vi.fn();

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  updateProfile: (...args: unknown[]) => updateProfile(...args),
}));

function member(userId: string) {
  return { userId, username: userId, photoUrl: null, role: "editor", venmo: null, paypal: null };
}

// Three travelers; the hotel is $600 a room for the stay: "me" and "ana" share one, "ben" has one alone.
function budget(extra: Partial<GroupBudget["estimate"]> = {}, rest: Partial<GroupBudget> = {}): GroupBudget {
  return {
    tripId: "t1", tripName: "Lisbon",
    estimate: {
      travelers: 3, budgetPerPersonUsd: 1000, groupBudgetUsd: 3000, status: "within", perPersonUsd: 800,
      groupUsd: 2400,
      lines: [
        { key: "flights", label: "Flights", perPersonUsd: 400, groupUsd: 1200, estimated: false, note: "" },
        { key: "lodging", label: "Hotels", perPersonUsd: 400, groupUsd: 1200, estimated: false, note: "" },
      ],
      rooms: [
        { id: "room-1", name: "Room 1", memberIds: ["me", "ana"], stayUsd: 600, perMemberUsd: 300 },
        { id: "room-2", name: "Room 2", memberIds: ["ben"], stayUsd: 600, perMemberUsd: 600 },
      ],
      members: [
        { userId: "me", username: "me", roomId: "room-1", lodgingUsd: 300, shareUsd: 700 },
        { userId: "ana", username: "ana", roomId: "room-1", lodgingUsd: 300, shareUsd: 700 },
        { userId: "ben", username: "ben", roomId: "room-2", lodgingUsd: 600, shareUsd: 1000 },
      ],
      lodgingIncluded: true, message: "The group is on budget.",
      ...extra,
    },
    members: [member("me"), member("ana"), member("ben")],
    expenses: [], settlements: [], balances: [], payments: [],
    spentCents: 12_000, myShareCents: 6000, myPaidCents: 0, myNetCents: -6000,
    ...rest,
  };
}

function tile(label: string): HTMLElement {
  const labels = screen.getAllByText(label, { selector: ".wp-stat > .wp-stat-label" });
  expect(labels).toHaveLength(1);
  return labels[0].closest(".wp-stat") as HTMLElement;
}

describe("BudgetOverview", () => {
  it("shows the group's estimated total and my own share, with my hotel room's split counted", () => {
    render(<BudgetOverview budget={budget()} myUid="me" />);
    expect(within(tile("Group estimate")).getByText("$2,400")).toBeInTheDocument();
    expect(within(tile("Group estimate")).getByText("of $3,000 budget")).toBeInTheDocument();
    // Flights $400 + half of a $600 room: $700, not the even $800 a head.
    expect(within(tile("Your share")).getByText("$700")).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "Your share: $700 of $1,000" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Hotels: $300, 43%" })).toBeInTheDocument();
  });

  it("switches the breakdown to the whole group's costs", async () => {
    const user = userEvent.setup();
    render(<BudgetOverview budget={budget()} myUid="me" />);
    await user.click(screen.getByRole("tab", { name: "Whole group" }));
    expect(screen.getByRole("button", { name: "Hotels: $1,200, 50%" })).toBeInTheDocument();
  });

  it("says what I owe and what's been spent", () => {
    render(<BudgetOverview budget={budget()} myUid="me" />);
    expect(within(tile("You owe")).getByText("$60.00")).toBeInTheDocument();
    expect(within(tile("Spent so far")).getByText("$120.00")).toBeInTheDocument();
    expect(within(tile("Spent so far")).getByText("your part $60.00")).toBeInTheDocument();
  });

  it("says when the group is over budget", () => {
    render(<BudgetOverview budget={budget({ status: "over", groupUsd: 3600, message: "$600 over." })} myUid="me" />);
    expect(screen.getByRole("heading", { name: "Over budget" })).toBeInTheDocument();
    expect(screen.getByText("$600 over.")).toBeInTheDocument();
  });

  it("travelling alone shows just my estimate, without a group or balance", () => {
    const solo = budget({ travelers: 1, groupBudgetUsd: null, members: [], rooms: [] }, { members: [member("me")] });
    render(<BudgetOverview budget={solo} myUid="me" />);
    expect(screen.queryByText("Group estimate")).not.toBeInTheDocument();
    expect(screen.queryByText("You owe")).not.toBeInTheDocument();
    expect(within(tile("Your estimate")).getByText("$800")).toBeInTheDocument();
  });

  it("without a plan yet says so instead of a breakdown", () => {
    render(<BudgetOverview budget={budget({ status: "no_plan", lines: [], message: "Plan the trip first." })} myUid="me" />);
    expect(screen.getByText("Plan the trip first.")).toBeInTheDocument();
    expect(screen.queryByText("Where the money goes")).not.toBeInTheDocument();
  });
});

describe("RoomsCard", () => {
  it("splits each room's price among whoever shares it", () => {
    render(<RoomsCard budget={budget()} myUid="me" canEdit={false} onSave={vi.fn()} />);
    const [shared, alone] = screen.getAllByRole("listitem").filter((li) => li.querySelector(".font-semibold.flex-1"));
    expect(within(shared).getByText("$300")).toBeInTheDocument();
    expect(within(shared).getByText("You")).toBeInTheDocument();
    expect(within(alone).getByText("$600")).toBeInTheDocument();
    expect(within(alone).getByText("ben")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Rearrange" })).not.toBeInTheDocument();
  });

  it("lets an editor move someone to a room of their own and saves it", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn().mockResolvedValue(true);
    render(<RoomsCard budget={budget()} myUid="me" canEdit onSave={onSave} />);
    await user.click(screen.getByRole("button", { name: "Rearrange" }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Move ana to" }), "new");
    await user.click(screen.getByRole("button", { name: "Save rooms" }));
    expect(onSave).toHaveBeenCalledWith([
      { id: "room-1", name: "Room 1", memberIds: ["me"] },
      { id: "room-2", name: "Room 2", memberIds: ["ben"] },
      { id: "room-3", name: "Room 3", memberIds: ["ana"] },
    ]);
  });

  it("isn't shown to someone travelling alone", () => {
    const { container } = render(<RoomsCard budget={budget({ travelers: 1 })} myUid="me" canEdit onSave={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("PaymentHandlesForm", () => {
  beforeEach(() => {
    updateProfile.mockReset();
  });

  it("saves the Venmo and PayPal names tidied, as pasted from the apps", async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn().mockResolvedValue(undefined);
    updateProfile.mockResolvedValue({});
    render(<PaymentHandlesForm onSaved={onSaved} />);
    await user.type(screen.getByLabelText("Venmo username"), "@ana-v_22");
    await user.type(screen.getByLabelText("PayPal.me name"), "https://www.paypal.me/AnaPP/");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(updateProfile).toHaveBeenCalledWith({ paymentHandles: { venmo: "ana-v_22", paypal: "AnaPP" } });
    expect(onSaved).toHaveBeenCalled();
    expect(await screen.findByRole("status")).toHaveTextContent("Saved");
  });

  it("won't save names that can't be real", async () => {
    const user = userEvent.setup();
    render(<PaymentHandlesForm onSaved={vi.fn()} />);
    await user.type(screen.getByLabelText("Venmo username"), "abc");
    await user.type(screen.getByLabelText("PayPal.me name"), "not a name!");
    expect(screen.getByText(/5 to 30 letters/)).toBeInTheDocument();
    expect(screen.getByText(/up to 20 letters and numbers/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(updateProfile).not.toHaveBeenCalled();
  });

  it("clears a name by saving it empty, and says why when saving fails", async () => {
    const user = userEvent.setup();
    updateProfile.mockImplementation(async () => {
      throw new Error("offline");
    });
    render(<PaymentHandlesForm initial={{ venmo: "ana-v", paypal: null }} onSaved={vi.fn()} />);
    await user.clear(screen.getByLabelText("Venmo username"));
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(updateProfile).toHaveBeenCalledWith({ paymentHandles: { venmo: null, paypal: null } });
    expect(await screen.findByRole("alert")).toHaveTextContent("couldn't be saved");
  });
});

import { act, render, renderHook, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AddExpenseModal from "@/components/budget/AddExpenseModal";
import BalancesCard from "@/components/budget/BalancesCard";
import SpentHere from "@/components/budget/SpentHere";
import { expensesAt, type Expense, type GroupBudget } from "@/lib/budget";
import { useGroupBudget } from "@/lib/useGroupBudget";

// The group budget (Story S3-6) on the page: the add-expense form's splits, settling up, a place's "Spent here",
// and the budget staying live.
type Listener = { next: (snap: unknown) => void };
const listeners: Listener[] = [];
const addExpense = vi.fn();
const getGroupBudget = vi.fn();
const readReceipt = vi.fn();

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: null }, getFirestoreDb: () => Promise.resolve({}) }));
vi.mock("firebase/firestore", () => ({
  doc: (_db: unknown, ...path: string[]) => path,
  onSnapshot: (_path: string[], next: Listener["next"]) => {
    listeners.push({ next });
    return () => {};
  },
}));
vi.mock("@/lib/budget", async (original) => ({
  ...(await original<typeof import("@/lib/budget")>()),
  addExpense: (...args: unknown[]) => addExpense(...args),
  getGroupBudget: (...args: unknown[]) => getGroupBudget(...args),
  readReceipt: (...args: unknown[]) => readReceipt(...args),
}));

function member(userId: string, extra: Partial<GroupBudget["members"][number]> = {}) {
  return { userId, username: userId, photoUrl: null, role: "editor", venmo: null, paypal: null, ...extra };
}

function budget(extra: Partial<GroupBudget> = {}): GroupBudget {
  return {
    tripId: "t1", tripName: "Lisbon",
    estimate: { travelers: 3, budgetPerPersonUsd: 1000, groupBudgetUsd: 3000, status: "within", perPersonUsd: 900,
      groupUsd: 2700, lines: [], rooms: [], members: [], lodgingIncluded: false, message: "" },
    members: [member("me"), member("ana", { venmo: "ana-v", paypal: "anapp" }), member("ben")],
    expenses: [], settlements: [], balances: [], payments: [],
    spentCents: 0, myShareCents: 0, myPaidCents: 0, myNetCents: 0,
    ...extra,
  };
}

function expense(extra: Partial<Expense> = {}): Expense {
  return {
    id: "e1", title: "Dinner", category: "food", amountCents: 12_000, paidBy: "ana", splitMode: "equal",
    participants: ["ana", "me"], amounts: {}, percents: {}, items: [], taxCents: 0, tipCents: 0, merchant: null,
    day: 1, location: { name: "Taberna", placeId: "p_taberna" }, shares: { ana: 6000, me: 6000 },
    usernames: {}, createdBy: "ana", createdAt: "2026-06-01T20:00:00Z", updatedAt: null, canEdit: false, ...extra,
  };
}

function openForm(props: Partial<React.ComponentProps<typeof AddExpenseModal>> = {}) {
  const onSaved = vi.fn();
  render(
    <AddExpenseModal open onClose={vi.fn()} tripId="t1" budget={budget()} myUid="me" places={[]} tripDays={4}
      onSaved={onSaved} {...props} />,
  );
  return onSaved;
}

beforeEach(() => {
  listeners.length = 0;
  addExpense.mockReset().mockResolvedValue(expense());
  getGroupBudget.mockReset();
  readReceipt.mockReset();
});

describe("AddExpenseModal", () => {
  it("splits evenly among only the people who were there", async () => {
    const onSaved = openForm();
    await userEvent.type(screen.getByLabelText("What was it"), "Dinner");
    await userEvent.type(screen.getByLabelText("Total"), "120");
    await userEvent.click(screen.getByRole("button", { name: /^ben/ })); // Ben wasn't there
    expect(screen.getByRole("button", { name: /You · \$60\.00/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add expense" }));
    expect(addExpense).toHaveBeenCalledWith("t1", expect.objectContaining({
      amountCents: 12_000, paidBy: "me", splitMode: "equal", participants: ["me", "ana"],
    }));
    expect(onSaved).toHaveBeenCalled();
  });

  it("won't save custom amounts until they add up to the total", async () => {
    openForm();
    await userEvent.type(screen.getByLabelText("What was it"), "Tickets");
    await userEvent.type(screen.getByLabelText("Total"), "100");
    await userEvent.click(screen.getByRole("tab", { name: "Amounts" }));
    await userEvent.type(screen.getByLabelText("me's amount"), "60");
    expect(screen.getByText("$40.00 left to assign")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add expense" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("ana's amount"), "40");
    expect(screen.getByRole("button", { name: "Add expense" })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "Add expense" }));
    expect(addExpense).toHaveBeenCalledWith("t1", expect.objectContaining({ amounts: { me: 6000, ana: 4000 } }));
  });

  it("reads a receipt, flags what doesn't add up, and splits the items among who had them", async () => {
    readReceipt.mockResolvedValue({
      merchant: "Taberna", date: null, currency: "USD", subtotalCents: 3600, taxCents: 360, tipCents: 720,
      totalCents: 5000, flags: ["total_mismatch"],
      items: [{ name: "Pasta", quantity: 1, priceCents: 2000 }, { name: "Salad", quantity: null, priceCents: 1600 }],
    });
    openForm();
    await userEvent.click(screen.getByRole("tab", { name: "Receipt" }));
    await userEvent.upload(screen.getByLabelText("Receipt photo"), new File(["x"], "r.png", { type: "image/png" }));
    expect(await screen.findByText(/don't add up to the total printed/)).toBeInTheDocument();
    expect(screen.getByText(/Printed total \$50\.00; these add up to \$46\.80/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add expense" })).toBeDisabled(); // items not assigned yet
    const [pasta, salad] = within(screen.getByRole("list", { name: "Receipt items" })).getAllByRole("listitem");
    await userEvent.click(within(pasta).getByRole("button", { name: "You" }));
    await userEvent.click(within(salad).getByRole("button", { name: "ana" }));
    await userEvent.click(screen.getByRole("button", { name: "Add expense" }));
    expect(addExpense).toHaveBeenCalledWith("t1", expect.objectContaining({
      title: "Taberna", splitMode: "items", amountCents: 4680, taxCents: 360, tipCents: 720,
    }));
  });

  it("starts from the place it's logged at, with the plan's estimate as a hint", () => {
    openForm({ preset: { title: "Taberna", category: "food", day: 2, location: { name: "Taberna", placeId: "p1" },
      estimatedCostUsd: 30 },
    places: [{ key: "p1", name: "Taberna", placeId: "p1", day: 2, isMeal: true }] });
    expect(screen.getByLabelText("What was it")).toHaveValue("Taberna");
    expect(screen.getByLabelText("Where")).toHaveValue("p1");
    expect(screen.getByLabelText("Day")).toHaveValue("2");
    expect(screen.getByText(/estimated about \$30 a person/)).toBeInTheDocument();
  });

  it("shows someone else's expense read-only", () => {
    openForm({ expense: expense() });
    expect(screen.getByText(/Only whoever added or paid for it/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });
});

describe("BalancesCard", () => {
  it("lets the one who owes pay with Venmo or PayPal, and mark it paid", async () => {
    const onMarkPaid = vi.fn().mockResolvedValue(true);
    const links = { venmo: "https://venmo.com/ana-v?txn=pay&amount=60.00&note=Lisbon%20%28Waypoint%29",
      paypal: "https://paypal.me/anapp/60.00USD", note: "Lisbon (Waypoint)" };
    render(<BalancesCard budget={budget({ myNetCents: -6000,
      payments: [{ fromUid: "me", fromUsername: "me", toUid: "ana", toUsername: "ana", amountCents: 6000, links }] })}
      myUid="me" onMarkPaid={onMarkPaid} onUndo={vi.fn()} onCopied={vi.fn()} />);
    expect(screen.getByText("You owe $60.00.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Pay with Venmo" })).toHaveAttribute("href", links.venmo);
    expect(screen.getByRole("link", { name: "Pay with PayPal" })).toHaveAttribute("href", links.paypal);
    await userEvent.click(screen.getByRole("button", { name: "Mark as paid" }));
    expect(onMarkPaid).toHaveBeenCalledWith(expect.objectContaining({ toUid: "ana", amountCents: 6000 }), "venmo");
  });

  it("says when the person owed hasn't saved Venmo or PayPal", () => {
    render(<BalancesCard budget={budget({ payments: [{ fromUid: "me", fromUsername: "me", toUid: "ben",
      toUsername: "ben", amountCents: 500, links: { venmo: null, paypal: null, note: "" } }] })}
      myUid="me" onMarkPaid={vi.fn()} onUndo={vi.fn()} onCopied={vi.fn()} />);
    expect(screen.getByText(/ben hasn't added Venmo or PayPal/)).toBeInTheDocument();
  });
});

describe("Spent here", () => {
  it("lists what the group logged at a place and opens each", async () => {
    const onOpen = vi.fn();
    const at = expensesAt([expense(), expense({ id: "e2", location: { name: "Elsewhere", placeId: "p2" } })],
      { placeId: "p_taberna", name: "Taberna" });
    render(<SpentHere expenses={at} estimatedCostUsd={30} onOpen={onOpen} />);
    expect(screen.getByText(/Spent here: \$120\.00 · 1 expense/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /View Dinner/ }));
    expect(onOpen).toHaveBeenCalledWith(at[0]);
  });
});

describe("useGroupBudget", () => {
  it("loads the budget and loads it again when another member changes it", async () => {
    getGroupBudget.mockResolvedValue(budget());
    renderHook(() => useGroupBudget("t1", true));
    await act(async () => {});
    expect(getGroupBudget).toHaveBeenCalledTimes(1);
    act(() => listeners.at(-1)!.next({ data: () => ({ version: "a" }) })); // what's there already
    await act(async () => {});
    expect(getGroupBudget).toHaveBeenCalledTimes(1);
    act(() => listeners.at(-1)!.next({ data: () => ({ version: "b" }) })); // someone added an expense
    await act(async () => {});
    expect(getGroupBudget).toHaveBeenCalledTimes(2);
  });
});

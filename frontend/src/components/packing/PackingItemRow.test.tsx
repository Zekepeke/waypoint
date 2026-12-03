import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import PackingItemRow from "@/components/packing/PackingItemRow";
import PackingProgress from "@/components/packing/PackingProgress";
import { EVERYONE, type PackingItem } from "@/lib/packing";

// The packing list (Story 4): one item's row (check off, who's bringing it, edit, remove) and "X of Y packed".
const members = [{ uid: "me", username: "me" }, { uid: "ana", username: "ana" }];
const options = [
  { value: "", label: "Not assigned" },
  { value: EVERYONE, label: "Everyone" },
  { value: "me", label: "Me" },
  { value: "ana", label: "ana" },
];

function item(fields: Partial<PackingItem> = {}): PackingItem {
  return { id: "umbrella", name: "Umbrella", category: "Gear", quantity: 1, source: "suggested", assignee: "me",
    packedBy: {}, ...fields };
}

function renderRow(fields: Partial<PackingItem> = {}) {
  const handlers = { onToggle: vi.fn(), onAssign: vi.fn(), onEdit: vi.fn(), onRemove: vi.fn() };
  render(
    <ul>
      <PackingItemRow item={item(fields)} myUid="me" assigneeOptions={options} members={members} {...handlers} />
    </ul>,
  );
  return handlers;
}

describe("PackingItemRow", () => {
  it("shows the item with its quantity and why it was suggested", () => {
    renderRow({ quantity: 2, reason: "Rain likely on Day 2 (60% chance)" });
    expect(screen.getByText("×2")).toBeInTheDocument();
    expect(screen.getByText("Rain likely on Day 2 (60% chance)")).toBeInTheDocument();
  });

  it("checks an item off and back on", async () => {
    const user = userEvent.setup();
    const { onToggle } = renderRow();
    await user.click(screen.getByRole("checkbox", { name: /Umbrella/ }));
    expect(onToggle).toHaveBeenCalledWith(true);
  });

  it("shows a checked-off item as packed, and unchecking it sends false", async () => {
    const user = userEvent.setup();
    const { onToggle } = renderRow({ packedBy: { me: "2026-12-01T00:00:00Z" } });
    const box = screen.getByRole("checkbox", { name: /Umbrella/ });
    expect(box).toBeChecked();
    await user.click(box);
    expect(onToggle).toHaveBeenCalledWith(false);
  });

  it("on an item for everyone, counts only my own copy as mine, and says who has packed theirs", () => {
    renderRow({ assignee: EVERYONE, packedBy: { ana: "2026-12-01T00:00:00Z" } });
    expect(screen.getByRole("checkbox", { name: /Umbrella/ })).not.toBeChecked();
    expect(screen.getByText("Packed by ana.")).toBeInTheDocument();
    expect(screen.getByText("1/2")).toBeInTheDocument();
  });

  it("changes who's bringing it, to a member, everyone or nobody", async () => {
    const user = userEvent.setup();
    const { onAssign } = renderRow();
    const select = screen.getByRole("combobox", { name: "Who's bringing Umbrella" });
    expect(select).toHaveValue("me");
    await user.selectOptions(select, "ana");
    await user.selectOptions(select, EVERYONE);
    await user.selectOptions(select, "");
    expect(onAssign.mock.calls).toEqual([["ana"], [EVERYONE], [null]]);
  });

  it("edits and removes the item", async () => {
    const user = userEvent.setup();
    const { onEdit, onRemove } = renderRow();
    await user.click(screen.getByRole("button", { name: "Edit Umbrella" }));
    await user.click(screen.getByRole("button", { name: "Remove Umbrella" }));
    expect(onEdit).toHaveBeenCalled();
    expect(onRemove).toHaveBeenCalled();
  });
});

describe("PackingProgress", () => {
  it("shows X of Y packed for me and for the whole group", () => {
    render(<PackingProgress mine={{ packed: 3, total: 4 }} group={{ packed: 5, total: 10 }} memberCount={2} />);
    expect(screen.getByRole("progressbar", { name: "Your packing: 3 of 4 packed" })).toHaveAttribute("aria-valuenow", "3");
    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Whole group (2): 5 of 10 packed" })).toBeInTheDocument();
  });

  it("travelling alone shows just mine, and an empty list as 0%", () => {
    render(<PackingProgress mine={{ packed: 0, total: 0 }} group={{ packed: 0, total: 0 }} memberCount={1} />);
    expect(screen.getAllByRole("progressbar")).toHaveLength(1);
    expect(screen.getByText("0%")).toBeInTheDocument();
  });
});

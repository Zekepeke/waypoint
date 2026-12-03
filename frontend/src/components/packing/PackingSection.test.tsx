import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import PackingSection from "@/components/packing/PackingSection";
import { EVERYONE, groupByAssignee, type PackingItem } from "@/lib/packing";

const members = [{ uid: "me", username: "me" }];
const options = [
  { value: "", label: "Not assigned" },
  { value: EVERYONE, label: "Everyone" },
  { value: "me", label: "Me" },
  { value: "g_camera", label: "Camera gear" },
];

function item(id: string, fields: Partial<PackingItem> = {}): PackingItem {
  return { id, name: id, category: "Misc", quantity: 1, source: "custom", assignee: null, packedBy: {}, ...fields };
}

function renderSection(key: string, items: PackingItem[], handlers: Partial<React.ComponentProps<typeof PackingSection>> = {}) {
  const section = groupByAssignee(items, members, "me", [{ id: "g_camera", name: "Camera gear" }]).find((s) => s.key === key)!;
  const props = {
    onToggle: vi.fn(), onAssign: vi.fn(), onEdit: vi.fn(), onRemove: vi.fn(),
    onAdd: vi.fn().mockResolvedValue(true), onDelete: vi.fn(), onDeleteCategory: vi.fn(), ...handlers,
  };
  render(<PackingSection section={section} myUid="me" assigneeOptions={options} members={members} {...props} />);
  return props;
}

describe("PackingSection", () => {
  it("shows each category in a block of its own", () => {
    renderSection(EVERYONE, [
      item("socks", { assignee: EVERYONE, category: "Clothing" }),
      item("charger", { assignee: EVERYONE, category: "Electronics" }),
    ]);
    expect(screen.getByRole("heading", { name: "Clothing" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Electronics" })).toBeInTheDocument();
  });

  it("adds an item straight into the section, without asking who brings it", async () => {
    const user = userEvent.setup();
    const { onAdd } = renderSection("g_camera", [item("tripod", { assignee: "g_camera" })]);
    await user.click(screen.getByRole("button", { name: "Add an item to Camera gear" }));
    expect(screen.queryByText("Who's bringing it")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Item"), "Spare batteries");
    await user.click(screen.getByRole("button", { name: "Add to Camera gear" }));
    expect(onAdd).toHaveBeenCalledWith(expect.objectContaining({ name: "Spare batteries", assignee: "g_camera" }));
  });

  it("adds to Not assigned as nobody's", async () => {
    const user = userEvent.setup();
    const { onAdd } = renderSection("unassigned", [item("stove")]);
    await user.click(screen.getByRole("button", { name: "Add an item to Not assigned yet" }));
    await user.type(screen.getByLabelText("Item"), "Cooler");
    await user.click(screen.getByRole("button", { name: "Add to Not assigned yet" }));
    expect(onAdd).toHaveBeenCalledWith(expect.objectContaining({ name: "Cooler", assignee: null }));
  });

  it("can delete the group's sections and Everyone, but not a person's", async () => {
    const user = userEvent.setup();
    const { onDelete } = renderSection("g_camera", []);
    await user.click(screen.getByRole("button", { name: "Delete Camera gear" }));
    expect(onDelete).toHaveBeenCalled();
    expect(screen.getByText(/Nothing here yet/)).toBeInTheDocument();
  });

  it("has no delete for a member's section (only for its categories)", () => {
    renderSection("me", [item("hat", { assignee: "me" })]);
    expect(screen.queryByRole("button", { name: "Delete You" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete Misc from You" })).toBeInTheDocument();
  });

  it("deletes one category's block from the section", async () => {
    const user = userEvent.setup();
    const { onDeleteCategory } = renderSection("me", [
      item("hat", { assignee: "me", category: "Clothing" }),
      item("charger", { assignee: "me", category: "Electronics" }),
    ]);
    await user.click(screen.getByRole("button", { name: "Delete Clothing from You" }));
    expect(onDeleteCategory).toHaveBeenCalledWith(expect.objectContaining({ category: "Clothing" }));
  });

  it("stays open in You when everything in it is checked off", () => {
    renderSection("me", [item("board games", { assignee: "me", packedBy: { me: "2026-12-01T00:00:00Z" } })]);
    expect(screen.getByText("All packed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Collapse You" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("board games")).toBeInTheDocument();
  });

  it("folds away and back open", async () => {
    const user = userEvent.setup();
    renderSection(EVERYONE, [item("socks", { assignee: EVERYONE })]);
    await user.click(screen.getByRole("button", { name: "Collapse Everyone" }));
    expect(screen.getByRole("button", { name: "Expand Everyone" })).toHaveAttribute("aria-expanded", "false");
    await user.click(screen.getByRole("button", { name: "Expand Everyone" }));
    expect(screen.getByRole("button", { name: "Collapse Everyone" })).toHaveAttribute("aria-expanded", "true");
  });
});

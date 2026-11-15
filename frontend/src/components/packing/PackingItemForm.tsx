"use client";

import { useState, type FormEvent } from "react";

import Dropdown, { type DropdownOption } from "@/components/Dropdown";
import { Button, Input } from "@/components/ui";
import { PACKING_CATEGORIES, type PackingCategory, type PackingItemInput } from "@/lib/packing";

export const UNASSIGNED = "";

interface PackingItemFormProps {
  /** Who an item can go to: "" (nobody yet), "everyone", or members' uids, with labels. */
  assigneeOptions: DropdownOption[];
  initial?: PackingItemInput;
  submitLabel: string;
  onSubmit: (item: PackingItemInput) => Promise<boolean>;
  onCancel?: () => void;
  /** Lay the fields out in a row (the add bar) rather than stacked (the edit dialog). */
  inline?: boolean;
  /** Adding to one section: who brings it is that section's, so there's no picker for it. */
  fixedAssignee?: boolean;
  /** Put the cursor in the name field at once (a form opened by a click). */
  autoFocus?: boolean;
}

const EMPTY: PackingItemInput = { name: "", category: "Misc", quantity: 1, assignee: null };

/** An item's name, category, quantity and who brings it: adding one, or editing one. */
export default function PackingItemForm({
  assigneeOptions,
  initial = EMPTY,
  submitLabel,
  onSubmit,
  onCancel,
  inline = false,
  fixedAssignee = false,
  autoFocus = false,
}: PackingItemFormProps) {
  const [name, setName] = useState(initial.name);
  const [category, setCategory] = useState<PackingCategory>(initial.category);
  const [quantity, setQuantity] = useState(String(initial.quantity));
  const [assignee, setAssignee] = useState(initial.assignee ?? UNASSIGNED);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const trimmed = name.trim();
    const qty = Number(quantity);
    if (!trimmed) return setError("Give the item a name.");
    if (trimmed.length > 80) return setError("Keep the name under 80 characters.");
    if (!Number.isInteger(qty) || qty < 1 || qty > 99) return setError("Quantity is a whole number from 1 to 99.");
    setError(null);
    setSaving(true);
    const ok = await onSubmit({ name: trimmed, category, quantity: qty, assignee: assignee === UNASSIGNED ? null : assignee });
    setSaving(false);
    if (ok && !initial.name) {
      setName("");
      setQuantity("1");
    }
  }

  const categoryOptions = PACKING_CATEGORIES.map((c) => ({ value: c, label: c }));

  return (
    <form onSubmit={submit} noValidate className={inline ? "flex flex-wrap items-end gap-3" : "flex flex-col gap-4"}>
      <Input
        label="Item"
        value={name}
        onChange={(e) => setName(e.target.value)}
        placeholder="e.g. Board games"
        maxLength={80}
        autoFocus={autoFocus}
        error={error}
        wrapperClassName={inline ? "flex-1 min-w-[12rem]" : undefined}
      />
      <div className={inline ? "w-40" : undefined}>
        <Dropdown label="Category" options={categoryOptions} value={category} onChange={(v) => setCategory(v as PackingCategory)} />
      </div>
      <Input
        label="Qty"
        type="number"
        inputMode="numeric"
        min={1}
        max={99}
        value={quantity}
        onChange={(e) => setQuantity(e.target.value)}
        wrapperClassName={inline ? "w-20" : undefined}
      />
      {!fixedAssignee && (
        <div className={inline ? "w-48" : undefined}>
          <Dropdown label="Who's bringing it" options={assigneeOptions} value={assignee} onChange={setAssignee} />
        </div>
      )}
      <div className="flex gap-2">
        {onCancel && (
          <Button type="button" variant="secondary" onClick={onCancel} disabled={saving}>
            Cancel
          </Button>
        )}
        <Button type="submit" loading={saving}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}

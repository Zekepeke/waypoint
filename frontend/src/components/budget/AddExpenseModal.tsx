"use client";

import { useMemo, useRef, useState } from "react";

import "@/components/budget/budget.css";
import { CATEGORY_STYLE } from "@/components/budget/visuals";
import { Button, Input, Modal } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  addExpense,
  CATEGORIES,
  deleteExpense,
  readReceipt,
  updateExpense,
  type Expense,
  type ExpenseCategory,
  type ExpenseInput,
  type ExpensePlace,
  type ExpensePreset,
  type GroupBudget,
  type ReceiptFlag,
  type SplitMode,
} from "@/lib/budget";
import { centsInput, formatCents, formatUsd, parseCents } from "@/lib/money";
import { equalSplit, itemSplit, percentSplit, percentTotal, sumCents } from "@/lib/splits";

const MODES: { value: SplitMode; label: string }[] = [
  { value: "equal", label: "Equally" },
  { value: "amounts", label: "Amounts" },
  { value: "percent", label: "Percent" },
  { value: "items", label: "Receipt" },
];

const CUSTOM = "__custom__";

const FLAG_TEXT: Record<ReceiptFlag, string> = {
  unreadable: "No items could be read. Add them below, or try a sharper photo.",
  items_dont_match_subtotal: "The items read don't add up to the receipt's subtotal. Check for a missed or misread line.",
  total_mismatch: "The items, tax and tip don't add up to the total printed. Check the tax and tip.",
  not_usd: "This receipt isn't in US dollars. Enter the amounts in dollars before saving.",
};

interface ItemRow {
  key: number;
  name: string;
  price: string;
  memberIds: string[];
}

export interface AddExpenseModalProps {
  open: boolean;
  onClose: () => void;
  tripId: string;
  budget: GroupBudget;
  myUid: string;
  /** The trip's places, for "Where" (and the trip's length, for "Day"). */
  places: ExpensePlace[];
  tripDays: number;
  /** An expense to open (edited when the caller may, else shown read-only), or a preset from a place. */
  expense?: Expense | null;
  preset?: ExpensePreset | null;
  /** After a save or delete, with what to tell the traveler. */
  onSaved: (message: string) => void;
}

function initialPlace(location: Expense["location"], places: ExpensePlace[]): { key: string; custom: string } {
  if (!location) return { key: "", custom: "" };
  const known = places.find((p) => (location.placeId && p.placeId === location.placeId) || p.name === location.name);
  return known ? { key: known.key, custom: "" } : { key: CUSTOM, custom: location.name };
}

export default function AddExpenseModal(props: AddExpenseModalProps) {
  // Mounted fresh for each expense or place it opens on (the parent keys it), so its fields start from them.
  const { open, onClose, tripId, budget, myUid, places, tripDays, expense, preset, onSaved } = props;
  const order = useMemo(() => budget.members.map((m) => m.userId), [budget.members]);
  const name = (uid: string) => budget.members.find((m) => m.userId === uid)?.username || expense?.usernames[uid] || "Someone";
  const readOnly = Boolean(expense && !expense.canEdit);

  const startPlace = initialPlace(expense?.location ?? preset?.location ?? null, places);
  const [title, setTitle] = useState(expense?.title ?? preset?.title ?? "");
  const [category, setCategory] = useState<ExpenseCategory>(expense?.category ?? preset?.category ?? "food");
  const [amount, setAmount] = useState(centsInput(expense?.amountCents));
  const [paidBy, setPaidBy] = useState(expense?.paidBy ?? myUid);
  const [mode, setMode] = useState<SplitMode>(expense?.splitMode ?? "equal");
  const [participants, setParticipants] = useState<string[]>(
    expense?.splitMode === "equal" ? expense.participants : order,
  );
  const [amounts, setAmounts] = useState<Record<string, string>>(
    Object.fromEntries(Object.entries(expense?.amounts ?? {}).map(([k, v]) => [k, centsInput(v)])),
  );
  const [percents, setPercents] = useState<Record<string, string>>(
    Object.fromEntries(Object.entries(expense?.percents ?? {}).map(([k, v]) => [k, String(v)])),
  );
  // Rows are keyed by a counter; the saved items take the first keys.
  const nextKey = useRef(expense?.items.length ?? 0);
  const [items, setItems] = useState<ItemRow[]>(() =>
    (expense?.items ?? []).map((i, n) => ({ key: n, name: i.name, price: centsInput(i.priceCents), memberIds: i.memberIds })),
  );
  const [tax, setTax] = useState(centsInput(expense?.splitMode === "items" ? expense.taxCents : null));
  const [tip, setTip] = useState(centsInput(expense?.splitMode === "items" ? expense.tipCents : null));
  const [merchant, setMerchant] = useState(expense?.merchant ?? "");
  const [flags, setFlags] = useState<ReceiptFlag[]>([]);
  const [printedTotal, setPrintedTotal] = useState<number | null>(null);
  const [day, setDay] = useState<number | null>(expense?.day ?? preset?.day ?? null);
  const [placeKey, setPlaceKey] = useState(startPlace.key);
  const [customPlace, setCustomPlace] = useState(startPlace.custom);
  const [reading, setReading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  // ---- what it comes to, and each person's part ----
  const itemCents = items.map((i) => parseCents(i.price, true));
  const taxCents = parseCents(tax) ?? 0;
  const tipCents = parseCents(tip) ?? 0;
  const receiptTotal = itemCents.every((c) => c != null) ? sumCents(itemCents as number[]) + taxCents + tipCents : null;
  const totalCents = mode === "items" ? receiptTotal : parseCents(amount);

  const preview = ((): { shares: Record<string, number>; problem: string | null } => {
    if (totalCents == null || totalCents <= 0) return { shares: {}, problem: "Enter what it cost." };
    if (mode === "equal") {
      if (participants.length === 0) return { shares: {}, problem: "Pick who was there." };
      return { shares: equalSplit(totalCents, participants), problem: null };
    }
    if (mode === "amounts") {
      if (Object.values(amounts).some((v) => v.trim() && parseCents(v) == null)) {
        return { shares: {}, problem: "Enter each amount as dollars and cents." };
      }
      const shares = Object.fromEntries(
        Object.entries(amounts).map(([k, v]) => [k, parseCents(v) ?? 0] as const).filter(([, v]) => v > 0),
      );
      const left = totalCents - sumCents(shares);
      if (left !== 0) {
        return { shares, problem: left > 0 ? `${formatCents(left)} left to assign` : `${formatCents(-left)} too much` };
      }
      return { shares, problem: null };
    }
    if (mode === "percent") {
      const parsed = Object.fromEntries(
        Object.entries(percents).filter(([, v]) => v.trim()).map(([k, v]) => [k, Number(v)]),
      );
      if (Object.values(parsed).some((v) => !Number.isFinite(v) || v < 0)) {
        return { shares: {}, problem: "Enter each percentage as a number." };
      }
      const whole = percentTotal(parsed);
      if (Math.abs(whole - 10_000) > 1) {
        return { shares: {}, problem: `${(whole / 100).toFixed(2).replace(/\.00$/, "")}% of 100% assigned` };
      }
      return { shares: percentSplit(totalCents, parsed, order), problem: null };
    }
    if (items.length === 0) return { shares: {}, problem: "Scan a receipt or add its items." };
    if (itemCents.some((c) => c == null)) return { shares: {}, problem: "Enter each item's price." };
    if (items.some((i) => i.memberIds.length === 0)) return { shares: {}, problem: "Assign every item to who had it." };
    const shares = itemSplit(
      items.map((i, n) => ({ name: i.name, priceCents: itemCents[n] as number, memberIds: i.memberIds })),
      taxCents, tipCents, order,
    );
    if (Object.values(shares).some((c) => c < 0)) return { shares, problem: "A discount is more than someone's items." };
    return { shares, problem: null };
  })();

  const canSave = !readOnly && !busy && title.trim().length > 0 && preview.problem === null;

  // ---- receipt ----
  async function scan(file: File) {
    setReading(true);
    setError(null);
    try {
      const read = await readReceipt(tripId, file);
      setItems(read.items.filter((i) => i.priceCents != null).map((i) => ({
        key: nextKey.current++, name: i.name, price: centsInput(i.priceCents), memberIds: [],
      })));
      setTax(read.taxCents ? centsInput(read.taxCents) : "");
      setTip(read.tipCents ? centsInput(read.tipCents) : "");
      setPrintedTotal(read.totalCents);
      setFlags(read.flags);
      if (read.merchant) {
        setMerchant(read.merchant);
        if (!title.trim()) setTitle(read.merchant);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That receipt couldn't be read. Try again, or add the items by hand.");
    } finally {
      setReading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  function updateItem(key: number, change: Partial<ItemRow>) {
    setItems((rows) => rows.map((r) => (r.key === key ? { ...r, ...change } : r)));
  }

  function toggle(list: string[], uid: string): string[] {
    return list.includes(uid) ? list.filter((u) => u !== uid) : [...list, uid];
  }

  // ---- saving ----
  function payload(): ExpenseInput {
    const place = placeKey === CUSTOM
      ? (customPlace.trim() ? { name: customPlace.trim() } : null)
      : (() => {
          const p = places.find((x) => x.key === placeKey);
          return p ? { name: p.name, placeId: p.placeId, lat: p.lat ?? null, lng: p.lng ?? null } : null;
        })();
    const base: ExpenseInput = {
      title: title.trim(), category, amountCents: totalCents as number, paidBy, splitMode: mode,
      merchant: merchant.trim() || null, day, location: place,
    };
    if (mode === "equal") return { ...base, participants };
    if (mode === "amounts") {
      return { ...base, amounts: preview.shares };
    }
    if (mode === "percent") {
      return { ...base, percents: Object.fromEntries(Object.entries(percents).filter(([, v]) => v.trim()).map(([k, v]) => [k, Number(v)])) };
    }
    return {
      ...base, taxCents, tipCents,
      items: items.map((i, n) => ({ name: i.name.trim() || "Item", priceCents: itemCents[n] as number, memberIds: i.memberIds })),
    };
  }

  async function save() {
    if (!canSave) return;
    setBusy(true);
    setError(null);
    try {
      if (expense) await updateExpense(tripId, expense.id, payload());
      else await addExpense(tripId, payload());
      onSaved(expense ? "Expense saved." : `Added ${title.trim()}.`);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That expense couldn't be saved. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!expense) return;
    setBusy(true);
    try {
      await deleteExpense(tripId, expense.id);
      onSaved("Expense deleted.");
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That expense couldn't be deleted. Try again.");
      setConfirmDelete(false);
    } finally {
      setBusy(false);
    }
  }

  const chip = (selected: boolean) =>
    `wp-chip text-xs ${selected ? "" : "opacity-80"}`;

  return (
    <Modal
      open={open}
      onClose={onClose}
      busy={busy || reading}
      size="wide"
      title={readOnly ? title || "Expense" : expense ? "Edit expense" : "Add an expense"}
      description={readOnly ? `Added by ${name(expense!.createdBy)}. Only whoever added or paid for it, or the trip's owner, can change it.` : undefined}
      footer={readOnly ? (
        <Button variant="secondary" onClick={onClose}>Close</Button>
      ) : (
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <div>
            {expense && !confirmDelete && (
              <Button variant="ghost" onClick={() => setConfirmDelete(true)} disabled={busy}>Delete</Button>
            )}
            {expense && confirmDelete && (
              <span className="flex items-center gap-2 text-sm">
                Delete it for everyone?
                <Button variant="danger" size="sm" onClick={remove} loading={busy}>Delete</Button>
                <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(false)}>Keep</Button>
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
            <Button onClick={save} loading={busy} disabled={!canSave}>{expense ? "Save" : "Add expense"}</Button>
          </div>
        </div>
      )}
    >
      <fieldset disabled={readOnly} className="flex flex-col gap-4 border-0 p-0 m-0 min-w-0">
        {error && <p role="alert" className="wp-helper wp-helper--error">{error}</p>}

        <div className="grid gap-3 sm:grid-cols-2">
          <Input label="What was it" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120}
            placeholder="Dinner at Taberna" />
          {mode !== "items" ? (
            <Input label="Total" value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal"
              placeholder="0.00" error={amount.trim() && parseCents(amount) == null ? "Enter dollars and cents, like 42.50" : null}
              hint={preset?.estimatedCostUsd ? `The plan estimated about ${formatUsd(preset.estimatedCostUsd)} a person here` : undefined} />
          ) : (
            <div className="wp-field">
              <span className="wp-label">Total</span>
              <p className="mt-2 text-lg font-semibold">{receiptTotal != null ? formatCents(receiptTotal) : "—"}</p>
              <p className="wp-helper">The items, tax and tip together.</p>
            </div>
          )}
        </div>

        <div>
          <span className="wp-label">Category</span>
          <div role="radiogroup" aria-label="Category" className="mt-2 flex flex-wrap gap-2">
            {CATEGORIES.map((c) => {
              const on = category === c.value;
              return (
                <button key={c.value} type="button" role="radio" aria-checked={on} onClick={() => setCategory(c.value)}
                  className="inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-semibold cursor-pointer transition-colors"
                  style={on
                    ? { background: CATEGORY_STYLE[c.value].color, borderColor: CATEGORY_STYLE[c.value].color, color: "#fff" }
                    : { background: "transparent", borderColor: "var(--color-border-strong)", color: "var(--color-text-primary)" }}>
                  <span style={{ color: on ? "#fff" : CATEGORY_STYLE[c.value].color, display: "inline-flex" }}>
                    {CATEGORY_STYLE[c.value].icon}
                  </span>
                  {c.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="wp-field">
            <span className="wp-label">Paid by</span>
            <select className="wp-control bg-select mt-1" value={paidBy} onChange={(e) => setPaidBy(e.target.value)}>
              {budget.members.map((m) => (
                <option key={m.userId} value={m.userId}>{m.userId === myUid ? "You" : m.username}</option>
              ))}
            </select>
          </label>
          <label className="wp-field">
            <span className="wp-label">Day</span>
            <select className="wp-control bg-select mt-1" value={day ?? ""} onChange={(e) => setDay(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Not a day in particular</option>
              {Array.from({ length: tripDays }, (_, i) => <option key={i} value={i + 1}>Day {i + 1}</option>)}
            </select>
          </label>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="wp-field">
            <span className="wp-label">Where</span>
            <select className="wp-control bg-select mt-1" value={placeKey} onChange={(e) => setPlaceKey(e.target.value)}>
              <option value="">Not at a place in particular</option>
              {places.map((p) => <option key={p.key} value={p.key}>{p.name} (Day {p.day})</option>)}
              <option value={CUSTOM}>Somewhere else…</option>
            </select>
          </label>
          {placeKey === CUSTOM && (
            <Input label="Place name" value={customPlace} onChange={(e) => setCustomPlace(e.target.value)} maxLength={120} />
          )}
        </div>

        <div>
          <span className="wp-label">Split</span>
          <div role="tablist" aria-label="How to split it" className="mt-2 flex flex-wrap gap-2">
            {MODES.map((m) => (
              <button key={m.value} type="button" role="tab" aria-selected={mode === m.value} className="wp-chip text-xs"
                onClick={() => setMode(m.value)}>
                {m.label}
              </button>
            ))}
          </div>
        </div>

        {mode === "equal" && (
          <div>
            <p className="text-sm text-muted mb-2">Who was there? It&apos;s split evenly among them; nobody else&apos;s balance changes.</p>
            <div className="flex flex-wrap gap-2">
              {budget.members.map((m) => (
                <button key={m.userId} type="button" aria-pressed={participants.includes(m.userId)}
                  className={chip(participants.includes(m.userId))}
                  onClick={() => setParticipants((list) => toggle(list, m.userId))}>
                  {m.userId === myUid ? "You" : m.username}
                  {participants.includes(m.userId) && preview.shares[m.userId] != null && ` · ${formatCents(preview.shares[m.userId])}`}
                </button>
              ))}
            </div>
          </div>
        )}

        {(mode === "amounts" || mode === "percent") && (
          <div className="flex flex-col gap-2">
            {budget.members.map((m) => {
              const value = mode === "amounts" ? amounts[m.userId] ?? "" : percents[m.userId] ?? "";
              return (
                <label key={m.userId} className="flex items-center gap-3">
                  <span className="w-32 truncate text-sm">{m.userId === myUid ? "You" : m.username}</span>
                  <span className="relative block w-40">
                    {mode === "amounts" && <span className="absolute left-3 top-1/2 -translate-y-1/2 text-sm text-muted">$</span>}
                    <input className="wp-control" style={mode === "amounts" ? { paddingLeft: "1.5rem" } : undefined}
                      inputMode="decimal" value={value} aria-label={`${m.username}'s ${mode === "amounts" ? "amount" : "percentage"}`}
                      onChange={(e) => (mode === "amounts"
                        ? setAmounts((a) => ({ ...a, [m.userId]: e.target.value }))
                        : setPercents((p) => ({ ...p, [m.userId]: e.target.value })))} />
                    {mode === "percent" && <span className="absolute right-3 top-1/2 -translate-y-1/2 text-sm text-muted">%</span>}
                  </span>
                  {mode === "percent" && preview.shares[m.userId] != null && (
                    <span className="text-sm text-muted">{formatCents(preview.shares[m.userId])}</span>
                  )}
                </label>
              );
            })}
          </div>
        )}

        {mode === "items" && (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <input ref={fileInput} type="file" accept="image/png,image/jpeg,image/webp,application/pdf" className="sr-only"
                aria-label="Receipt photo" onChange={(e) => { const f = e.target.files?.[0]; if (f) void scan(f); }} />
              <Button variant="secondary" size="sm" onClick={() => fileInput.current?.click()} loading={reading}>
                {items.length ? "Scan another receipt" : "Scan a receipt"}
              </Button>
              <span className="text-xs text-muted">A photo or PDF. Check what&apos;s read, then tap who had each item.</span>
            </div>
            {flags.length > 0 && (
              <div role="status" className="rounded-lg border border-amber/60 bg-amber/10 px-3 py-2 text-sm">
                {flags.map((f) => <p key={f}>{FLAG_TEXT[f]}</p>)}
                {printedTotal != null && receiptTotal != null && printedTotal !== receiptTotal && (
                  <p className="mt-1 font-semibold">Printed total {formatCents(printedTotal)}; these add up to {formatCents(receiptTotal)}.</p>
                )}
              </div>
            )}
            {merchant && <p className="text-sm text-muted">{merchant}</p>}
            <ul className="flex flex-col gap-3" aria-label="Receipt items">
              {items.map((item, n) => (
                <li key={item.key} className="rounded-lg border border-border p-3 flex flex-col gap-2">
                  <div className="flex items-center gap-2">
                    {/* .wp-control is width:100%, so the row's widths are set inline: the name takes the room left */}
                    <input className="wp-control" style={{ flex: "1 1 auto", width: "auto", minWidth: 0 }} value={item.name}
                      aria-label="Item" placeholder="Item"
                      onChange={(e) => updateItem(item.key, { name: e.target.value })} />
                    <input className="wp-control" style={{ flex: "0 0 7rem", width: "7rem" }} inputMode="decimal"
                      value={item.price} aria-label={`${item.name} price`} placeholder="0.00"
                      aria-invalid={itemCents[n] == null || undefined}
                      onChange={(e) => updateItem(item.key, { price: e.target.value })} />
                    <button type="button" className="text-muted hover:text-ink bg-transparent border-0 cursor-pointer px-1"
                      aria-label={`Remove ${item.name}`} onClick={() => setItems((rows) => rows.filter((r) => r.key !== item.key))}>
                      ✕
                    </button>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {budget.members.map((m) => (
                      <button key={m.userId} type="button" aria-pressed={item.memberIds.includes(m.userId)}
                        className="wp-chip text-[11px] px-2.5 py-1"
                        onClick={() => updateItem(item.key, { memberIds: toggle(item.memberIds, m.userId) })}>
                        {m.userId === myUid ? "You" : m.username}
                      </button>
                    ))}
                    <button type="button" className="text-[11px] text-amber bg-transparent border-0 cursor-pointer"
                      onClick={() => updateItem(item.key, { memberIds: order })}>Everyone</button>
                  </div>
                </li>
              ))}
            </ul>
            <Button variant="ghost" size="sm" className="self-start"
              onClick={() => setItems((rows) => [...rows, { key: nextKey.current++, name: "", price: "", memberIds: [] }])}>
              + Add an item
            </Button>
            <div className="grid gap-3 grid-cols-2 max-w-sm">
              <Input label="Tax" value={tax} onChange={(e) => setTax(e.target.value)} inputMode="decimal" placeholder="0.00" />
              <Input label="Tip" value={tip} onChange={(e) => setTip(e.target.value)} inputMode="decimal" placeholder="0.00" />
            </div>
            {Object.keys(preview.shares).length > 0 && (
              <div>
                <span className="wp-label">Each person pays</span>
                <ul className="mt-1 text-sm">
                  {order.filter((u) => preview.shares[u] != null).map((u) => (
                    <li key={u} className="flex justify-between max-w-sm">
                      <span>{u === myUid ? "You" : name(u)}</span><span>{formatCents(preview.shares[u])}</span>
                    </li>
                  ))}
                </ul>
                <p className="wp-helper">Their items, plus tax and tip in proportion to what they had.</p>
              </div>
            )}
          </div>
        )}

        {preview.problem && (totalCents ?? 0) > 0 && (
          <p className="text-sm font-semibold text-amber" aria-live="polite">{preview.problem}</p>
        )}
      </fieldset>
    </Modal>
  );
}

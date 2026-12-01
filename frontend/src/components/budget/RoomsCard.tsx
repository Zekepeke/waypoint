"use client";

import { useState } from "react";

import Icon from "@/components/Icon";
import { Avatar } from "@/components/budget/visuals";
import { Button } from "@/components/ui";
import type { GroupBudget, RoomCost } from "@/lib/budget";
import { formatUsd } from "@/lib/money";

interface RoomsCardProps {
  budget: GroupBudget;
  myUid: string;
  /** Owners and editors arrange the rooms; everyone else sees them. */
  canEdit: boolean;
  onSave: (rooms: { id: string; name: string; memberIds: string[] }[]) => Promise<boolean>;
}

/** Who shares a room and what each person's part of it comes to: the hotel's price is for one room, split among the
 * people in it, so a person alone in a room pays all of it. Editors move people between rooms. */
export default function RoomsCard({ budget, myUid, canEdit, onSave }: RoomsCardProps) {
  const [editing, setEditing] = useState<RoomCost[] | null>(null);
  const [saving, setSaving] = useState(false);
  const rooms = editing ?? budget.estimate.rooms;
  const name = (uid: string) => (uid === myUid ? "You" : budget.members.find((m) => m.userId === uid)?.username ?? "Someone");

  if (budget.estimate.travelers < 2) return null;

  function move(uid: string, toRoom: string) {
    setEditing((current) => {
      const list = (current ?? budget.estimate.rooms).map((r) => ({ ...r, memberIds: r.memberIds.filter((m) => m !== uid) }));
      if (toRoom === "new") {
        const n = list.length + 1;
        let id = `room-${n}`;
        while (list.some((r) => r.id === id)) id = `${id}x`;
        list.push({ id, name: `Room ${n}`, memberIds: [uid], stayUsd: null, perMemberUsd: null });
      } else {
        const room = list.find((r) => r.id === toRoom);
        if (room) room.memberIds = [...room.memberIds, uid];
      }
      return list.filter((r) => r.memberIds.length > 0);
    });
  }

  async function save() {
    if (!editing) return;
    setSaving(true);
    const ok = await onSave(editing.map((r) => ({ id: r.id, name: r.name, memberIds: r.memberIds })));
    setSaving(false);
    if (ok) setEditing(null);
  }

  return (
    <section aria-labelledby="rooms-heading" className="wp-trip-card flex flex-col gap-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="rooms-heading" className="font-display text-xl font-semibold">Rooms</h2>
          <p className="text-sm text-muted">Hotel prices are per room, split among whoever shares it.</p>
        </div>
        {canEdit && !editing && <Button variant="secondary" size="sm" onClick={() => setEditing(budget.estimate.rooms)}>Rearrange</Button>}
        {editing && (
          <div className="flex shrink-0 gap-2 whitespace-nowrap">
            <Button variant="ghost" size="sm" onClick={() => setEditing(null)} disabled={saving}>Cancel</Button>
            <Button size="sm" onClick={save} loading={saving}>Save rooms</Button>
          </div>
        )}
      </div>
      <ul className="grid gap-3 sm:grid-cols-2">
        {rooms.map((room) => (
          <li key={room.id} className={`rounded-xl border p-4 ${editing ? "border-dashed border-(--palette-ink-soft)" : "border-border bg-surface"}`}>
            <div className="flex items-center gap-2.5">
              <span className="bg-cat" style={{ width: "2.1rem", height: "2.1rem", borderRadius: "0.7rem", background: "var(--palette-terracotta-100)", color: "var(--palette-terracotta)" }}>
                <Icon name="bed" size={16} />
              </span>
              <span className="font-semibold flex-1">{room.name}</span>
              {!editing && room.perMemberUsd != null && (
                <span className="text-right leading-tight">
                  <span className="block text-sm font-semibold tabular-nums">{formatUsd(room.perMemberUsd)}</span>
                  <span className="block text-[11px] text-muted">each · {formatUsd(room.stayUsd ?? 0)} room</span>
                </span>
              )}
            </div>
            <ul className="mt-3 flex flex-col gap-2">
              {room.memberIds.map((uid) => (
                <li key={uid} className="flex items-center gap-2.5 text-sm">
                  <Avatar uid={uid} name={budget.members.find((m) => m.userId === uid)?.username ?? "?"} size={26} />
                  <span className="flex-1">{name(uid)}</span>
                  {editing && (
                    <select className="wp-control bg-select py-1 text-xs" style={{ width: "auto", minHeight: "2rem" }} value={room.id}
                      aria-label={`Move ${name(uid)} to`}
                      onChange={(e) => move(uid, e.target.value)}>
                      {rooms.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
                      <option value="new">A room of their own</option>
                    </select>
                  )}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </section>
  );
}

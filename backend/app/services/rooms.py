"""Who shares a room on a trip (Story S3-6), so its hotel's price for a room is split among the people in it.

Rooms are stored on the trip (`rooms`) only once an editor arranges them. Until then, and for anyone who joins after,
people are paired up in the order they joined (the owner first): two to a room, the last one alone when there's an
odd number. Members who leave drop out of their room, and a room left empty goes. So the rooms always cover exactly
the trip's current members, without every join and leave having to rewrite them.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from app.errors import InvalidRooms
from app.schemas.trips import Room, TripMember, TripOut

ROOM_SIZE = 2  # people paired up per room by default (a double)
MAX_ROOMS = 50


def member_order(members: dict[str, TripMember]) -> list[str]:
    """The trip's members in the order they joined, the owner first."""
    def key(item: tuple[str, TripMember]) -> tuple[int, datetime, str]:
        uid, member = item
        joined = member.joined_at if member.joined_at.tzinfo else member.joined_at.replace(tzinfo=timezone.utc)
        return (0 if member.role == "owner" else 1, joined, uid)

    return [uid for uid, _ in sorted(members.items(), key=key)]


def _next_id(rooms: list[Room]) -> str:
    taken = {r.id for r in rooms}
    n = len(rooms) + 1
    while f"room-{n}" in taken:
        n += 1
    return f"room-{n}"


def effective_rooms(stored: Optional[list[Room]], member_ids: list[str]) -> list[Room]:
    """The rooms as they are now: the stored arrangement without people who've left (and rooms left empty), with
    anyone not in a room put in one that has space, else a new one. Every member is in exactly one room."""
    members = list(dict.fromkeys(member_ids))
    current = set(members)
    rooms: list[Room] = []
    placed: set[str] = set()
    for room in stored or []:
        ids = [m for m in room.member_ids if m in current and m not in placed]
        if ids:
            rooms.append(Room(id=room.id, name=room.name, member_ids=ids))
            placed.update(ids)
    for uid in members:
        if uid in placed:
            continue
        room = next((r for r in rooms if len(r.member_ids) < ROOM_SIZE), None)
        if room is None:
            room = Room(id=_next_id(rooms), name="", member_ids=[])
            rooms.append(room)
        room.member_ids.append(uid)
        placed.add(uid)
    for i, room in enumerate(rooms, 1):
        if not room.name.strip():
            room.name = f"Room {i}"
    return rooms


def rooms_for_trip(trip: TripOut) -> list[Room]:
    return effective_rooms(trip.rooms, member_order(trip.trip_members))


def check_rooms(rooms: list[Room], member_ids: list[str]) -> list[Room]:
    """An arrangement an editor sent, checked: every current member in exactly one room, nobody else, no empty rooms
    and unique ids. Returns it tidied (names trimmed, numbered when blank)."""
    members = set(member_ids)
    seen: set[str] = set()
    ids: set[str] = set()
    if len(rooms) > MAX_ROOMS:
        raise InvalidRooms(f"A trip can have at most {MAX_ROOMS} rooms.")
    tidy: list[Room] = []
    for i, room in enumerate(rooms, 1):
        if room.id in ids:
            raise InvalidRooms("Two rooms have the same id.")
        ids.add(room.id)
        if not room.member_ids:
            raise InvalidRooms("Every room needs at least one person in it.")
        for uid in room.member_ids:
            if uid not in members:
                raise InvalidRooms("Only the trip's members can be put in a room.")
            if uid in seen:
                raise InvalidRooms("Each person can only be in one room.")
            seen.add(uid)
        tidy.append(Room(id=room.id, name=room.name.strip() or f"Room {i}", member_ids=list(room.member_ids)))
    missing = members - seen
    if missing:
        raise InvalidRooms("Everyone on the trip needs a room.")
    return tidy


def room_guests(trip: TripOut) -> int:
    """How many guests a room is searched for: the most people sharing one (prices are for one room)."""
    rooms = rooms_for_trip(trip)
    return max((len(r.member_ids) for r in rooms), default=1) or 1

"""Creating rooms (direct chats between two people and group rooms) and
muting them."""

import uuid

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from chat import live_rooms
from chat.models import Membership, Room
from chat.presenters import initials, room_title

User = get_user_model()

MAX_GROUP_MEMBERS = 50
MAX_GROUP_NAME = 50


class RoomError(ValueError):
    """A request to create a room that cannot be honoured."""


def search_people(viewer, query, limit=20):
    """Active users other than the viewer whose username or name matches."""
    query = (query or "").strip().lstrip("@")
    if not query:
        return User.objects.none()
    match = (
        Q(username__icontains=query)
        | Q(first_name__icontains=query)
        | Q(last_name__icontains=query)
    )
    if " " in query:
        first, _, last = query.partition(" ")
        match |= Q(first_name__icontains=first, last_name__icontains=last.strip())
    return (
        User.objects.filter(match, is_active=True)
        .exclude(pk=viewer.pk)
        .order_by("username")[:limit]
    )


def get_or_create_direct_room(user, other):
    """The private room for exactly these two people, created if needed."""
    if other.pk == user.pk:
        raise RoomError("You can't start a chat with yourself.")
    if not other.is_active:
        raise RoomError("That account is not active.")

    # Count members in a separate query: annotating after the two membership
    # filters would count only the joined rows, not the room's full size.
    shared = Room.objects.filter(type=Room.RoomTypes.PRIVATE, members=user).filter(
        members=other
    )
    existing = (
        Room.objects.filter(pk__in=shared.values("pk"))
        .annotate(size=Count("members"))
        .filter(size=2)
        .order_by("created_at")
        .first()
    )
    if existing:
        return existing, False

    with transaction.atomic():
        names = sorted([user.username, other.username])
        room = Room.objects.create(
            name="-".join(names)[:MAX_GROUP_NAME], type=Room.RoomTypes.PRIVATE
        )
        room.members.add(user, other)
        live_rooms.room_added(room, [user, other])
    return room, True


def create_group_room(creator, name, usernames):
    """A group room named `name` with the creator and the given users."""
    name = (name or "").strip()
    if not name:
        raise RoomError("Give the group a name.")
    if len(name) > MAX_GROUP_NAME:
        raise RoomError(f"Group names can be at most {MAX_GROUP_NAME} characters.")

    wanted = {u.strip().lstrip("@") for u in usernames if u and u.strip()}
    wanted.discard(creator.username)
    if not wanted:
        raise RoomError("Add at least one other person.")
    if len(wanted) + 1 > MAX_GROUP_MEMBERS:
        raise RoomError(f"Groups can have at most {MAX_GROUP_MEMBERS} members.")

    members = list(User.objects.filter(username__in=wanted, is_active=True))
    missing = wanted - {m.username for m in members}
    if missing:
        raise RoomError("Unknown people: " + ", ".join(sorted(missing)) + ".")

    with transaction.atomic():
        room = Room.objects.create(
            name=name, type=Room.RoomTypes.GROUP, created_by=creator
        )
        Membership.objects.create(room=room, user=creator, is_admin=True)
        room.members.add(*members)
        live_rooms.room_added(room, [creator, *members])
    return room


# Mute

# "Unmute selected" takes at most this many room ids per request.
MAX_UNMUTE = 500


def set_muted(user, room, muted):
    """Mute or unmute `room` for `user` (a member). Muting an already muted
    chat keeps its original muted_at. Returns True if anything changed; a
    change refreshes the room's row in the user's own lists only."""
    with transaction.atomic():
        entry = Membership.objects.filter(room=room, user=user)
        if muted:
            changed = entry.filter(muted_at__isnull=True).update(
                muted_at=timezone.now()
            )
        else:
            changed = entry.filter(muted_at__isnull=False).update(muted_at=None)
        if changed:
            live_rooms.room_refresh(room.id, [user.pk])
    return bool(changed)


def muted_rooms(user):
    """The user's muted chats, most recently muted first: [{id, title,
    initials, is_group, muted_at}]."""
    entries = (
        Membership.objects.filter(user=user, muted_at__isnull=False)
        .select_related("room")
        .prefetch_related("room__members")
        .order_by("-muted_at", "-id")
    )
    rows = []
    for entry in entries:
        room = entry.room
        title = room_title(room, user)
        rows.append(
            {
                "id": str(room.id),
                "title": title,
                "initials": initials(title),
                "is_group": room.type == Room.RoomTypes.GROUP,
                "muted_at": entry.muted_at,
            }
        )
    return rows


def unmute_rooms(user, room_ids):
    """Unmute the given rooms for `user`. Ids that aren't the user's muted
    chats (someone else's, unknown, malformed) are ignored. At most
    MAX_UNMUTE ids are looked at. Returns the ids (strings) unmuted."""
    ids = []
    for value in list(room_ids)[:MAX_UNMUTE]:
        try:
            ids.append(uuid.UUID(str(value)))
        except ValueError:
            continue
    if not ids:
        return []
    with transaction.atomic():
        entries = Membership.objects.filter(
            user=user, room_id__in=ids, muted_at__isnull=False
        )
        changed = list(entries.values_list("room_id", flat=True))
        if changed:
            Membership.objects.filter(
                user=user, room_id__in=changed, muted_at__isnull=False
            ).update(muted_at=None)
            for room_id in changed:
                live_rooms.room_refresh(room_id, [user.pk])
    return [str(room_id) for room_id in changed]

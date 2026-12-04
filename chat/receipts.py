"""Read receipts: who has read the viewer's newest message in a room.

A receipt is shown only under the viewer's own newest conversation message
that isn't deleted, and only to a viewer who shares receipts. A reader
counts when they are a current member, can see the message (`visible_for`),
share receipts themselves, and their ReadState is at or after the message.
Receipts are reciprocal: someone who hides theirs neither shows up in
other people's receipts nor sees anyone's (see account/privacy.py).

"Everyone" means every current member who can see the message (the author
aside) has read it and none of those members hides receipts; it is never
shown as "N of M", because that would reveal who hides them.

Shapes (also in docs/websocket-protocol.md):

    receipt_for -> None or
        {"message": "<uuid>", "seen_by": [{"username", "name", "read_at"}],
         "everyone": bool}
    `seen` room frame, to one author's sockets only ->
        {"type": "seen", "user", "name", "read_at", "message", "everyone"}
"""

import logging
from collections import namedtuple

from django.db.models import BooleanField, Max, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce

from chat import realtime
from chat.models import Membership, Message, ReadState

logger = logging.getLogger(__name__)

_Member = namedtuple("_Member", "user_id username name read_at shares")

VisibleThrough = Message.visible_for.through


def _name(first, last, username):
    return f"{first or ''} {last or ''}".strip() or username


def _members(room):
    """The room's current members with their read time and whether they
    share receipts: one query, at most MAX_GROUP_MEMBERS rows."""
    last_read = ReadState.objects.filter(user_id=OuterRef("user_id"), room=room).values(
        "last_read_at"
    )[:1]
    rows = (
        Membership.objects.filter(room=room)
        .annotate(
            read_at=Subquery(last_read),
            shares=Coalesce(
                "user__preference__read_receipts",
                Value(True),
                output_field=BooleanField(),
            ),
        )
        .values_list(
            "user_id",
            "user__username",
            "user__first_name",
            "user__last_name",
            "read_at",
            "shares",
        )
    )
    return [
        _Member(user_id, username, _name(first, last, username), read_at, shares)
        for user_id, username, first, last, read_at, shares in rows
    ]


def _readers(members, author_id, created_at, visible):
    return [
        m
        for m in members
        if m.user_id != author_id
        and m.user_id in visible
        and m.shares
        and m.read_at is not None
        and m.read_at >= created_at
    ]


def _everyone(members, author_id, created_at, visible):
    # Only eligible members count: someone who joined after the message (or
    # can't see it) must not influence it, or their hidden setting could be
    # inferred from "Seen by everyone".
    eligible = [m for m in members if m.user_id != author_id and m.user_id in visible]
    if not eligible or not all(m.shares for m in eligible):
        return False
    return all(m.read_at is not None and m.read_at >= created_at for m in eligible)


def receipt_for(viewer, room):
    """The receipt under `viewer`'s newest message in `room`, or None (the
    viewer hides receipts, has no message to show one under, or isn't in
    the room). Three queries; at most MAX_GROUP_MEMBERS - 1 readers."""
    members = _members(room)
    me = next((m for m in members if m.user_id == viewer.pk), None)
    if me is None or not me.shares:
        return None
    message = (
        Message.objects.filter(
            room=room,
            user=viewer,
            deleted_at__isnull=True,
            kind__in=Message.CONVERSATION_KINDS,
        )
        .order_by("-created_at")
        .values("pk", "created_at")
        .first()
    )
    if message is None:
        return None
    visible = set(
        VisibleThrough.objects.filter(message_id=message["pk"]).values_list(
            "user_id", flat=True
        )
    )
    readers = _readers(members, viewer.pk, message["created_at"], visible)
    readers.sort(key=lambda m: (m.read_at, m.name.lower()))
    return {
        "message": str(message["pk"]),
        "seen_by": [
            {"username": m.username, "name": m.name, "read_at": m.read_at.isoformat()}
            for m in readers
        ],
        "everyone": _everyone(members, viewer.pk, message["created_at"], visible),
    }


def seen_frames(reader, room, before, when):
    """[(author pk, frame)] for the authors whose newest message `reader`
    has just read (the read marker moved from `before`, None if there was
    none, to `when`). Empty when the reader hides receipts. At most four
    queries and one frame per other member."""
    members = {m.user_id: m for m in _members(room)}
    me = members.get(reader.pk)
    if me is None or not me.shares:
        return []
    # Each other person's newest message since the old marker. If it is
    # newer than `when` the reader hasn't read it, so there is nothing new
    # to tell its author.
    since = Message.objects.filter(
        room=room, deleted_at__isnull=True, kind__in=Message.CONVERSATION_KINDS
    ).exclude(user=reader)
    if before is not None:
        since = since.filter(created_at__gt=before)
    newest = {
        row["user_id"]: row["newest"]
        for row in since.values("user_id").annotate(newest=Max("created_at"))
        if row["newest"] <= when
    }
    if not newest:
        return []
    authors = [pk for pk in newest if pk in members and members[pk].shares]
    if not authors:
        return []
    wanted = Q()
    for pk in authors:
        wanted |= Q(user_id=pk, created_at=newest[pk])
    messages = {
        user_id: (pk, created_at)
        for pk, user_id, created_at in Message.objects.filter(
            wanted,
            room=room,
            deleted_at__isnull=True,
            kind__in=Message.CONVERSATION_KINDS,
        ).values_list("pk", "user_id", "created_at")
    }
    visible = {}
    for message_id, user_id in VisibleThrough.objects.filter(
        message_id__in=[pk for pk, _ in messages.values()]
    ).values_list("message_id", "user_id"):
        visible.setdefault(message_id, set()).add(user_id)
    rows = list(members.values())
    frames = []
    for author_id, (message_id, created_at) in messages.items():
        can_see = visible.get(message_id, set())
        if reader.pk not in can_see:
            continue  # joined after it, or cleared it: not a reader
        frames.append(
            (
                author_id,
                {
                    "type": "seen",
                    "user": me.username,
                    "name": me.name,
                    "read_at": when.isoformat(),
                    "message": str(message_id),
                    "everyone": _everyone(rows, author_id, created_at, can_see),
                },
            )
        )
    return frames


def notify_seen(reader, room, before, when):
    """Send each author a `seen` frame (their sockets only, once committed).
    A failure is logged with ids only and never breaks the read."""
    try:
        for author_id, frame in seen_frames(reader, room, before, when):
            realtime.broadcast_frame_after_commit(
                room.pk, frame, visible_to=[author_id]
            )
    except Exception as error:
        logger.warning(
            "Couldn't send seen for room %s reader %s (%s)",
            room.pk,
            reader.pk,
            type(error).__name__,
        )

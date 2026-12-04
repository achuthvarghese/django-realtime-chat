"""Presence and read state.

Presence: each open inbox socket stores a Connection row and pings every 30
seconds. A user is online while one of their connections was seen within
ONLINE_WINDOW. This works across server processes and recovers from crashed
processes, whose rows simply go stale.
"""

import logging
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import (
    Count,
    Exists,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from account.privacy import shows_online, shows_online_q
from chat import realtime, receipts
from chat.models import Connection, Mention, Message, ReadState, Room

User = get_user_model()
logger = logging.getLogger(__name__)

ONLINE_WINDOW = timedelta(seconds=90)
STALE_AFTER = timedelta(hours=1)


def fresh_since():
    return timezone.now() - ONLINE_WINDOW


def is_online(user):
    return Connection.objects.filter(user=user, last_seen__gte=fresh_since()).exists()


def contacts_of(user):
    """Everyone who shares at least one room with `user`, excluding them."""
    return User.objects.filter(rooms__members=user).exclude(pk=user.pk).distinct()


def online_usernames(users):
    """Usernames among `users` who are online and show it (see
    account/privacy.py). Callers show nobody to a viewer who hides their
    own status."""
    return set(
        Connection.objects.filter(user__in=users, last_seen__gte=fresh_since())
        .filter(shows_online_q("user__"))
        .values_list("user__username", flat=True)
        .distinct()
    )


def visibility_changed(user):
    """`user` turned "show when I'm online" on or off: while they're
    connected, their contacts who show online get presence for them, and
    their own inbox sockets get a fresh snapshot (empty while hidden).
    Sent after commit; a failure is logged and skipped."""

    def send():
        try:
            if not is_online(user):
                return
            shows = shows_online(user)
            contacts = contacts_of(user)
            viewers = list(
                contacts.filter(shows_online_q()).values_list("pk", flat=True)
            )
            event = {"type": "inbox.presence", "user": user.username, "online": shows}
            events = [(pk, event) for pk in viewers]
            snapshot = sorted(online_usernames(contacts)) if shows else []
            events.append((user.pk, {"type": "inbox.snapshot", "online": snapshot}))
            realtime.send_to_inboxes(events)
        except Exception as error:
            logger.warning(
                "Couldn't send presence for user %s (%s)", user.pk, type(error).__name__
            )

    transaction.on_commit(send)


def open_connection(user, channel_name):
    """Record a connection. Returns True if the user just came online."""
    was_online = is_online(user)
    now = timezone.now()
    Connection.objects.filter(last_seen__lt=now - STALE_AFTER).delete()
    Connection.objects.update_or_create(
        channel_name=channel_name, defaults={"user": user, "last_seen": now}
    )
    return not was_online


def touch_connection(channel_name):
    Connection.objects.filter(channel_name=channel_name).update(
        last_seen=timezone.now()
    )


def close_connection(user, channel_name):
    """Forget a connection. Returns True if the user just went offline."""
    Connection.objects.filter(channel_name=channel_name).delete()
    return not is_online(user)


def has_unread(user, room_id):
    """True if `user` has unread messages from others in the room."""
    when = (
        ReadState.objects.filter(user=user, room_id=room_id)
        .values_list("last_read_at", flat=True)
        .first()
    )
    unread = _unread_messages(user).filter(room_id=room_id)
    if when is not None:
        unread = unread.filter(created_at__gt=when)
    return unread.exists()


def mark_read(user, room, when=None, notify=False):
    """Mark the room read up to `when` (now). With `notify`, and only if
    messages from others arrived since the last read, the user's inbox
    sockets get a `room_read` frame, so their other tabs and devices clear
    the badge too. One read of the old time, one write and (with `notify`)
    one EXISTS over the range just marked read. A failed send is logged and
    skipped: the next resync shows the right count anyway."""
    when = when or timezone.now()
    before = (
        ReadState.objects.filter(user=user, room=room)
        .values_list("last_read_at", flat=True)
        .first()
    )
    if before is None:
        _, created = ReadState.objects.get_or_create(
            user=user, room=room, defaults={"last_read_at": when}
        )
        if not created:
            # Another writer made the row first: same monotonic rule.
            ReadState.objects.filter(
                user=user, room=room, last_read_at__lt=when
            ).update(last_read_at=when)
    else:
        # Monotonic: a late writer with an older `when` never moves the
        # marker back.
        ReadState.objects.filter(user=user, room=room, last_read_at__lt=when).update(
            last_read_at=when
        )
        if before >= when:
            return
    # Authors of the messages just read learn about it (after the
    # monotonic check above: a late writer with an older time reads nothing
    # new). Nothing is sent if the reader or the author hides receipts.
    receipts.notify_seen(user, room, before, when)
    if not notify:
        return
    newly_read = _unread_messages(user).filter(room=room, created_at__lte=when)
    if before is not None:
        newly_read = newly_read.filter(created_at__gt=before)
    if not newly_read.exists():
        return
    try:
        realtime.send_to_inbox(
            user.pk,
            {
                "type": "inbox.room_read",
                "room": str(room.pk),
                "read_at": when.isoformat(),
            },
        )
    except Exception as error:
        logger.warning(
            "Couldn't send room_read for room %s (%s)", room.pk, type(error).__name__
        )


# Unread and mention counts stop at this many per chat (badges show "99+"),
# so a chat with years of unread history costs no more than a busy day.
COUNT_CAP = 100


def _cap(n):
    return min(n, COUNT_CAP)


def _for_you(user, check_room=True):
    """Messages "for" `user` in a group: they mention them, or reply to one
    of their messages that they can still see. Direct chats never count
    (`check_room=False` when the caller already knows it's a group).
    Uncorrelated IN subqueries rather than joins, so counting with it
    doesn't multiply or drop rows and each subquery runs once."""
    for_you = Q(pk__in=Mention.objects.filter(user=user).values("message_id")) | Q(
        reply_to__in=Message.objects.filter(user=user, visible_for=user).values("pk")
    )
    if check_room:
        for_you &= Q(room__type=Room.RoomTypes.GROUP)
    return for_you


def _unread_messages(user):
    """Text messages from others that `user` can still see."""
    return Message.objects.filter(
        visible_for=user, deleted_at__isnull=True, kind__in=Message.CONVERSATION_KINDS
    ).exclude(user=user)


def unread_and_mentions(user, room_ids):
    """{room_id: (unread, mentions)} for the given rooms: unread messages
    from others since the user last read each room (every one if they never
    opened it), and how many of those mention them or reply to one of their
    messages (always 0 in direct chats). Both stop at COUNT_CAP. One grouped
    query; each room's last read time comes from a subquery."""
    room_ids = list(room_ids)
    if not room_ids:
        return {}
    last_read = ReadState.objects.filter(user=user, room_id=OuterRef("room_id"))
    rows = (
        _unread_messages(user)
        .filter(room_id__in=room_ids)
        .annotate(read_at=Subquery(last_read.values("last_read_at")[:1]))
        .filter(Q(read_at__isnull=True) | Q(created_at__gt=F("read_at")))
        .values("room_id")
        .annotate(n=Count("pk"), m=Count("pk", filter=_for_you(user)))
        .values_list("room_id", "n", "m")
    )
    counts = {r: (0, 0) for r in room_ids}
    counts.update({room_id: (_cap(n), _cap(m)) for room_id, n, m in rows})
    return counts


def unread_counts(user, room_ids):
    """{room_id: unread count} for the given rooms (see unread_and_mentions)."""
    return {r: n for r, (n, _m) in unread_and_mentions(user, room_ids).items()}


def unread_count(user, room):
    return unread_counts(user, [room.pk])[room.pk]


def room_counts(user, room_id, group):
    """(unread, mentions) for one room, without loading the room (the inbox
    socket asks this for every new message). `group` says whether it's a
    group; direct chats always have 0 mentions. Reads the read state first
    so the counts use the (room, created_at) index range, and stops each
    count at COUNT_CAP rows: at most three small queries."""
    when = (
        ReadState.objects.filter(user=user, room_id=room_id)
        .values_list("last_read_at", flat=True)
        .first()
    )
    unread = _unread_messages(user).filter(room_id=room_id)
    if when is not None:
        unread = unread.filter(created_at__gt=when)
    n = unread.values("pk")[:COUNT_CAP].count()
    m = 0
    if group and n:
        m = (
            unread.filter(_for_you(user, check_room=False))
            .values("pk")[:COUNT_CAP]
            .count()
        )
    return n, m


class _CappedCount(Subquery):
    """COUNT(*) of a (correlated) subquery's rows, which should be sliced
    to COUNT_CAP so the count stops there."""

    template = "(SELECT COUNT(*) FROM (%(subquery)s) AS capped)"
    output_field = IntegerField()


def room_counts_for_users(room_id, user_pks, group):
    """{user pk: (unread, mentions)} for one room seen by many people, each
    equal to room_counts(user, room_id, group). Used when a message goes
    out to every member and when many people are added at once.

    One query, however many people or messages: for each person a count of
    their unread rows that stops at COUNT_CAP (like room_counts), so a
    long history or a member who never opened the room costs no more than
    COUNT_CAP rows each."""
    user_pks = list(dict.fromkeys(user_pks))
    if not user_pks:
        return {}
    epoch = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)
    read_at = Coalesce(
        Subquery(
            ReadState.objects.filter(
                room_id=room_id, user_id=OuterRef(OuterRef("pk"))
            ).values("last_read_at")[:1]
        ),
        Value(epoch),
    )
    unread = (
        Message.objects.filter(
            room_id=room_id,
            visible_for=OuterRef("pk"),
            deleted_at__isnull=True,
            kind__in=Message.CONVERSATION_KINDS,
            created_at__gt=read_at,
        )
        .exclude(user=OuterRef("pk"))
        .values("pk")
    )
    rows = User.objects.filter(pk__in=user_pks).annotate(
        n=_CappedCount(unread[:COUNT_CAP])
    )
    if group:
        # A mention of this person, or a reply to a message of theirs that
        # they can still see.
        # Row by row: EXISTS on the (message, user) unique index and on the
        # original's pk, two index probes per unread row.
        for_you = unread.filter(
            Q(
                Exists(
                    Mention.objects.filter(
                        message=OuterRef("pk"), user=OuterRef(OuterRef("pk"))
                    )
                )
            )
            | Q(
                Exists(
                    Message.objects.filter(
                        pk=OuterRef("reply_to_id"),
                        user=OuterRef(OuterRef("pk")),
                        visible_for=OuterRef(OuterRef("pk")),
                    )
                )
            )
        )
        rows = rows.annotate(m=_CappedCount(for_you[:COUNT_CAP]))
    else:
        rows = rows.annotate(m=Value(0))
    counts = {pk: (0, 0) for pk in user_pks}
    counts.update({pk: (n, m) for pk, n, m in rows.values_list("pk", "n", "m")})
    return counts

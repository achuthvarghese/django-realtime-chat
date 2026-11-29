"""Browser notifications: who hears about a new message or reaction, and
what the notification says.

The server decides who is notified and builds the text; the browser shows
it only while the tab is hidden and notifications are on for that device
(see docs/websocket-protocol.md#inbox-socket, the `notify` frame).

Who is notified:

- Direct chats: the other member, for every message (setting
  `notify_direct`), unless they muted the chat.
- Groups: people the message mentions (`notify_mentions`) and the author of
  the message it replies to, while they can still see it
  (`notify_replies`). A mention wins when both apply; if Mentions is off
  but Replies is on, it notifies as a reply (nothing only when both are
  off). Muted groups still
  notify for these, since mute is quiet, not silent: "@" gets through.
- Reactions: the author of the message, when someone else adds one, they
  are still a member who can see the message, they haven't muted the chat
  and `notify_reactions` is on.

Never for your own messages or reactions, and never for edits (mentions
added by an edit don't notify). Each person gets at most NOTIFY_LIMIT
notifications per NOTIFY_WINDOW seconds; the rest are dropped silently (the
room list's counts still update).

With `notify_show_text` off, no message text leaves the server: the body is
a fixed phrase.
"""

import logging

from django.db import transaction

from account.models import Preference
from chat import realtime
from chat.models import Membership, Message, ReactionEmoji, Room
from chat.presenters import display_name
from core import ratelimit

logger = logging.getLogger(__name__)

EXCERPT_LENGTH = 100
NOTIFY_LIMIT = 10
NOTIFY_WINDOW = 60

DIRECT = "direct"
MENTION = "mention"
REPLY = "reply"
REACTION = "reaction"

# The setting that turns each kind on or off.
SETTING = {
    DIRECT: "notify_direct",
    MENTION: "notify_mentions",
    REPLY: "notify_replies",
    REACTION: "notify_reactions",
}

# Bodies when "Show message text" is off.
GENERIC_BODY = {
    DIRECT: "Sent a message",
    MENTION: "Mentioned you",
    REPLY: "Replied to you",
}


def excerpt(text):
    """The text on one line (whitespace runs collapsed), at most
    EXCERPT_LENGTH code points, with "…" when it was cut."""
    line = " ".join((text or "").split())
    if len(line) <= EXCERPT_LENGTH:
        return line
    return line[:EXCERPT_LENGTH].rstrip() + "…"


def _preferences(user_pks):
    """{user pk: Preference} for these people in one query (none for an
    empty list); people without a row get the defaults."""
    user_pks = list(user_pks)
    if not user_pks:
        return {}
    saved = {p.user_id: p for p in Preference.objects.filter(user_id__in=user_pks)}
    return {pk: saved.get(pk) or Preference(user_id=pk) for pk in user_pks}


def _title(room, sender):
    name = display_name(sender)
    if room.type == Room.RoomTypes.GROUP:
        return f"{name} in {room.name}"
    return name


def _room_url(room_id):
    return f"/chat/?room={room_id}"


def _payload(kind, room, message, title, body, tag):
    return {
        "type": "notify",
        "kind": kind,
        "room": str(room.id),
        "message": str(message.id),
        "tag": tag,
        "title": title,
        "body": body,
        "url": _room_url(room.id),
    }


def for_new_message(room, message, memberships, mentioned, reply_to_author):
    """[(user pk, payload)] for a message just saved in `room`.

    `memberships` are the room's Membership rows with `user` loaded (the
    sender's included); `mentioned` the users the message names (from
    find_mentions); `reply_to_author` the pk of the replied-to message's
    author if they can still see it, else None. At most one query (the
    candidates' settings), none when nobody is a candidate."""
    author_pk = message.user_id
    entries = {m.user_id: m for m in memberships}
    reasons = {}
    if room.type == Room.RoomTypes.GROUP:
        for user in mentioned:
            reasons[user.pk] = MENTION
        if reply_to_author is not None:
            reasons.setdefault(reply_to_author, REPLY)
    else:
        for pk, entry in entries.items():
            # Muted direct chats never notify.
            if entry.muted_at is None:
                reasons[pk] = DIRECT
    reasons = {
        pk: kind for pk, kind in reasons.items() if pk != author_pk and pk in entries
    }
    if not reasons:
        return []

    prefs = _preferences(reasons)
    sender = entries[author_pk].user if author_pk in entries else message.user
    title = _title(room, sender)
    text = excerpt(message.content)
    tag = f"room:{room.id}"
    results = []
    for pk, kind in reasons.items():
        pref = prefs[pk]
        if not getattr(pref, SETTING[kind]):
            # A reply that also mentions you still notifies as a reply when
            # only mentions are off.
            if kind == MENTION and pk == reply_to_author and pref.notify_replies:
                kind = REPLY
            else:
                continue
        body = text if pref.notify_show_text else GENERIC_BODY[kind]
        results.append((pk, _payload(kind, room, message, title, body, tag)))
    return results


def for_reaction(message, reactor, emoji):
    """[(user pk, payload)] (empty or one) for `reactor` adding `emoji` to
    `message`: only to its author, who must be a current member of the room
    who can see the message, hasn't muted it and wants reaction
    notifications. Two queries at most."""
    author_pk = message.user_id
    if author_pk == reactor.pk or message.is_deleted or message.is_system:
        return []
    entry = (
        Membership.objects.filter(room_id=message.room_id, user_id=author_pk)
        .select_related("room")
        .first()
    )
    if entry is None or entry.muted_at is not None:
        return []
    if not Message.visible_for.through.objects.filter(
        message_id=message.pk, user_id=author_pk
    ).exists():
        return []
    pref = _preferences([author_pk])[author_pk]
    if not pref.notify_reactions:
        return []
    char = ReactionEmoji(emoji).label
    if pref.notify_show_text:
        body = f"Reacted {char}: {excerpt(message.content)}"
    else:
        body = f"Reacted {char} to your message"
    room = entry.room
    payload = _payload(
        REACTION, room, message, _title(room, reactor), body, f"reaction:{message.id}"
    )
    return [(author_pk, payload)]


def send(notifications):
    """Send each (user pk, payload) to that user's inbox sockets, within
    their rate limit. A failed send is logged and skipped."""
    for user_pk, payload in notifications:
        if not ratelimit.hit(f"notify:{user_pk}", NOTIFY_LIMIT, NOTIFY_WINDOW):
            continue
        try:
            realtime.send_to_inbox(user_pk, {"type": "inbox.notify", "data": payload})
        except Exception as error:
            logger.warning(
                "Couldn't send a %s notification for room %s to user %s (%s)",
                payload["kind"],
                payload["room"],
                user_pk,
                type(error).__name__,
            )


def _safely(build, what, room_id):
    try:
        send(build())
    except Exception:
        logger.warning(
            "Couldn't build %s notifications for room %s", what, room_id, exc_info=True
        )


def notify_new_message(room, message, memberships, mentioned, reply_to_author):
    """Queue notifications for a new message, sent once the current
    transaction commits (at once outside one)."""
    transaction.on_commit(
        lambda: _safely(
            lambda: for_new_message(
                room, message, memberships, mentioned, reply_to_author
            ),
            "message",
            room.id,
        )
    )


def notify_reaction(message, reactor, emoji):
    """Queue the notification for a reaction just added (after commit)."""
    transaction.on_commit(
        lambda: _safely(
            lambda: for_reaction(message, reactor, emoji), "reaction", message.room_id
        )
    )

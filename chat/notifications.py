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
  off). Muted groups still notify for these, since mute is quiet, not
  silent: "@" gets through.
- Reactions: the author of the message, when someone else adds one, they
  are still a member who can see the message, they haven't muted the chat
  and `notify_reactions` is on.

Never for your own messages or reactions, and never for edits (mentions
added by an edit don't notify).

Rate limits (the rest are dropped silently; the room list's counts still
update): each person gets at most NOTIFY_LIMIT alerting notifications per
NOTIFY_WINDOW seconds. Past SENDER_LIMIT from any one sender in that window
the frame is still sent, with `silent: true`, so the notification for that
chat shows the latest text without alerting again; silent frames don't
count against (or check) the overall limit, so one noisy sender can't use
up everyone else's share. A reactor
turning the same emoji on and off notifies at most once per REACT_WINDOW
seconds for that message.

With `notify_show_text` off, no message text is put in notifications: the
body is a fixed phrase. (The room list's `room_activity` frame still
carries the message preview, as before; this setting is about what the
operating system shows.)
"""

import logging
import uuid

from django.db import transaction

from account.models import Preference
from chat import realtime
from chat.models import Membership, ReactionEmoji, Room
from chat.presenters import display_name
from core import ratelimit

logger = logging.getLogger(__name__)

EXCERPT_LENGTH = 100
NOTIFY_LIMIT = 10
SENDER_LIMIT = 3
NOTIFY_WINDOW = 60
REACT_WINDOW = 300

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


def _title(room, sender, kind):
    """The sender's name; in groups, what they did and where."""
    name = display_name(sender)
    if room.type != Room.RoomTypes.GROUP:
        return name
    if kind == MENTION:
        return f"{name} mentioned you in {room.name}"
    if kind == REPLY:
        return f"{name} replied to you in {room.name}"
    return f"{name} in {room.name}"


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
    text = excerpt(
        f"* {display_name(sender)} {message.content}"
        if message.is_action
        else message.content
    )
    if message.whisper:
        text = f"Whisper: {text}"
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
        title = _title(room, sender, kind)
        results.append((pk, _payload(kind, room, message, title, body, tag)))
    return results


def for_reaction(message, reactor, emoji, room=None, audience=None):
    """[(user pk, payload)] (empty or one) for `reactor` adding `emoji` to
    `message`: only to its author, who must be a current member of the room
    who can see the message, hasn't muted it and wants reaction
    notifications.

    `room` and `audience` (pks of current members who can see the message,
    as set_reaction already worked out) save the lookups: two queries with
    them (mute, settings), three without."""
    author_pk = message.user_id
    if author_pk == reactor.pk or message.is_deleted or message.is_system:
        return []
    if audience is not None and room is not None:
        if author_pk not in audience:
            return []
        if Membership.objects.filter(
            room=room, user_id=author_pk, muted_at__isnull=False
        ).exists():
            return []
    else:
        entry = (
            Membership.objects.filter(room_id=message.room_id, user_id=author_pk)
            .select_related("room")
            .first()
        )
        if entry is None or entry.muted_at is not None:
            return []
        if not message.visible_for.filter(pk=author_pk).exists():
            return []
        room = entry.room
    pref = _preferences([author_pk])[author_pk]
    if not pref.notify_reactions:
        return []
    char = ReactionEmoji(emoji).label
    if pref.notify_show_text:
        body = f"Reacted {char}: {excerpt(message.content)}"
    else:
        body = f"Reacted {char} to your message"
    payload = _payload(
        REACTION,
        room,
        message,
        _title(room, reactor, REACTION),
        body,
        f"reaction:{message.id}",
    )
    return [(author_pk, payload)]


def _modes(user_pks, sender_pk):
    """How to send one notification to each of `user_pks`: "alert",
    "silent" (over this sender's cap: the client updates its notification
    for the tag without alerting, so a fast conversation doesn't leave old
    text showing) or None (over the recipient's overall limit: dropped).
    Silent frames neither check nor use the overall budget. Two batched
    rounds of cache calls, however many recipients."""
    under_sender_cap = ratelimit.hit_many(
        (f"notify:{pk}:{sender_pk}", SENDER_LIMIT, NOTIFY_WINDOW) for pk in user_pks
    )
    loud = [i for i, ok in enumerate(under_sender_cap) if ok]
    under_overall = ratelimit.hit_many(
        (f"notify:{user_pks[i]}", NOTIFY_LIMIT, NOTIFY_WINDOW) for i in loud
    )
    modes = ["silent"] * len(user_pks)
    for i, ok in zip(loud, under_overall):
        modes[i] = "alert" if ok else None
    return modes


def events_for(notifications, sender_pk):
    """The inbox events to send for each (user pk, payload) from `sender_pk`,
    within their rate limits. Each frame gets a fresh `nid` (the tabs use it
    to agree which one shows it) and `silent`. The rate limits are checked
    in one batch."""
    notifications = list(notifications)
    modes = _modes([pk for pk, _payload in notifications], sender_pk)
    events = []
    for (user_pk, payload), mode in zip(notifications, modes):
        if mode is None:
            continue
        payload = {**payload, "nid": uuid.uuid4().hex, "silent": mode == "silent"}
        events.append((user_pk, {"type": "inbox.notify", "data": payload}))
    return events


def send(notifications, sender_pk):
    """Send each (user pk, payload) from `sender_pk` to that user's inbox
    sockets (see events_for); the frames go out together and a failed send
    is logged and skipped."""
    realtime.send_to_inboxes(events_for(notifications, sender_pk))


def new_message_events(room, message, memberships, mentioned, reply_to_author):
    """The notification events for a new message (see events_for), for the
    caller to send; [] if building them fails (logged)."""
    try:
        return events_for(
            for_new_message(room, message, memberships, mentioned, reply_to_author),
            message.user_id,
        )
    except Exception:
        logger.warning(
            "Couldn't build message notifications for room %s", room.id, exc_info=True
        )
        return []


def _safely(build, sender_pk, what, room_id):
    try:
        send(build(), sender_pk)
    except Exception:
        logger.warning(
            "Couldn't build %s notifications for room %s", what, room_id, exc_info=True
        )


def _reaction(message, reactor, emoji, room=None, audience=None):
    # One notification per reactor, message and emoji per REACT_WINDOW, so
    # toggling a reaction on and off doesn't notify each time.
    key = f"notify-react:{reactor.pk}:{message.pk}:{emoji}"
    if not ratelimit.hit(key, 1, REACT_WINDOW):
        return []
    return for_reaction(message, reactor, emoji, room=room, audience=audience)


def notify_reaction(message, reactor, emoji, room=None, audience=None):
    """Queue the notification for a reaction just added (after commit).
    `room` and `audience` as for for_reaction."""
    transaction.on_commit(
        lambda: _safely(
            lambda: _reaction(message, reactor, emoji, room, audience),
            reactor.pk,
            "reaction",
            message.room_id,
        )
    )

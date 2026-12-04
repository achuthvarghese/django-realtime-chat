"""Creating rooms (direct chats between two people and group rooms), muting
them, searching messages and deleting one's own messages in a room."""

import re
import uuid

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from chat import live_rooms
from chat.models import Membership, Mention, Message, Reaction, Room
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
        live_rooms.room_added(room, [user, other], by=user)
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
        live_rooms.room_added(room, [creator, *members], by=creator)
    return room


# Whispers

WHISPER_ONLY_GROUPS = "Whispers are for groups"
WHISPER_UNKNOWN = "You can only whisper to people in this chat"
WHISPER_EVERYONE = "Send it as a normal message"
WHISPER_REPLY_SAME = "Replies to a whisper go to the same people"
# A reply to a whisper whose other people have all left the chat.
WHISPER_NOBODY = "You can't reply to that message"
WHISPER_SAY_WHO = "Say who to whisper to, like /whisper @name"
MAX_USERNAME_LENGTH = 150
# A message that still starts with the /whisper command (the page turns it
# into `whisper_to`): sent as plain text it would show the secret to everyone.
# Leading whitespace and zero-width characters are skipped; no word boundary,
# so "/whisper@arjun" is caught too.
_WHISPER_COMMAND = re.compile("^[\\s\u200b-\u200d\u2060\ufeff]*/whisper", re.IGNORECASE)


class WhisperError(ValueError):
    """A whisper that cannot be sent; the text is one of the fixed messages
    above and is what the sender sees."""


def resolve_whisper(room, sender, members, names, original=None, content=""):
    """The recipients of a message to be sent in `room` by `sender`: a list
    of users (never including the sender), or None for a normal message.
    `members` are the room's current members (the sender included), `names`
    the frame's `whisper_to` (anything; None or [] means none) and `original`
    the message being replied to, if any, and `content` its text (a text
    still starting with "/whisper" but with no `whisper_to` is refused).

    A reply to a whisper is always a whisper to the same people (the
    original's sender and recipients, minus the replier, who are still
    members); `names`, when given, must name exactly them. Otherwise the
    names must be usernames of current members other than the sender: the
    sender's own name is ignored, duplicates collapse, at least one person
    must remain and they can't be every other member. Raises WhisperError."""
    if names is not None and not isinstance(names, list):
        raise WhisperError(WHISPER_UNKNOWN)
    if names and (
        len(names) > MAX_GROUP_MEMBERS
        or any(not isinstance(n, str) or len(n) > MAX_USERNAME_LENGTH for n in names)
    ):
        raise WhisperError(WHISPER_UNKNOWN)
    reply_to_whisper = original is not None and original.whisper
    if not names and not reply_to_whisper:
        if _WHISPER_COMMAND.match(content or ""):
            raise WhisperError(WHISPER_SAY_WHO)
        return None
    if room.type != Room.RoomTypes.GROUP:
        raise WhisperError(WHISPER_ONLY_GROUPS)

    others = {m.username: m for m in members if m.pk != sender.pk}
    wanted = list(dict.fromkeys(n for n in (names or []) if n != sender.username))

    if reply_to_whisper:
        people = set(original.whisper_to.values_list("pk", flat=True))
        people.add(original.user_id)
        people.discard(sender.pk)
        same = [m for m in members if m.pk in people]
        if not same:
            raise WhisperError(WHISPER_NOBODY)
        if names and set(wanted) != {m.username for m in same}:
            raise WhisperError(WHISPER_REPLY_SAME)
        return same

    if not wanted or any(n not in others for n in wanted):
        raise WhisperError(WHISPER_UNKNOWN)
    if len(wanted) == len(others):
        raise WhisperError(WHISPER_EVERYONE)
    return [others[n] for n in wanted]


# Mute

# "Unmute selected" takes at most this many room ids per request.
MAX_UNMUTE = 500


def set_muted(user, room, muted):
    """Mute or unmute `room` for `user` (a member). Muting an already muted
    chat keeps its original muted_at. Returns True if anything changed; a
    change reaches the user's own lists only (`rooms_muted`)."""
    with transaction.atomic():
        entry = Membership.objects.filter(room=room, user=user)
        if muted:
            changed = entry.filter(muted_at__isnull=True).update(
                muted_at=timezone.now()
            )
        else:
            changed = entry.filter(muted_at__isnull=False).update(muted_at=None)
        if changed:
            live_rooms.rooms_muted(user.pk, [room.id], muted)
    return bool(changed)


def muted_rooms(user):
    """The user's muted chats, most recently muted first: [{id, title,
    initials, is_group, color, muted_at}]."""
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
                "color": room.color if room.type == Room.RoomTypes.GROUP else "",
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
            live_rooms.rooms_muted(user.pk, changed, False)
    return [str(room_id) for room_id in changed]


# Message search

SEARCH_MIN_LENGTH = 2
SEARCH_MAX_LENGTH = 100
SEARCH_LIMIT = 20
SEARCH_EXCERPT_LENGTH = 120
# How much text to keep before the first match in an excerpt.
_EXCERPT_LEAD = 40


def search_excerpt(content, query):
    """The text on one line around the first match of `query`, at most
    SEARCH_EXCERPT_LENGTH characters including "…" marks for cut ends."""
    text = " ".join((content or "").split())
    if len(text) <= SEARCH_EXCERPT_LENGTH:
        return text
    found = text.lower().find(" ".join(query.split()).lower())
    start = max(0, found - _EXCERPT_LEAD) if found > 0 else 0
    room_for = SEARCH_EXCERPT_LENGTH - (1 if start else 0)
    end = start + room_for
    if end < len(text):
        end -= 1
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def clean_search_query(query):
    """The query as searched: trimmed, at most SEARCH_MAX_LENGTH characters;
    "" when it is too short to search."""
    query = (query or "").strip()[:SEARCH_MAX_LENGTH].strip()
    return query if len(query) >= SEARCH_MIN_LENGTH else ""


def search_messages(viewer, query):
    """Up to SEARCH_LIMIT of `viewer`'s newest messages containing `query`
    (see clean_search_query), as a list of Message objects with `user` and
    `room` (and its members) loaded. Only rooms they are in now, and only
    messages they can still see: not cleared, from before they joined,
    deleted or system events. Two queries however many results."""
    query = clean_search_query(query)
    if not query:
        return []
    return list(
        Message.objects.filter(
            room__memberships__user=viewer,
            visible_for=viewer,
            deleted_at__isnull=True,
            kind__in=Message.CONVERSATION_KINDS,
            content__icontains=query,
        )
        .select_related("user", "room")
        .prefetch_related("room__members")
        .order_by("-created_at", "-id")[:SEARCH_LIMIT]
    )


# Deleting one's own messages

DELETED_IDS_CHUNK = 500


def delete_own_messages(user, room):
    """Delete for everyone every message `user` wrote in `room` that isn't
    deleted yet (text and action messages, including ones they cleared from
    their own view): text and reactions and mentions go, as for a single
    delete. Call inside a transaction.

    Returns {pk of a current member: [ids of the deleted messages they could
    see]} (members who saw none are left out), so each person's sockets are
    told only about messages they could see. A fixed number of queries: the
    messages are selected by subquery, never by a list of ids."""
    mine = Message.objects.filter(
        room=room,
        user=user,
        deleted_at__isnull=True,
        kind__in=Message.CONVERSATION_KINDS,
    )
    members = list(room.memberships.values_list("user_id", flat=True))
    seen = {}
    rows = Message.visible_for.through.objects.filter(
        message__in=mine, user_id__in=members
    ).values_list("user_id", "message_id")
    for user_pk, message_id in rows:
        seen.setdefault(user_pk, []).append(str(message_id))
    Reaction.objects.filter(message__in=mine).delete()
    Mention.objects.filter(message__in=mine).delete()
    mine.update(deleted_at=timezone.now(), content="")
    return seen


def clear_room_for(user, room):
    """Hide every message in `room` from `user` (one query on the visibility
    table; other members keep theirs)."""
    Message.visible_for.through.objects.filter(user=user, message__room=room).delete()

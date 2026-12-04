import asyncio
import json
import logging
import time
import uuid
from enum import Enum
from functools import partial

from channels.consumer import get_handler_name
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone

from account.privacy import shows_online, shows_online_q
from chat import (
    live_rooms,
    mentions,
    notifications,
    presence,
    reactions,
    realtime,
    services,
)
from chat.models import Membership, Message, Reaction, Room
from chat.presenters import (
    display_name,
    mentions_data,
    mentions_for_messages,
    message_data,
    reactions_for_message,
    whisper_list,
    whisper_people,
)
from chat.realtime import inbox_group, room_group, session_group, user_group
from core import ratelimit

MAX_MESSAGE_LENGTH = 4000

# Frames that write (send, edit, delete, clear): at most WRITE_LIMIT per
# WRITE_WINDOW seconds per user, across all their sockets. A socket that keeps
# sending after FLOOD_STRIKES refused frames is closed.
WRITE_LIMIT = 20
WRITE_WINDOW = 10
FLOOD_STRIKES = 20

# One answer for every reason a reply target is refused (unknown, another
# room, hidden from the sender, deleted, a system event), so the error says
# nothing about messages the sender can't see.
CANT_REPLY = "You can't reply to that message"
INVALID_KIND = "Invalid message kind"
ACTION_CANT_REPLY = "/me can't be a reply"

# How long disconnect waits for the last message's background follow-up
# (inbox updates, notifications) before leaving the groups anyway.
FOLLOWUP_GRACE = 10
# Typing frames trust the in-memory membership state for this many seconds,
# then check the database again (so they never queue behind other sockets'
# database work on every frame).
TYPING_MEMBER_TTL = 5.0

logger = logging.getLogger(__name__)


class CantReply(Exception):
    """The frame's `reply_to` names a message the sender can't reply to."""


class WSChatType(str, Enum):
    CLEAR_ROOM = "clear_room"
    CHAT_RESPONSE = "chat_response"
    SAVE_MESSAGE = "save_message"
    EDIT_MESSAGE = "edit_message"
    DELETE_MESSAGE = "delete_message"
    MESSAGE_UPDATED = "message_updated"
    READ = "read"
    TYPING = "typing"
    REACT = "react"
    ERROR = "error"


class CloseCode:
    """Application close codes (4000-4999 are reserved for applications)."""

    UNAUTHENTICATED = 4401
    FORBIDDEN = 4403
    NOT_FOUND = 4404
    RATE_LIMITED = 4429
    # The user's sessions changed (password change, "sign out other
    # devices"). Reconnect right away: a valid cookie gets back in, a revoked
    # one is refused with 4401.
    SESSION_CHANGED = 4001


WRITE_FRAMES = {
    WSChatType.SAVE_MESSAGE.value,
    WSChatType.EDIT_MESSAGE.value,
    WSChatType.DELETE_MESSAGE.value,
    WSChatType.CLEAR_ROOM.value,
}


async def join_user_group(consumer):
    """Listen for this user's session revocations (see account/sessions.py),
    and for sign-out of the browser session this socket was opened with."""
    consumer.user_group_name = user_group(consumer.user.pk)
    await consumer.channel_layer.group_add(
        consumer.user_group_name, consumer.channel_name
    )
    session_key = getattr(consumer.scope.get("session"), "session_key", None)
    if session_key:
        consumer.session_group_name = session_group(session_key)
        await consumer.channel_layer.group_add(
            consumer.session_group_name, consumer.channel_name
        )


async def leave_user_group(consumer):
    """Always last in disconnect; a failure here is logged, not raised."""
    for attr in ("session_group_name", "user_group_name"):
        name = getattr(consumer, attr, None)
        if not name:
            continue
        try:
            await consumer.channel_layer.group_discard(name, consumer.channel_name)
        except Exception:
            logger.exception("Could not leave user group: user=%s", consumer.user.pk)


def error_frame(message, code=400, for_frame=None):
    frame = {
        "type": WSChatType.ERROR.value,
        "code": code,
        "message": message,
        "ts": timezone.now().isoformat(),
    }
    if for_frame is not None:
        frame["for"] = for_frame
    return frame


class PureDispatchMixin:
    """Run handlers without Channels' `aclose_old_connections()` step.

    AsyncConsumer.dispatch calls it before every frame and event; it is a
    `sync_to_async` call on the one thread all database work shares, so each
    message would queue behind whatever that thread is doing, and sending
    would wait for the database after all. Nothing here needs it: handlers
    touch the database only through `database_sync_to_async`, which closes
    stale connections around each call itself."""

    async def dispatch(self, message):
        handler = getattr(self, get_handler_name(message), None)
        if handler is None:
            raise ValueError("No handler for message type %s" % message["type"])
        await handler(message)


class ChatConsumer(PureDispatchMixin, AsyncWebsocketConsumer):
    """One WebSocket per open room.

    Only authenticated members of the room may connect. Clients send JSON
    objects with a ``type`` of ``save_message`` or ``clear_room``; see
    docs/websocket-protocol.md.

    The consumer is async so that sending never occupies the one thread
    Channels runs all database work on. Everything that touches the database
    is a plain method (the "sync core", `handle_frame` and the `handle_*`
    methods below) called through `database_sync_to_async`; it does not send
    anything itself but returns an outbox, a list of items the async layer
    then sends in order:

    - ("json", frame): a frame for this socket
    - ("room", event): a channel layer event for the room group
    - ("inboxes", [(user pk, event), ...]): events for users' inbox sockets
    - ("close", code): close this socket (nothing after it is sent)
    - ("then", function): another sync call, run in the background after
      the items before it were sent; it returns an outbox of its own

    A transaction.atomic block and the on_commit sends queued inside it
    always stay within one sync call, never across an await.
    """

    room = None
    room_group_name = None
    last_typing = 0.0
    # The type of the client frame being handled; error frames echo it as
    # "for" so the client can tell which request failed.
    current_frame = None
    flood_strikes = 0
    # What the sync core in progress will send (see the class docstring).
    out = ()
    # The newest background follow-up (see "then"); the next one waits for it
    # so a socket's follow-ups run in the order they were queued.
    followup = None
    # In-memory membership state for typing frames only: set at connect,
    # cleared by membership_revoked / room_deleted, rechecked after a TTL.
    member_ok = False
    member_checked = 0.0

    async def connect(self):
        self.user = self.scope.get("user")
        if self.user is None or not self.user.is_authenticated:
            # Accept first: a close before accept is an HTTP 403 to the
            # browser (a bare 1006), so the page couldn't tell it was signed
            # out and would retry forever.
            await self.accept()
            await self.close(code=CloseCode.UNAUTHENTICATED)
            return

        # First, so a revoke sent while we connect can't be missed.
        await join_user_group(self)
        self.room = await database_sync_to_async(self.get_room)(
            self.scope["url_route"]["kwargs"].get("room_id")
        )
        if self.room is None:
            await self.reject(404, "Room not found", CloseCode.NOT_FOUND)
            return

        # Join the group before checking membership: if the user is removed
        # in between, the revoke event reaches this socket. Checking first
        # would leave a window where the revoke is missed for good.
        group_name = room_group(self.room.id)
        await self.channel_layer.group_add(group_name, self.channel_name)
        if not await database_sync_to_async(self.is_member)():
            await self.channel_layer.group_discard(group_name, self.channel_name)
            await self.reject(
                403, "You are not a member of this room", CloseCode.FORBIDDEN
            )
            return
        self.room_group_name = group_name
        self.member_ok = True
        self.member_checked = time.monotonic()
        await self.accept()

    async def disconnect(self, close_code):
        try:
            await self.wait_for_followup()
        finally:
            try:
                if self.room_group_name:
                    await self.channel_layer.group_discard(
                        self.room_group_name, self.channel_name
                    )
            finally:
                await leave_user_group(self)

    async def wait_for_followup(self):
        """Let the last message's inbox updates and notifications go out.
        `asyncio.wait` neither cancels the follow-up if disconnect is
        cancelled nor when the time is up, and the wait is bounded so the
        group leave isn't held forever."""
        task = self.followup
        if task is None or task.done():
            return
        done, _ = await asyncio.wait({task}, timeout=FOLLOWUP_GRACE)
        if not done:
            logger.warning(
                "Follow-up still running when leaving room %s for user %s",
                self.room.id,
                self.user.pk,
            )

    async def receive(self, text_data=None, bytes_data=None):
        if self.room_group_name is None:
            # Refused in connect() (unknown room or not a member) and closing:
            # ignore frames the client sent before it saw the close.
            return
        try:
            payload = json.loads(text_data or "")
        except (TypeError, ValueError):
            await self.flush([("json", error_frame("Invalid JSON"))])
            return
        if not isinstance(payload, dict):
            await self.flush([("json", error_frame("Expected a JSON object"))])
            return
        if payload.get("type") == WSChatType.TYPING.value:
            await self.receive_typing()
            return
        # One database call per frame: membership, rate limit and the handler.
        await self.flush(await database_sync_to_async(self.handle_frame)(payload))

    async def flush(self, items):
        """Send what a sync call returned, in order. A failed send is logged
        and skipped, and the "then" follow-ups are scheduled even if an
        earlier send failed or this task is cancelled, so inbox counts and
        notifications are not lost."""
        pending = list(items)
        try:
            while pending:
                kind, value = pending.pop(0)
                if kind == "then":
                    self.schedule_followup(value)
                elif kind == "close":
                    await self.close(code=value)
                    return
                else:
                    try:
                        await self.send_item(kind, value)
                    except Exception as error:
                        logger.warning(
                            "Couldn't send %s in room %s (%s)",
                            kind,
                            self.room.id if self.room else None,
                            type(error).__name__,
                        )
        except BaseException:
            for kind, value in pending:
                if kind == "then":
                    self.schedule_followup(value)
            raise

    async def send_item(self, kind, value):
        if kind == "json":
            await self.send(text_data=json.dumps(value, default=str))
        elif kind == "room":
            await self.channel_layer.group_send(self.room_group_name, value)
        elif kind == "inboxes":
            await realtime.asend_to_inboxes(value, layer=self.channel_layer)

    def schedule_followup(self, function):
        task = asyncio.ensure_future(self.run_followup(function, self.followup))
        task.add_done_callback(self.followup_done)
        self.followup = task

    def followup_done(self, task):
        """Retrieve the result so nothing is ever "never retrieved"; log a
        failure or cancellation (ids only)."""
        if task.cancelled():
            logger.warning(
                "Follow-up cancelled in room %s for user %s",
                self.room.id,
                self.user.pk,
            )
            return
        error = task.exception()
        if error is not None:
            logger.warning(
                "Follow-up failed in room %s for user %s (%s)",
                self.room.id,
                self.user.pk,
                type(error).__name__,
            )

    async def run_followup(self, function, previous):
        """A "then" item: another sync call, after the earlier follow-ups. A
        failure is logged and skipped: the room frames already went out and
        the socket stays open."""
        if previous is not None and not previous.done():
            # wait(), not gather(): cancelling this task must not cancel the
            # earlier one, and the earlier one's outcome doesn't matter here.
            await asyncio.wait({previous})
        try:
            await self.flush(await database_sync_to_async(function)())
        except Exception as error:
            logger.warning(
                "Couldn't finish sending in room %s for user %s (%s)",
                self.room.id,
                self.user.pk,
                type(error).__name__,
            )

    async def receive_typing(self):
        """A typing frame, without the shared database thread: membership is
        remembered in memory (see `member_ok`) and only rechecked in the
        database when TYPING_MEMBER_TTL has passed. The limit of one event a
        second per socket is in memory too."""
        now = time.monotonic()
        if not self.member_ok:
            await self.flush(
                [
                    (
                        "json",
                        error_frame("You're no longer in this chat", 403, "typing"),
                    ),
                    ("close", CloseCode.FORBIDDEN),
                ]
            )
            return
        if now - self.member_checked > TYPING_MEMBER_TTL:
            if not await database_sync_to_async(self.is_member)():
                self.member_ok = False
                await self.receive_typing()
                return
            self.member_checked = time.monotonic()
        if now - self.last_typing < 1.0:
            return
        self.last_typing = now
        await self.flush([("room", self.typing_event())])

    def typing_event(self):
        return {
            "type": WSChatType.CHAT_RESPONSE.value,
            "data": {
                "type": WSChatType.TYPING.value,
                "user": self.user.username,
                "name": display_name(self.user),
            },
        }

    # Sync core

    def is_member(self):
        return self.room.members.filter(pk=self.user.pk).exists()

    def handle_frame(self, payload):
        """Check membership and the rate limit, then run the handler for
        `payload` (a dict). Returns the outbox."""
        self.out = []
        # Membership can change while the socket is open (removed, left, group
        # deleted); check it on every frame rather than trusting connect().
        if not self.is_member():
            self.reject_open(403, "You're no longer in this chat", CloseCode.FORBIDDEN)
            return self.out

        handlers = {
            WSChatType.SAVE_MESSAGE.value: self.handle_save_message,
            WSChatType.CLEAR_ROOM.value: self.handle_clear_room,
            WSChatType.EDIT_MESSAGE.value: self.handle_edit_message,
            WSChatType.DELETE_MESSAGE.value: self.handle_delete_message,
            WSChatType.READ.value: self.handle_read,
            WSChatType.TYPING.value: self.handle_typing,
            WSChatType.REACT.value: self.handle_react,
        }
        handler = handlers.get(payload.get("type"))
        if handler is None:
            self.send_error("Invalid type")
            return self.out
        self.current_frame = payload["type"]
        if payload["type"] in WRITE_FRAMES and not self.allow_write():
            self.current_frame = None
            return self.out
        try:
            handler(payload)
        finally:
            self.current_frame = None
        return self.out

    # Handlers

    def allow_write(self):
        """Count a write frame against the user's limit. Over it, answer
        429 and, if the socket keeps flooding, close it."""
        if ratelimit.hit(f"ws:write:{self.user.pk}", WRITE_LIMIT, WRITE_WINDOW):
            self.flood_strikes = 0
            return True
        self.flood_strikes += 1
        if self.flood_strikes >= FLOOD_STRIKES:
            self.reject_open(429, "Slow down", CloseCode.RATE_LIMITED)
        else:
            self.send_error("Slow down", code=429)
        return False

    def clean_content(self, payload):
        """Trimmed message text, or None after sending the sender an error."""
        content = payload.get("message")
        if not isinstance(content, str) or not content.strip():
            self.send_error("Message cannot be empty")
            return None
        content = content.strip()
        if len(content) > MAX_MESSAGE_LENGTH:
            self.send_error(f"Message is longer than {MAX_MESSAGE_LENGTH} characters")
            return None
        return content

    def own_message(self, payload):
        """The sender's own, not deleted, message in this room named by `id`."""
        try:
            message_id = uuid.UUID(str(payload.get("id")))
        except ValueError:
            message_id = None
        message = (
            Message.objects.filter(
                id=message_id,
                room=self.room,
                user=self.user,
                deleted_at__isnull=True,
                kind__in=Message.CONVERSATION_KINDS,
                visible_for=self.user,
            )
            .select_related("user", "reply_to__user")
            .first()
            if message_id
            else None
        )
        if message is None:
            self.send_error("You can only change your own messages", code=403)
        return message

    def send_message_frame(
        self,
        frame_type,
        message,
        visible_to,
        reactions=None,
        mention_list=None,
        whisper_to=None,
    ):
        """Queue `message` as a `frame_type` frame for the room sockets of the
        users in `visible_to`. For a reply, those who can also see the
        original get its quote; the rest get only {"id", "available": false}
        (one extra query). `reactions`, `mention_list` and
        `whisper_to` are the message's `reactions`, `mentions` and
        `whisper_to` for message_data (`visible_to` of a whisper is its
        audience). Returns the pks in
        `visible_to` who can see the original (all of them for non-replies)."""
        visible_to = list(visible_to)
        # Deleted replies carry no quote (see presenters.reply_data).
        if message.reply_to_id is not None and not message.is_deleted:
            sees_original = set(
                Message.visible_for.through.objects.filter(
                    message_id=message.reply_to_id,
                    message__room_id=message.room_id,  # never quote across rooms
                    user_id__in=visible_to,
                ).values_list("user_id", flat=True)
            )
        else:
            sees_original = set(visible_to)
        groups = [
            (True, [pk for pk in visible_to if pk in sees_original]),
            (False, [pk for pk in visible_to if pk not in sees_original]),
        ]
        for reply_visible, pks in groups:
            if not pks:
                continue
            self.out.append(
                (
                    "room",
                    {
                        "type": WSChatType.CHAT_RESPONSE.value,
                        "data": {
                            "type": frame_type,
                            **message_data(
                                message,
                                reply_visible=reply_visible,
                                reactions=reactions,
                                mentions=mention_list,
                                whisper_to=whisper_to,
                            ),
                        },
                        "visible_to": pks,
                    },
                )
            )
        return sees_original

    def current_members(self):
        """The room's current members (enough of each for mentions)."""
        return list(self.room.members.only("pk", "username", "first_name", "last_name"))

    def current_viewers(self, message):
        """Current members who can still see `message`: not those who
        cleared it, joined after it, or left (even if their socket missed
        the revoke)."""
        return list(
            message.visible_for.filter(memberships__room=self.room).only(
                "pk", "username", "first_name", "last_name"
            )
        )

    def broadcast_update(self, message, mention_list=None):
        """Send the edit or delete only to people who can see the message
        (current_viewers), and ask the same people's room lists to refresh
        this room's preview (the counts may have changed too).
        `mention_list` is the message's `mentions` list; None loads it."""
        visible_to = [user.pk for user in self.current_viewers(message)]
        if mention_list is None:
            mention_list = mentions_for_messages([message]).get(message.pk, [])
        self.send_message_frame(
            WSChatType.MESSAGE_UPDATED.value,
            message,
            visible_to,
            reactions=reactions_for_message(message),
            mention_list=mention_list,
            whisper_to=whisper_people([message]).get(message.pk),
        )
        live_rooms.room_refresh(
            self.room.id,
            visible_to,
            deleted=message.pk if message.deleted_at is not None else None,
        )

    def handle_edit_message(self, payload):
        content = self.clean_content(payload)
        if content is None:
            return
        message = self.own_message(payload)
        if message is None:
            return
        mentioned = None
        if content != message.content:
            # Mentions follow the new text, matched against current members
            # other than the author, exactly as for a new message. Who can
            # still see it isn't consulted, so the author's frame can't tell
            # who cleared their history; counts and frames filter by
            # visibility on their own.
            # A whisper's candidates are its audience only: anyone else's
            # @name stays plain text.
            # (the recipient snapshot, not visible_for, so the author's
            # frame still can't tell who cleared their history).
            pool = self.current_members()
            if message.whisper:
                recipients = set(message.whisper_to.values_list("pk", flat=True))
                pool = [u for u in pool if u.pk in recipients]
            candidates = [u for u in pool if u.pk != self.user.pk]
            now = timezone.now()
            with transaction.atomic():
                # Only while it isn't deleted: an edit racing a delete from
                # another tab mustn't bring back text or mentions.
                saved = Message.objects.filter(
                    pk=message.pk, deleted_at__isnull=True
                ).update(content=content, edited_at=now)
                if not saved:
                    return
                message.content = content
                message.edited_at = now
                mentioned = mentions.sync_mentions(
                    message, mentions.find_mentions(content, candidates)
                )
        self.broadcast_update(
            message,
            mention_list=None if mentioned is None else mentions_data(mentioned),
        )

    def handle_delete_message(self, payload):
        message = self.own_message(payload)
        if message is None:
            return
        # A deleted message keeps no reactions.
        with transaction.atomic():
            message.deleted_at = timezone.now()
            message.content = ""
            message.save(update_fields=["deleted_at", "content"])
            Reaction.objects.filter(message=message).delete()
            mentions.clear_mentions(message)
        self.broadcast_update(message, mention_list=[])

    def reply_target(self, payload):
        """The message named by `reply_to` (locked to this room, a text
        message the sender can see and that isn't deleted), or None when the
        frame isn't a reply. Raises CantReply for anything else."""
        value = payload.get("reply_to")
        if value is None:
            return None
        try:
            original_id = uuid.UUID(value) if isinstance(value, str) else None
        except ValueError:
            original_id = None
        if original_id is None:
            raise CantReply
        original = (
            Message.objects.filter(
                id=original_id,
                room=self.room,
                kind__in=Message.CONVERSATION_KINDS,
                deleted_at__isnull=True,
                visible_for=self.user,
            )
            .select_related("user")
            .first()
        )
        if original is None:
            raise CantReply
        return original

    def message_kind(self, payload):
        """The frame's `kind` ("text" when absent, or "action"), or None
        after sending the sender an error."""
        kind = payload.get("kind", Message.Kinds.TEXT.value)
        if kind not in (Message.Kinds.TEXT.value, Message.Kinds.ACTION.value):
            self.send_error(INVALID_KIND)
            return None
        if kind == Message.Kinds.ACTION.value and payload.get("reply_to") is not None:
            self.send_error(ACTION_CANT_REPLY)
            return None
        return kind

    def handle_save_message(self, payload):
        kind = self.message_kind(payload)
        if kind is None:
            return
        content = self.clean_content(payload)
        if content is None:
            return

        original = None
        try:
            # Check the target and insert together; if the original is
            # removed from the database in between, the foreign key fails at
            # commit and nothing is saved. The members (with their mute
            # state, for notifications) are read in the same transaction,
            # so visibility and notifications agree on who's in the room.
            with transaction.atomic():
                memberships = list(self.room.memberships.select_related("user"))
                members = [entry.user for entry in memberships]
                original = self.reply_target(payload)
                recipients = services.resolve_whisper(
                    self.room,
                    self.user,
                    members,
                    payload.get("whisper_to"),
                    original,
                    content,
                )
                if recipients is not None:
                    # A whisper's audience is the sender and the recipients:
                    # everything below (frames, counts, notifications,
                    # mentions) works from these, never from every member.
                    audience = {self.user.pk, *(u.pk for u in recipients)}
                    members = [m for m in members if m.pk in audience]
                    memberships = [m for m in memberships if m.user_id in audience]
                message = Message.objects.create(
                    content=content,
                    room=self.room,
                    user=self.user,
                    reply_to=original,
                    kind=kind,
                    whisper=recipients is not None,
                )
                if recipients is not None:
                    message.whisper_to.add(*recipients)
                message.visible_for.add(*members)
                mentioned = mentions.sync_mentions(
                    message,
                    mentions.find_mentions(
                        content, [m for m in members if m.pk != self.user.pk]
                    ),
                    new=True,
                )
        except CantReply:
            self.send_error(CANT_REPLY)
            return
        except services.WhisperError as error:
            self.send_error(str(error))
            return
        except IntegrityError:
            if original is None:
                raise
            logger.info("Reply target vanished in room %s", self.room.id)
            self.send_error(CANT_REPLY)
            return

        mention_list = mentions_data(mentioned)
        sees_original = self.send_message_frame(
            WSChatType.SAVE_MESSAGE.value,
            message,
            [m.pk for m in members],
            mention_list=mention_list,
            whisper_to=None if recipients is None else whisper_list(recipients),
        )
        # A reply is "for" the original's author only while they can still
        # see the original (as in the room counts).
        reply_to_author = None
        if original is not None and original.user_id in sees_original:
            reply_to_author = original.user_id
        # The room frames go out first; the rest is a second sync call.
        self.out.append(
            (
                "then",
                partial(
                    self.finish_save,
                    message,
                    members,
                    memberships,
                    mentioned,
                    reply_to_author,
                    mention_list,
                    None if recipients is None else whisper_list(recipients),
                ),
            )
        )

    def finish_save(
        self,
        message,
        members,
        memberships,
        mentioned,
        reply_to_author,
        mention_list,
        whisper_to=None,
    ):
        """The second sync call of a save, after the room frames went out:
        mark the room read for the sender, work out the counts, and return
        the inbox updates, then the notifications (so a socket gets them in
        that order)."""
        # A busy database (SQLite locked) shouldn't close the socket: the
        # message is saved and shown; the next read frame or page load marks
        # the room read anyway. Before the counts, which depend on it.
        try:
            presence.mark_read(self.user, self.room, message.created_at)
        except OperationalError as error:
            logger.warning(
                "Couldn't mark room %s read for user %s (%s)",
                self.room.id,
                self.user.pk,
                type(error).__name__,
            )
        # Members may have been removed since the save: send only to those
        # still in the room (one query).
        current = set(
            Membership.objects.filter(room=self.room).values_list("user_id", flat=True)
        )
        members = [m for m in members if m.pk in current]
        memberships = [m for m in memberships if m.user_id in current]
        outbox = [
            (
                "inboxes",
                self.inbox_events(
                    message,
                    members,
                    mentioned,
                    reply_to_author,
                    mention_list,
                    whisper_to,
                ),
            )
        ]
        events = notifications.new_message_events(
            self.room, message, memberships, mentioned, reply_to_author
        )
        if events:
            outbox.append(("inboxes", events))
        return outbox

    def inbox_events(
        self,
        message,
        members,
        mentioned,
        reply_to_author,
        mention_list,
        whisper_to=None,
    ):
        """The inbox event for every member's sockets about new activity in
        this room, as (user pk, event) pairs.
        The room list never shows quotes, so `reply_to` is always null here
        (and the original's text can't reach anyone who can't see it).

        Each member's unread and mention counts are worked out here, once
        for everyone in a few set-based queries, and go in that member's
        event, so their inbox sockets (often several tabs each) don't each
        query the database. The event also carries the room type, who was
        mentioned and whose message this replies to, if they can see it
        (server-side only), for `for_you`. The caller sends them all together."""
        group = self.room.type == Room.RoomTypes.GROUP
        counts = presence.room_counts_for_users(
            self.room.id, [member.pk for member in members], group
        )
        data = {
            **message_data(message, mentions=mention_list, whisper_to=whisper_to),
            "reply_to": None,
        }
        event = {
            "type": "inbox.message",
            "room": str(self.room.id),
            "group": group,
            "author": self.user.pk,
            "mentioned": [user.pk for user in mentioned],
            "reply_to_author": reply_to_author,
            "data": data,
        }
        return [
            (member.pk, {**event, "counts": counts.get(member.pk, (0, 0))})
            for member in members
        ]

    def handle_read(self, payload):
        # A busy database (SQLite locked) shouldn't close the socket: the
        # next read frame or page load marks the room read anyway.
        try:
            presence.mark_read(self.user, self.room, notify=True)
        except OperationalError as error:
            logger.warning(
                "Couldn't mark room %s read for user %s (%s)",
                self.room.id,
                self.user.pk,
                type(error).__name__,
            )

    def handle_typing(self, payload):
        # At most one typing event per second per socket.
        now = time.monotonic()
        if now - self.last_typing < 1.0:
            return
        self.last_typing = now
        self.out.append(("room", self.typing_event()))

    def handle_react(self, payload):
        if reactions.rate_limited(self.user.pk):
            self.send_error("Slow down", code=429)
            return
        try:
            frame, changed = reactions.set_reaction(
                self.user,
                self.room,
                payload.get("id"),
                payload.get("emoji"),
                payload.get("on"),
            )
        except reactions.CantReact:
            self.send_error(reactions.CANT_REACT)
            return
        except OperationalError as error:
            # A busy database (SQLite locked) shouldn't close the socket; the
            # client may try again.
            logger.warning(
                "Couldn't save a reaction in room %s for user %s (%s)",
                self.room.id,
                self.user.pk,
                type(error).__name__,
            )
            self.send_error("Try again", code=503)
            return
        if not changed:
            # Already as asked: nobody else needs to hear, but this socket
            # gets the current state so it can settle its chips.
            self.send_json(frame)

    def handle_clear_room(self, payload):
        """Hide the room's messages from the sender. With `delete_mine` true
        also delete the sender's own messages for everyone."""
        delete_mine = payload.get("delete_mine", False)
        if not isinstance(delete_mine, bool):
            self.send_error("Invalid value")
            return
        seen = {}
        with transaction.atomic():
            if delete_mine:
                seen = services.delete_own_messages(self.user, self.room)
            services.clear_room_for(self.user, self.room)
            # Mention rows of other people's messages stay: they record what
            # the text says, so the author's view of their own message doesn't
            # change when someone clears. Everything "for you" filters by
            # visible_for instead.
            self.announce_deleted(seen)
            if not seen:
                # Nothing was announced (a plain clear, or nothing of mine to
                # delete): the clearer's other tabs and devices still refetch
                # the row, so its badges drop to zero there too.
                live_rooms.room_refresh(self.room.id, {self.user.pk})
            # Every tab of the clearer hears of it, nobody else does.
            realtime.broadcast_frame_after_commit(
                self.room.id,
                {
                    "type": WSChatType.CLEAR_ROOM.value,
                    "cleared": True,
                    "for": self.user.username,
                },
                visible_to=[self.user.pk],
            )

    def announce_deleted(self, seen):
        """Queue, for after commit, `messages_deleted` frames telling each
        person's sockets which of the deleted messages they could see (in
        chunks), and a `room_refresh` for their room lists. People with the
        same ids share one event."""
        if not seen:
            return
        by_ids = {}
        for pk, ids in seen.items():
            by_ids.setdefault(tuple(ids), []).append(pk)
        size = services.DELETED_IDS_CHUNK
        for ids, pks in by_ids.items():
            for i in range(0, len(ids), size):
                realtime.broadcast_frame_after_commit(
                    self.room.id,
                    {"type": "messages_deleted", "ids": list(ids[i : i + size])},
                    visible_to=pks,
                )
        live_rooms.room_refresh(self.room.id, set(seen) | {self.user.pk})

    # Helpers (sync core: they queue frames in the outbox)

    def send_json(self, data):
        self.out.append(("json", data))

    def send_error(self, message, code=400):
        self.send_json(error_frame(message, code, self.current_frame))

    def reject_open(self, code, message, close_code):
        """Tell an open socket why, then close it."""
        self.send_error(message, code=code)
        self.out.append(("close", close_code))

    # Channel layer events (async, no database: they only send)

    async def session_revoked(self, event):
        await self.close(code=CloseCode.SESSION_CHANGED)

    async def chat_response(self, event):
        # Events about one message carry the pks of the people who may see it
        # (never sent on to the client); everything else goes to every socket.
        if self.room_group_name is None:
            return  # refused in connect(); events queued before the discard
        visible_to = event.get("visible_to")
        if visible_to is not None and self.user.pk not in visible_to:
            return
        await self.send(text_data=json.dumps(event["data"], default=str))

    async def membership_revoked(self, event):
        """Sent when someone is removed or leaves; only their sockets close."""
        if self.room_group_name is None:
            return  # already refused and closing
        if event["user_id"] == self.user.pk:
            self.member_ok = False
            await self.flush(
                [
                    ("json", error_frame("You're no longer in this chat", 403)),
                    ("close", CloseCode.FORBIDDEN),
                ]
            )

    async def room_deleted(self, event):
        if self.room_group_name is None:
            return  # already refused and closing
        self.member_ok = False
        await self.flush(
            [
                ("json", error_frame("This chat was deleted", 404)),
                ("close", CloseCode.NOT_FOUND),
            ]
        )

    async def reject(self, code, message, close_code):
        """Accept briefly so the client receives the reason, then close."""
        await self.accept()
        await self.flush([("json", error_frame(message, code)), ("close", close_code)])

    @staticmethod
    def get_room(room_id):
        try:
            return Room.objects.get(id=uuid.UUID(str(room_id)))
        except (Room.DoesNotExist, ValueError, TypeError):
            return None


class InboxConsumer(PureDispatchMixin, AsyncWebsocketConsumer):
    """One socket per signed-in page: presence for the people you share rooms
    with, and activity (new messages, unread counts) in all your rooms.

    Client frames: {"type": "ping"} every 30 seconds keeps you online and
    returns a fresh presence snapshot. See docs/websocket-protocol.md.

    Async like ChatConsumer: the event handlers below only send; database
    work is one `database_sync_to_async` call per connect, disconnect and ping.
    """

    group_name = None

    async def connect(self):
        self.user = self.scope.get("user")
        if self.user is None or not self.user.is_authenticated:
            # Accept first: a close before accept is an HTTP 403 to the
            # browser (a bare 1006), so the page couldn't tell it was signed
            # out and would retry forever.
            await self.accept()
            await self.close(code=CloseCode.UNAUTHENTICATED)
            return
        await join_user_group(self)
        self.group_name = inbox_group(self.user.pk)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        came_online, contacts, online = await database_sync_to_async(self.open)()
        if came_online and contacts is not None:
            await self.broadcast_presence(contacts, True)
        await self.send_snapshot(online)

    # Sync core

    def open(self):
        """Record the connection; returns (came online, the pks to tell,
        the contacts' online usernames). The pks are None for someone who
        hides their online status (nobody is told)."""
        came_online = presence.open_connection(self.user, self.channel_name)
        contacts, online = self.contacts_and_online()
        return came_online, contacts, online

    def close_and_list(self):
        """Forget the connection; returns (went offline, the pks to tell,
        None if nobody is)."""
        went_offline = presence.close_connection(self.user, self.channel_name)
        if not shows_online(self.user):
            return went_offline, None
        return went_offline, self.viewer_pks(presence.contacts_of(self.user))

    @staticmethod
    def viewer_pks(contacts):
        """The contacts who show their own online status: the others see
        nobody online, so they get no presence either."""
        return list(contacts.filter(shows_online_q()).values_list("pk", flat=True))

    def contacts_and_online(self):
        """(the pks to tell about this user, the contacts online now).
        Someone who hides their status tells nobody and sees nobody."""
        if not shows_online(self.user):
            return None, []
        contacts = presence.contacts_of(self.user)
        return (
            self.viewer_pks(contacts),
            sorted(presence.online_usernames(contacts)),
        )

    def ping(self):
        presence.touch_connection(self.channel_name)
        return self.contacts_and_online()[1]

    async def disconnect(self, close_code):
        try:
            if not self.group_name:
                return
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
            went_offline, contacts = await database_sync_to_async(self.close_and_list)()
            if went_offline and contacts is not None:
                await self.broadcast_presence(contacts, False)
        finally:
            await leave_user_group(self)

    async def receive(self, text_data=None, bytes_data=None):
        try:
            payload = json.loads(text_data or "")
        except (TypeError, ValueError):
            return
        if isinstance(payload, dict) and payload.get("type") == "ping":
            await self.send_snapshot(await database_sync_to_async(self.ping)())

    async def broadcast_presence(self, contacts, online):
        """Tell every contact's inbox sockets, all at once."""
        event = {"type": "inbox.presence", "user": self.user.username, "online": online}
        await realtime.asend_to_inboxes(
            [(pk, event) for pk in contacts], layer=self.channel_layer
        )

    async def send_snapshot(self, online):
        await self.send(
            text_data=json.dumps({"type": "presence_snapshot", "online": online})
        )

    # Channel layer events (async, no database: they only send)

    async def session_revoked(self, event):
        await self.close(code=CloseCode.SESSION_CHANGED)

    async def inbox_snapshot(self, event):
        """This user changed "show when I'm online": a fresh snapshot."""
        await self.send_snapshot(event["online"])

    async def inbox_presence(self, event):
        await self.send(
            text_data=json.dumps(
                {"type": "presence", "user": event["user"], "online": event["online"]}
            )
        )

    async def inbox_room(self, event):
        """A room was added to or changed in this user's list."""
        frame = {"type": event["frame"], "room": event["room"]}
        if "added_by" in event:
            frame["added_by"] = event["added_by"]
        await self.send(text_data=json.dumps(frame))

    async def inbox_room_removed(self, event):
        await self.send(
            text_data=json.dumps({"type": "room_removed", "room": event["room"]})
        )

    async def inbox_notify(self, event):
        """A browser notification for this user (see chat/notifications.py);
        the page shows it only while hidden."""
        await self.send(text_data=json.dumps(event["data"]))

    async def inbox_rooms_muted(self, event):
        """This user muted or unmuted these rooms (in any tab)."""
        await self.send(
            text_data=json.dumps(
                {
                    "type": "rooms_muted",
                    "rooms": event["rooms"],
                    "muted": event["muted"],
                }
            )
        )

    async def inbox_room_read(self, event):
        """This user read the room in another tab or device: clear its
        badge here too."""
        frame = {"type": "room_read", "room": event["room"]}
        if event.get("read_at"):
            frame["read_at"] = event["read_at"]
        await self.send(text_data=json.dumps(frame))

    async def inbox_room_refresh(self, event):
        """A message in the room was edited or deleted: refetch its row."""
        frame = {"type": "room_refresh", "room": event["room"]}
        if event.get("deleted"):
            frame["deleted"] = event["deleted"]
        await self.send(text_data=json.dumps(frame))

    async def inbox_message(self, event):
        """New message in one of this user's rooms: their capped counts for
        it (worked out by the sender, see ChatConsumer.inbox_events, which
        always includes them, so no query here) and whether it's for them."""
        unread, mention_count = event.get("counts", (0, 0))
        await self.send(
            text_data=json.dumps(
                {
                    "type": "room_activity",
                    "room": event["room"],
                    "unread": unread,
                    "mentions": mention_count,
                    "for_you": self.for_you(event),
                    "message": event["data"],
                }
            )
        )

    def for_you(self, event):
        """ "mention" if the message names this user, "reply" if it answers
        one of their messages, else None (always None in direct chats and
        for the author)."""
        if not event.get("group") or event.get("author") == self.user.pk:
            return None
        if self.user.pk in event.get("mentioned", ()):
            return "mention"
        if event.get("reply_to_author") == self.user.pk:
            return "reply"
        return None

"""Sending events to room and inbox sockets from anywhere (views, services).

Group names live here so the consumers and the HTTP side agree on them.

Services that change the database inside a transaction use the
`*_after_commit` helpers: the event goes out only once the change is saved
(never on rollback), in the order it was queued, and a failed send is logged
and skipped so it can't break the request.
"""

import asyncio
import hashlib
import logging
import weakref

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

logger = logging.getLogger(__name__)

# At most this many inbox group sends are in flight at once, so a burst (a
# mass disconnect fanning presence out) stays inside the channels_redis
# connection pool instead of failing with "Too many connections".
INBOX_SEND_CONCURRENCY = 20

# One gate per event loop, shared by every asend_to_inboxes call in the
# process, so a burst of calls (e.g. many sockets closing at once) stays
# within the channel layer's connection pool. Keyed by loop because an
# asyncio.Semaphore is bound to the loop it is first used on.
_inbox_gates = weakref.WeakKeyDictionary()


def _inbox_gate():
    loop = asyncio.get_running_loop()
    gate = _inbox_gates.get(loop)
    if gate is None:
        gate = _inbox_gates[loop] = asyncio.Semaphore(INBOX_SEND_CONCURRENCY)
    return gate


def room_group(room_id):
    """Channel layer group for everyone with this room open."""
    return f"chat_room_{room_id.hex}"


def inbox_group(user_pk):
    """Channel layer group for all of one user's inbox sockets."""
    return f"inbox_user_{user_pk}"


def session_group(session_key):
    """Channel layer group for every socket opened with one browser session,
    so signing out closes that browser's other tabs. The key is a secret, so
    the group is named by its hash."""
    digest = hashlib.sha256(session_key.encode()).hexdigest()[:40]
    return f"session_{digest}"


def user_group(user_pk):
    """Channel layer group for every socket of one user (room and inbox
    sockets): used to close them when their sessions are revoked."""
    return f"user_{user_pk}"


def send_to_room(room_id, event):
    layer = get_channel_layer()
    if layer is not None:
        async_to_sync(layer.group_send)(room_group(room_id), event)


def send_to_inbox(user_pk, event):
    layer = get_channel_layer()
    if layer is not None:
        async_to_sync(layer.group_send)(inbox_group(user_pk), event)


async def asend_to_room(room_id, event, layer=None):
    """Async send_to_room, for consumers and other code on the event loop."""
    layer = layer or get_channel_layer()
    if layer is not None:
        await layer.group_send(room_group(room_id), event)


async def asend_to_inboxes(events, layer=None, report=None):
    """Send each (user pk, event) to that user's inbox sockets, all at once:
    the group sends run together, instead of one round trip per user. The
    sends run concurrently (at most INBOX_SEND_CONCURRENCY at a time across the process), so pass at most one event per user when order
    matters. A failed send is skipped; returns how many failed. Each is
    logged (user pk and error type), unless `report` is a list: then
    (user pk, error type) pairs are appended to it and the caller logs."""
    layer = layer or get_channel_layer()
    if layer is None or not events:
        return 0
    gate = _inbox_gate()

    async def send_one(pk, event):
        async with gate:
            await layer.group_send(inbox_group(pk), event)

    results = await asyncio.gather(
        *(send_one(pk, event) for pk, event in events),
        return_exceptions=True,
    )
    failed = 0
    for (pk, event), result in zip(events, results):
        if isinstance(result, BaseException):
            failed += 1
            if report is not None:
                report.append((pk, type(result).__name__))
                continue
            logger.warning(
                "Couldn't send %s to user %s (%s)",
                event.get("type"),
                pk,
                type(result).__name__,
            )
    return failed


def send_to_inboxes(events, layer=None, report=None):
    """Sync version of asend_to_inboxes, for services and views: one hop
    into the event loop for all of the sends. Never call it from the event
    loop thread (use asend_to_inboxes there)."""
    layer = layer or get_channel_layer()
    if layer is None or not events:
        return 0
    return async_to_sync(asend_to_inboxes)(events, layer=layer, report=report)


def frame_event(data, visible_to=None):
    """A room event that delivers `data` as a frame to every socket in the
    room, or only to sockets of users whose pks are in `visible_to`."""
    event = {"type": "chat_response", "data": data}
    if visible_to is not None:
        event["visible_to"] = list(visible_to)
    return event


def broadcast_frame(room_id, data, visible_to=None):
    """Deliver `data` as a frame to the room's sockets now (see frame_event)."""
    send_to_room(room_id, frame_event(data, visible_to))


def _event_name(event):
    if event.get("type") == "chat_response":
        return f"chat_response/{event['data'].get('type')}"
    return event.get("type")


def _send_to_room_safely(room_id, event):
    try:
        send_to_room(room_id, event)
    except Exception as error:
        logger.warning(
            "Couldn't send %s to room %s (%s)",
            _event_name(event),
            room_id,
            type(error).__name__,
        )


def send_to_room_after_commit(room_id, event):
    """Send `event` to the room's sockets once the current transaction
    commits (at once outside one). Failures are logged, not raised."""
    transaction.on_commit(lambda: _send_to_room_safely(room_id, event))


def broadcast_frame_after_commit(room_id, data, visible_to=None):
    send_to_room_after_commit(room_id, frame_event(data, visible_to))

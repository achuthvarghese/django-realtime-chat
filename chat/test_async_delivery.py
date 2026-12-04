"""P13 async delivery: the consumers are async, database work runs in short
sync calls, and sending never waits on the database thread."""

import asyncio
import gc
import logging
import threading
from unittest import mock

import pytest
from channels.db import database_sync_to_async
from django.db import OperationalError

from chat import presence
from chat.channels.consumers import ChatConsumer
from chat.models import Membership, Message
from chat.realtime import user_group
from chat.tests import (  # noqa: F401 (fixtures)
    arjun,
    group,
    lee,
    make_communicator,
    make_inbox,
    maya,
    room,
)

WAIT = 3


class Boom(BaseException):
    """Not an Exception: what `except Exception` misses."""


class Gate:
    """room_counts_for_users that holds the database thread until released,
    so a test needs no sleeps or timing ratios: frames either arrive while
    the thread is held, or they don't."""

    def __init__(self):
        self.real = presence.room_counts_for_users
        self.entered = threading.Event()
        self.release = threading.Event()

    def __call__(self, *args, **kwargs):
        self.entered.set()
        assert self.release.wait(WAIT * 3), "gate never released"
        return self.real(*args, **kwargs)

    async def held(self):
        """Wait until the follow-up is inside the gate."""
        assert await asyncio.to_thread(self.entered.wait, WAIT)

    def open(self):
        self.release.set()


class GatedPatch:
    """Patches the counts with a gate and always opens it on the way out, so
    a failing test can't leave the database thread held."""

    def __init__(self, gate):
        self.gate = gate
        self.patch = mock.patch(
            "chat.channels.consumers.presence.room_counts_for_users",
            side_effect=gate,
        )

    def __enter__(self):
        self.patch.start()

    def __exit__(self, *exc):
        self.gate.open()
        self.patch.stop()


def gated():
    gate = Gate()
    return gate, GatedPatch(gate)


@pytest.mark.django_db(transaction=True)
class TestSendingDoesNotWaitForCounts:
    async def test_room_frames_arrive_before_the_slow_counts(self, maya, arjun, room):
        sender = make_communicator(room.id, maya)
        other = make_communicator(room.id, arjun)
        await sender.connect()
        await other.connect()
        gate, patch = gated()
        with patch:
            await sender.send_json_to({"type": "save_message", "message": "hi"})
            await gate.held()
            # The counts hold the database thread; the room frames were
            # sent before them and arrive anyway.
            theirs = await other.receive_json_from(timeout=WAIT)
            mine = await sender.receive_json_from(timeout=WAIT)
            assert theirs["message"] == mine["message"] == "hi"
            gate.open()
            await sender.disconnect()
        await other.disconnect()

    async def test_inbox_update_still_follows_with_counts(self, maya, arjun, room):
        inbox = make_inbox(arjun)
        await inbox.connect()
        await inbox.receive_json_from()
        sender = make_communicator(room.id, maya)
        await sender.connect()
        await sender.send_json_to({"type": "save_message", "message": "hi"})
        await sender.receive_json_from()
        frames = []
        while not await inbox.receive_nothing(timeout=0.3):
            frames.append(await inbox.receive_json_from())
        # Counts first, then the notification: the order a socket always saw.
        assert [f["type"] for f in frames] == ["room_activity", "notify"]
        assert frames[0]["unread"] == 1
        await sender.disconnect()
        await inbox.disconnect()

    async def test_a_busy_thread_does_not_delay_another_rooms_frames(
        self, maya, arjun, room, group
    ):
        from channels.layers import get_channel_layer

        from chat.realtime import frame_event, room_group

        busy = make_communicator(room.id, maya)
        quiet = make_communicator(group.id, maya)
        await busy.connect()
        await quiet.connect()
        gate, patch = gated()
        with patch:
            await busy.send_json_to({"type": "save_message", "message": "busy"})
            await busy.receive_json_from(timeout=WAIT)
            await gate.held()  # the second sync call now holds the thread
            await get_channel_layer().group_send(
                room_group(group.id), frame_event({"type": "typing", "user": "x"})
            )
            # Sending is async now: it needs no turn on the database thread.
            frame = await quiet.receive_json_from(timeout=WAIT)
            assert frame["type"] == "typing"
            gate.open()
            await busy.disconnect()
        await quiet.disconnect()

    async def test_typing_is_not_delayed_by_another_sockets_database_work(
        self, maya, arjun, lee, room, group
    ):
        busy = make_communicator(room.id, maya)
        typist = make_communicator(group.id, lee)
        watcher = make_communicator(group.id, maya)
        await busy.connect()
        await typist.connect()
        await watcher.connect()
        gate, patch = gated()
        with patch:
            await busy.send_json_to({"type": "save_message", "message": "busy"})
            await gate.held()
            await typist.send_json_to({"type": "typing"})
            frame = await watcher.receive_json_from(timeout=WAIT)
            assert (frame["type"], frame["user"]) == ("typing", "lee")
            gate.open()
            await busy.disconnect()
        await typist.disconnect()
        await watcher.disconnect()

    async def test_typing_by_a_removed_member_is_refused_after_the_ttl(
        self, maya, arjun, room
    ):
        socket = make_communicator(room.id, arjun)
        other = make_communicator(room.id, maya)
        await socket.connect()
        await other.connect()
        await database_sync_to_async(
            Membership.objects.filter(room=room, user=arjun).delete
        )()
        # Within the TTL the in-memory state is trusted (the revoke event is
        # what closes the socket); once stale, the database is asked.
        with mock.patch("chat.channels.consumers.TYPING_MEMBER_TTL", -1):
            await socket.send_json_to({"type": "typing"})
            frame = await socket.receive_json_from(timeout=WAIT)
        assert (frame["type"], frame["code"], frame["for"]) == ("error", 403, "typing")
        assert (await socket.receive_output())["code"] == 4403
        assert await other.receive_nothing(timeout=0.3)
        await other.disconnect()
        await socket.disconnect()

    async def test_membership_revoked_event_stops_typing_at_once(
        self, maya, arjun, room
    ):
        from chat.realtime import send_to_room

        socket = make_communicator(room.id, arjun)
        other = make_communicator(room.id, maya)
        await socket.connect()
        await other.connect()
        await database_sync_to_async(send_to_room)(
            room.id, {"type": "membership.revoked", "user_id": arjun.pk}
        )
        await socket.receive_json_from()
        await socket.receive_output()
        await socket.send_json_to({"type": "typing"})
        assert await other.receive_nothing(timeout=0.3)
        await other.disconnect()
        await socket.disconnect()


@pytest.mark.django_db(transaction=True)
class TestFollowupLifecycle:
    async def test_disconnect_right_after_save_still_delivers_inbox_update(
        self, maya, arjun, room
    ):
        inbox = make_inbox(arjun)
        await inbox.connect()
        await inbox.receive_json_from()
        sender = make_communicator(room.id, maya)
        await sender.connect()
        gate, patch = gated()
        with patch:
            await sender.send_json_to({"type": "save_message", "message": "hi"})
            await gate.held()
            disconnecting = asyncio.ensure_future(sender.disconnect())
            await asyncio.sleep(0)
            assert not disconnecting.done()  # waits for the follow-up
            gate.open()
            await disconnecting
        frame = await inbox.receive_json_from(timeout=WAIT)
        assert (frame["type"], frame["unread"]) == ("room_activity", 1)
        await inbox.disconnect()

    async def test_cancelled_disconnect_does_not_cancel_the_followup(
        self, maya, arjun, room
    ):
        inbox = make_inbox(arjun)
        await inbox.connect()
        await inbox.receive_json_from()
        sender = make_communicator(room.id, maya)
        await sender.connect()
        problems = []
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda loop, context: problems.append(context))
        gate, patch = gated()
        with patch:
            await sender.send_json_to({"type": "save_message", "message": "one"})
            await gate.held()
            # The server cancels the app task while disconnect waits.
            await sender.send_input({"type": "websocket.disconnect", "code": 1000})
            await asyncio.sleep(0.1)
            sender.future.cancel()
            gate.open()
            frame = await inbox.receive_json_from(timeout=WAIT)
        # The follow-up ran though disconnect was cancelled while waiting.
        assert (frame["type"], frame["unread"]) == ("room_activity", 1)
        gc.collect()
        assert problems == []
        await inbox.disconnect()

    async def test_disconnect_gives_up_waiting_after_the_grace_period(
        self, maya, room, caplog
    ):
        sender = make_communicator(room.id, maya)
        await sender.connect()
        gate, patch = gated()
        with patch, mock.patch("chat.channels.consumers.FOLLOWUP_GRACE", 0.2):
            with caplog.at_level(logging.WARNING, logger="chat.channels.consumers"):
                await sender.send_json_to({"type": "save_message", "message": "hi"})
                await gate.held()
                await sender.disconnect()  # returns though the follow-up is held
            assert any(
                "Follow-up still running" in r.getMessage() for r in caplog.records
            )
            gate.open()

    async def test_followup_that_raises_base_exception_is_retrieved(
        self, maya, room, caplog
    ):
        sender = make_communicator(room.id, maya)
        await sender.connect()
        problems = []
        asyncio.get_running_loop().set_exception_handler(
            lambda loop, context: problems.append(context)
        )
        with mock.patch(
            "chat.channels.consumers.presence.room_counts_for_users",
            side_effect=Boom(),
        ):
            with caplog.at_level(logging.WARNING, logger="chat.channels.consumers"):
                await sender.send_json_to({"type": "save_message", "message": "hi"})
                await sender.receive_json_from(timeout=WAIT)
                for _ in range(100):
                    if any(
                        "Follow-up failed" in r.getMessage() for r in caplog.records
                    ):
                        break
                    await asyncio.sleep(0.05)
        gc.collect()
        assert any("Follow-up failed" in r.getMessage() for r in caplog.records)
        assert problems == []
        await sender.disconnect()

    async def test_a_failed_send_still_schedules_the_followup(self, maya, arjun, room):
        inbox = make_inbox(arjun)
        await inbox.connect()
        await inbox.receive_json_from()
        sender = make_communicator(room.id, maya)
        await sender.connect()

        real = ChatConsumer.send_item

        async def failing(self, kind, value):
            if kind in ("json", "room"):
                raise RuntimeError("send failed")
            return await real(self, kind, value)

        with mock.patch.object(ChatConsumer, "send_item", failing):
            await sender.send_json_to({"type": "save_message", "message": "hi"})
            frame = await inbox.receive_json_from(timeout=WAIT)
        assert (frame["type"], frame["unread"]) == ("room_activity", 1)
        await sender.disconnect()
        await inbox.disconnect()

    async def test_member_removed_before_the_followup_gets_nothing(
        self, maya, arjun, lee, group
    ):
        removed = make_inbox(arjun)
        kept = make_inbox(lee)
        for inbox in (removed, kept):
            await inbox.connect()
        await removed.receive_json_from()
        await kept.receive_json_from()
        sender = make_communicator(group.id, maya)
        await sender.connect()
        real = presence.mark_read

        def remove_then_mark(*args, **kwargs):
            # Runs first in the follow-up: the member goes after the save.
            Membership.objects.filter(room=group, user=arjun).delete()
            return real(*args, **kwargs)

        with mock.patch(
            "chat.channels.consumers.presence.mark_read", side_effect=remove_then_mark
        ):
            await sender.send_json_to(
                {"type": "save_message", "message": "hello @arjun @lee"}
            )
            frame = await kept.receive_json_from(timeout=WAIT)
        assert frame["type"] == "room_activity"
        # Nothing for the removed member: no activity, no mention notice.
        types = []
        while not await removed.receive_nothing(timeout=0.5):
            types.append((await removed.receive_json_from())["type"])
        assert not {"room_activity", "notify"} & set(types)
        await sender.disconnect()
        await removed.disconnect()
        await kept.disconnect()


@pytest.mark.django_db(transaction=True)
class TestMarkReadMonotonic:
    async def test_an_older_marker_never_moves_the_read_time_back(self, maya, room):
        from datetime import timedelta

        from django.utils import timezone

        from chat.models import ReadState

        def run():
            now = timezone.now()
            presence.mark_read(maya, room, now)
            presence.mark_read(maya, room, now - timedelta(minutes=5))
            kept = ReadState.objects.get(user=maya, room=room).last_read_at
            presence.mark_read(maya, room, now + timedelta(minutes=1))
            moved = ReadState.objects.get(user=maya, room=room).last_read_at
            return now, kept, moved

        now, kept, moved = await database_sync_to_async(run)()
        assert kept == now
        assert moved == now + timedelta(minutes=1)

    async def test_an_older_marker_sends_no_room_read(self, maya, arjun, room):
        from django.utils import timezone

        def run():
            message = Message.objects.create(room=room, user=arjun, content="x")
            message.visible_for.add(maya, arjun)
            presence.mark_read(maya, room, timezone.now(), notify=False)
            with mock.patch("chat.presence.realtime.send_to_inbox") as sent:
                presence.mark_read(maya, room, message.created_at, notify=True)
            return sent.call_count

        assert await database_sync_to_async(run)() == 0


@pytest.mark.django_db(transaction=True)
class TestInboxSendConcurrency:
    async def test_group_sends_stay_within_the_limit_and_none_are_dropped(self):
        from chat import realtime

        active = peak = 0
        sent = []

        class Layer:
            async def group_send(self, group, event):
                nonlocal active, peak
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0)
                active -= 1
                sent.append(group)

        events = [(pk, {"type": "inbox.x"}) for pk in range(150)]
        failed = await realtime.asend_to_inboxes(events, layer=Layer())
        assert failed == 0
        assert len(sent) == 150
        assert peak <= realtime.INBOX_SEND_CONCURRENCY

    async def test_the_limit_is_shared_by_concurrent_calls(self):
        """Many sockets closing at once each call asend_to_inboxes: the
        limit holds across the calls, not just within one."""
        from chat import realtime

        active = peak = 0
        sent = []

        class Layer:
            async def group_send(self, group, event):
                nonlocal active, peak
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0.001)
                active -= 1
                sent.append(group)

        layer = Layer()
        calls = [
            realtime.asend_to_inboxes(
                [(pk, {"type": "inbox.x"}) for pk in range(5)], layer=layer
            )
            for _ in range(60)
        ]
        assert sum(await asyncio.gather(*calls)) == 0
        assert len(sent) == 300
        assert peak <= realtime.INBOX_SEND_CONCURRENCY


@pytest.mark.django_db(transaction=True)
class TestRevokeDuringConnect:
    async def test_removed_between_group_join_and_check_is_refused(
        self, maya, arjun, room
    ):
        original = ChatConsumer.is_member

        def removed_first(self):
            Membership.objects.filter(room=room, user=arjun).delete()
            return original(self)

        socket = make_communicator(room.id, arjun)
        with mock.patch.object(ChatConsumer, "is_member", removed_first):
            await socket.connect()
        frame = await socket.receive_json_from()
        assert (frame["type"], frame["code"]) == ("error", 403)
        assert (await socket.receive_output())["code"] == 4403
        # The group was left again: a later room event doesn't reach it.
        from chat.realtime import send_to_room

        await database_sync_to_async(send_to_room)(
            room.id, {"type": "chat_response", "data": {"type": "typing"}}
        )
        assert await socket.receive_nothing(timeout=0.3)
        await socket.disconnect()

    async def test_session_revoked_while_connecting_closes_the_socket(self, maya, room):
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        from chat.realtime import send_to_room  # noqa: F401

        original = ChatConsumer.get_room

        def revoked_meanwhile(room_id):
            # The user's group is joined before the room is loaded.
            async_to_sync(get_channel_layer().group_send)(
                user_group(maya.pk), {"type": "session.revoked"}
            )
            return original(room_id)

        socket = make_communicator(room.id, maya)
        with mock.patch.object(
            ChatConsumer, "get_room", staticmethod(revoked_meanwhile)
        ):
            connected, _ = await socket.connect()
        assert connected
        assert (await socket.receive_output())["code"] == 4001
        await socket.disconnect()

    async def test_membership_revoked_event_closes_only_that_user(
        self, maya, arjun, room
    ):
        from chat.realtime import send_to_room

        mine = make_communicator(room.id, maya)
        theirs = make_communicator(room.id, arjun)
        await mine.connect()
        await theirs.connect()
        await database_sync_to_async(send_to_room)(
            room.id, {"type": "membership.revoked", "user_id": arjun.pk}
        )
        frame = await theirs.receive_json_from()
        assert (frame["type"], frame["code"]) == ("error", 403)
        assert (await theirs.receive_output())["code"] == 4403
        assert await mine.receive_nothing(timeout=0.3)
        await mine.disconnect()
        await theirs.disconnect()


@pytest.mark.django_db(transaction=True)
class TestAfterCommitOrder:
    async def test_clear_room_frames_keep_their_order(self, maya, arjun, room):
        def seed():
            for text in ("a", "b"):
                message = Message.objects.create(room=room, user=maya, content=text)
                message.visible_for.add(maya, arjun)

        await database_sync_to_async(seed)()
        socket = make_communicator(room.id, maya)
        await socket.connect()
        await socket.send_json_to({"type": "clear_room", "delete_mine": True})
        first = await socket.receive_json_from()
        second = await socket.receive_json_from()
        assert (first["type"], len(first["ids"])) == ("messages_deleted", 2)
        assert (second["type"], second["cleared"]) == ("clear_room", True)
        await socket.disconnect()

    async def test_messages_arrive_in_the_order_sent(self, maya, arjun, room):
        sender = make_communicator(room.id, maya)
        other = make_communicator(room.id, arjun)
        inbox = make_inbox(arjun)
        await sender.connect()
        await other.connect()
        await inbox.connect()
        await inbox.receive_json_from()
        for i in range(5):
            await sender.send_json_to({"type": "save_message", "message": f"m{i}"})
        got = [(await other.receive_json_from())["message"] for _ in range(5)]
        assert got == [f"m{i}" for i in range(5)]
        unread = []
        while not await inbox.receive_nothing(timeout=0.3):
            frame = await inbox.receive_json_from()
            if frame["type"] == "room_activity":
                unread.append(frame["unread"])
        # Counts are worked out when each follow-up runs, so they may already
        # include later messages; they never go down and end at 5.
        assert len(unread) == 5
        assert unread == sorted(unread)
        assert unread[-1] == 5
        await sender.disconnect()
        await other.disconnect()
        await inbox.disconnect()


@pytest.mark.django_db(transaction=True)
class TestMarkReadAfterSaveFails:
    async def test_locked_database_keeps_the_socket_and_the_message(
        self, maya, arjun, room, caplog
    ):
        sender = make_communicator(room.id, maya)
        other = make_communicator(room.id, arjun)
        inbox = make_inbox(arjun)
        await sender.connect()
        await other.connect()
        await inbox.connect()
        await inbox.receive_json_from()
        with mock.patch(
            "chat.channels.consumers.presence.mark_read",
            side_effect=OperationalError("database is locked"),
        ):
            with caplog.at_level(logging.WARNING, logger="chat.channels.consumers"):
                await sender.send_json_to({"type": "save_message", "message": "hi"})
                assert (await sender.receive_json_from())["message"] == "hi"
                assert (await other.receive_json_from())["message"] == "hi"
                frame = await inbox.receive_json_from()
                assert (frame["type"], frame["unread"]) == ("room_activity", 1)
                await sender.disconnect()
        [record] = [r for r in caplog.records if "read" in r.getMessage()]
        assert str(room.id) in record.getMessage()
        assert "locked" not in record.getMessage()
        # Nothing was lost: the message is saved, and the socket pair still works.
        assert await database_sync_to_async(Message.objects.filter(room=room).count)()
        await other.send_json_to({"type": "save_message", "message": "again"})
        assert (await other.receive_json_from())["message"] == "again"
        await other.disconnect()
        await inbox.disconnect()

    async def test_failed_follow_up_is_logged_and_socket_stays_open(
        self, maya, arjun, room, caplog
    ):
        sender = make_communicator(room.id, maya)
        await sender.connect()
        with mock.patch(
            "chat.channels.consumers.presence.room_counts_for_users",
            side_effect=RuntimeError("boom"),
        ):
            with caplog.at_level(logging.WARNING, logger="chat.channels.consumers"):
                await sender.send_json_to({"type": "save_message", "message": "hi"})
                assert (await sender.receive_json_from())["message"] == "hi"
                await asyncio.sleep(0.2)
        assert any(str(room.id) in r.getMessage() for r in caplog.records)
        assert "boom" not in caplog.text
        await sender.send_json_to({"type": "save_message", "message": "next"})
        assert (await sender.receive_json_from())["message"] == "next"
        await sender.disconnect()


@pytest.mark.django_db(transaction=True)
class TestInboxPresenceBatch:
    async def test_presence_reaches_every_contact(self, maya, arjun, lee, group):
        watchers = [make_inbox(arjun), make_inbox(lee)]
        for watcher in watchers:
            await watcher.connect()
            await watcher.receive_json_from()
        mine = make_inbox(maya)
        await mine.connect()
        snapshot = await mine.receive_json_from()
        assert snapshot["type"] == "presence_snapshot"
        assert snapshot["online"] == ["arjun", "lee"]
        mine_online = {"type": "presence", "user": "maya", "online": True}
        for watcher in watchers:
            assert await self.until(watcher, mine_online)
        await mine.disconnect()
        for watcher in watchers:
            assert await self.until(
                watcher, {"type": "presence", "user": "maya", "online": False}
            )
            await watcher.disconnect()

    @staticmethod
    async def until(socket, wanted):
        """True once `wanted` arrives (the watchers also hear of each other)."""
        while not await socket.receive_nothing(timeout=0.5):
            if await socket.receive_json_from() == wanted:
                return True
        return False

    async def test_ping_answers_with_a_snapshot(self, maya, group):
        calls = []
        real = presence.touch_connection

        def counted(*args):
            calls.append(1)
            return real(*args)

        mine = make_inbox(maya)
        with mock.patch("chat.channels.consumers.presence.touch_connection", counted):
            await mine.connect()
            await mine.receive_json_from()
            await mine.send_json_to({"type": "ping"})
            frame = await mine.receive_json_from()
        assert frame["type"] == "presence_snapshot"
        assert calls == [1]
        await mine.disconnect()

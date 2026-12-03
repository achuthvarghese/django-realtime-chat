"""Browser notifications (P10d): who is notified, what the frame says, rate
limits, reactions, edits, and the socket path end to end."""

from contextlib import contextmanager

import pytest
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model

from account.models import Preference
from chat import notifications
from chat.models import Membership, Message
from chat.test_mute import mute
from chat.tests import (  # noqa: F401 (fixtures)
    arjun,
    fresh_react_limits,
    group,
    lee,
    make_communicator,
    make_inbox,
    maya,
    room,
)

User = get_user_model()


@contextmanager
def inbox_sends(record=None):
    """Patch the batched inbox send in chat.notifications; yields a mock
    called once per (user pk, event), in order."""
    from unittest import mock

    sent = mock.Mock(side_effect=record)

    def fan_out(events, layer=None):
        for pk, event in events:
            sent(pk, event)
        return 0

    with mock.patch("chat.notifications.realtime.send_to_inboxes", fan_out):
        yield sent


def say(room, user, text, reply_to=None, visible=None):
    """A message saved as the consumer would, minus the sockets."""
    message = Message.objects.create(
        content=text, room=room, user=user, reply_to=reply_to
    )
    message.visible_for.add(*(visible if visible is not None else room.members.all()))
    return message


def build(room, message, mentioned=(), reply_to_author=None):
    memberships = list(Membership.objects.filter(room=room).select_related("user"))
    return dict(
        notifications.for_new_message(
            room, message, memberships, list(mentioned), reply_to_author
        )
    )


def prefs(user, **values):
    Preference.objects.update_or_create(user=user, defaults=values)


@pytest.fixture
def named(maya, arjun, lee):
    User.objects.filter(pk=maya.pk).update(first_name="Maya", last_name="Patel")
    maya.refresh_from_db()
    return maya


@pytest.mark.django_db
class TestDirect:
    def test_other_member_notified_with_text(self, named, arjun, room):
        message = say(room, named, "Lunch   at\n1?")
        result = build(room, message)
        assert list(result) == [arjun.pk]
        assert result[arjun.pk] == {
            "type": "notify",
            "kind": "direct",
            "room": str(room.id),
            "message": str(message.id),
            "tag": f"room:{room.id}",
            "title": "Maya Patel",
            "body": "Lunch at 1?",
            "url": f"/chat/?room={room.id}",
        }

    def test_never_the_author(self, maya, arjun, room):
        assert maya.pk not in build(room, say(room, maya, "hi"))

    def test_muted_direct_never_notifies(self, maya, arjun, room):
        mute(room, arjun)
        message = say(room, maya, "@arjun hi")
        assert build(room, message, mentioned=[arjun]) == {}

    def test_setting_off(self, maya, arjun, room):
        prefs(arjun, notify_direct=False)
        assert build(room, say(room, maya, "hi")) == {}

    def test_mentions_setting_doesnt_matter_in_direct(self, maya, arjun, room):
        prefs(arjun, notify_mentions=False)
        result = build(room, say(room, maya, "@arjun hi"), mentioned=[arjun])
        assert result[arjun.pk]["kind"] == "direct"

    def test_show_text_off(self, maya, arjun, room):
        prefs(arjun, notify_show_text=False)
        result = build(room, say(room, maya, "secret plans"))
        assert result[arjun.pk]["body"] == "Sent a message"
        assert "secret" not in str(result)


@pytest.mark.django_db
class TestGroup:
    def test_plain_message_notifies_nobody(self, maya, arjun, lee, group):
        assert build(group, say(group, maya, "hello all")) == {}

    def test_mention(self, named, arjun, lee, group):
        result = build(group, say(group, named, "@arjun look"), mentioned=[arjun])
        assert list(result) == [arjun.pk]
        assert result[arjun.pk]["kind"] == "mention"
        assert result[arjun.pk]["title"] == "Maya Patel mentioned you in Design team"
        assert result[arjun.pk]["body"] == "@arjun look"
        assert result[arjun.pk]["tag"] == f"room:{group.id}"

    def test_reply(self, maya, arjun, lee, group):
        original = say(group, lee, "q")
        result = build(
            group, say(group, maya, "a", reply_to=original), reply_to_author=lee.pk
        )
        assert {pk: p["kind"] for pk, p in result.items()} == {lee.pk: "reply"}

    def test_reply_title(self, named, arjun, lee, group):
        original = say(group, lee, "q")
        message = say(group, named, "a", reply_to=original)
        result = build(group, message, reply_to_author=lee.pk)
        assert result[lee.pk]["title"] == "Maya Patel replied to you in Design team"

    def test_mention_wins_over_reply(self, maya, arjun, lee, group):
        original = say(group, lee, "q")
        message = say(group, maya, "@lee a", reply_to=original)
        result = build(group, message, mentioned=[lee], reply_to_author=lee.pk)
        assert result[lee.pk]["kind"] == "mention"

    def test_mention_off_still_notifies_as_reply(self, maya, arjun, lee, group):
        prefs(lee, notify_mentions=False)
        original = say(group, lee, "q")
        message = say(group, maya, "@lee a", reply_to=original)
        result = build(group, message, mentioned=[lee], reply_to_author=lee.pk)
        assert result[lee.pk]["kind"] == "reply"
        prefs(lee, notify_replies=False)
        assert build(group, message, mentioned=[lee], reply_to_author=lee.pk) == {}

    @pytest.mark.parametrize(
        "setting,kind",
        [("notify_mentions", "mention"), ("notify_replies", "reply")],
    )
    def test_each_setting_off(self, maya, arjun, lee, group, setting, kind):
        prefs(lee, **{setting: False})
        original = say(group, lee, "q")
        if kind == "mention":
            message = say(group, maya, "@lee")
            assert build(group, message, mentioned=[lee]) == {}
        else:
            message = say(group, maya, "a", reply_to=original)
            assert build(group, message, reply_to_author=lee.pk) == {}

    def test_other_settings_dont_block(self, maya, arjun, lee, group):
        prefs(lee, notify_direct=False, notify_replies=False, notify_reactions=False)
        assert lee.pk in build(group, say(group, maya, "@lee"), mentioned=[lee])

    def test_muted_group_still_notifies_mentions_and_replies(
        self, maya, arjun, lee, group
    ):
        mute(group, lee)
        mute(group, arjun)
        original = say(group, lee, "q")
        assert lee.pk in build(group, say(group, maya, "@lee"), mentioned=[lee])
        message = say(group, maya, "a", reply_to=original)
        assert lee.pk in build(group, message, reply_to_author=lee.pk)
        assert build(group, say(group, maya, "plain")) == {}

    def test_own_reply_and_self_mention_dont_notify(self, maya, arjun, lee, group):
        original = say(group, maya, "q")
        message = say(group, maya, "@maya again", reply_to=original)
        assert build(group, message, mentioned=[maya], reply_to_author=maya.pk) == {}

    def test_removed_member_gets_nothing(self, maya, arjun, lee, group):
        original = say(group, lee, "q")
        Membership.objects.filter(room=group, user=lee).delete()
        message = say(group, maya, "@lee a", reply_to=original)
        assert build(group, message, mentioned=[lee], reply_to_author=lee.pk) == {}

    def test_show_text_off_generic_bodies(self, maya, arjun, lee, group):
        prefs(lee, notify_show_text=False)
        prefs(arjun, notify_show_text=False)
        original = say(group, lee, "q")
        message = say(group, maya, "@arjun secret", reply_to=original)
        result = build(group, message, mentioned=[arjun], reply_to_author=lee.pk)
        assert result[arjun.pk]["body"] == "Mentioned you"
        assert result[lee.pk]["body"] == "Replied to you"
        assert "secret" not in str(result)

    def test_settings_query_only_when_candidates(
        self, maya, arjun, lee, group, django_assert_num_queries
    ):
        memberships = list(Membership.objects.filter(room=group).select_related("user"))
        message = say(group, maya, "plain")
        with django_assert_num_queries(0):
            assert (
                notifications.for_new_message(group, message, memberships, [], None)
                == []
            )
        with django_assert_num_queries(1):
            notifications.for_new_message(
                group, message, memberships, [arjun, lee], None
            )


@pytest.mark.django_db(transaction=True)
class TestReplyVisibility:
    """The consumer passes reply_to_author only when they can still see the
    original: cleared history, joined later, removed."""

    async def reply_notifies(self, group, sender, original):
        inbox = make_inbox(original.user)
        await inbox.connect()
        await inbox.receive_json_from()  # presence snapshot
        socket = make_communicator(group.id, sender)
        await socket.connect()
        await socket.send_json_to(
            {"type": "save_message", "message": "re", "reply_to": str(original.id)}
        )
        await socket.receive_json_from()
        kinds = []
        while not await inbox.receive_nothing(timeout=0.2):
            frame = await inbox.receive_json_from()
            if frame["type"] == "notify":
                kinds.append(frame["kind"])
        await socket.disconnect()
        await inbox.disconnect()
        return kinds

    async def test_visible_original_notifies(self, maya, arjun, lee, group):
        original = await database_sync_to_async(say)(group, lee, "q")
        assert await self.reply_notifies(group, maya, original) == ["reply"]

    async def test_cleared_original_doesnt(self, maya, arjun, lee, group):
        original = await database_sync_to_async(say)(
            group, lee, "q", visible=[maya, arjun]
        )
        assert await self.reply_notifies(group, maya, original) == []


@pytest.mark.django_db
class TestExcerpt:
    def test_short_text_kept(self):
        assert notifications.excerpt("  a \n\t b ") == "a b"

    def test_cut_at_100_code_points(self):
        text = "é" * 99 + "😀" + "tail"
        cut = notifications.excerpt(text)
        assert cut == "é" * 99 + "😀…"
        assert len(cut) == 101
        assert notifications.excerpt("x" * 100) == "x" * 100

    def test_long_message_body(self, maya, arjun, room):
        result = build(room, say(room, maya, "word " * 50))
        assert result[arjun.pk]["body"].endswith("…")
        assert len(result[arjun.pk]["body"]) <= 101


@pytest.mark.django_db
class TestReactions:
    def message(self, room, author, text="my message"):
        return say(room, author, text)

    def test_author_notified(self, named, arjun, room):
        message = self.message(room, arjun)
        [(pk, payload)] = notifications.for_reaction(message, named, "thumbs_up")
        assert pk == arjun.pk
        assert payload == {
            "type": "notify",
            "kind": "reaction",
            "room": str(room.id),
            "message": str(message.id),
            "tag": f"reaction:{message.id}",
            "title": "Maya Patel",
            "body": "Reacted \N{THUMBS UP SIGN}: my message",
            "url": f"/chat/?room={room.id}",
        }

    def test_group_title(self, named, arjun, lee, group):
        message = self.message(group, arjun)
        [(_pk, payload)] = notifications.for_reaction(message, named, "party")
        assert payload["title"] == "Maya Patel in Design team"

    def test_own_reaction(self, maya, room):
        assert notifications.for_reaction(self.message(room, maya), maya, "sad") == []

    def test_author_not_member(self, maya, arjun, lee, group):
        message = self.message(group, lee)
        Membership.objects.filter(room=group, user=lee).delete()
        assert notifications.for_reaction(message, maya, "sad") == []

    def test_author_cant_see(self, maya, arjun, lee, group):
        message = say(group, lee, "q", visible=[maya, arjun])
        assert notifications.for_reaction(message, maya, "sad") == []

    def test_muted(self, maya, arjun, room):
        message = self.message(room, arjun)
        mute(room, arjun)
        assert notifications.for_reaction(message, maya, "sad") == []

    def test_setting_off(self, maya, arjun, room):
        prefs(arjun, notify_reactions=False)
        assert notifications.for_reaction(self.message(room, arjun), maya, "sad") == []

    def test_show_text_off(self, maya, arjun, room):
        prefs(arjun, notify_show_text=False)
        message = self.message(room, arjun, "secret")
        [(_pk, payload)] = notifications.for_reaction(message, maya, "thumbs_up")
        assert payload["body"] == "Reacted \N{THUMBS UP SIGN} to your message"
        assert "secret" not in str(payload)


@pytest.mark.django_db
class TestReactionHook:
    """set_reaction queues a notification only when a reaction is added."""

    def test_add_notifies_remove_doesnt(
        self, maya, arjun, room, django_capture_on_commit_callbacks
    ):
        from unittest import mock

        from chat.reactions import set_reaction

        message = say(room, arjun, "q")
        with inbox_sends() as sent:
            with django_capture_on_commit_callbacks(execute=True):
                set_reaction(maya, room, str(message.id), "heart", True)
            assert [c.args[0] for c in sent.call_args_list] == [arjun.pk]
            sent.reset_mock()
            with django_capture_on_commit_callbacks(execute=True):
                set_reaction(maya, room, str(message.id), "heart", True)  # no-op
                set_reaction(maya, room, str(message.id), "heart", False)
            assert sent.call_args_list == []


@pytest.mark.django_db
class TestReactionQueries:
    def test_set_reaction_passes_room_and_audience(
        self, maya, arjun, lee, group, django_capture_on_commit_callbacks
    ):
        from unittest import mock

        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from chat.reactions import set_reaction

        message = say(group, arjun, "q")
        with inbox_sends() as sent:
            with CaptureQueriesContext(connection) as ctx:
                with django_capture_on_commit_callbacks(execute=True):
                    set_reaction(maya, group, str(message.id), "heart", True)
        assert sent.call_count == 1
        real = [
            q["sql"]
            for q in ctx.captured_queries
            if not q["sql"].startswith(("SAVEPOINT", "RELEASE"))
        ]
        # 6 to react and broadcast, then mute and settings for the author
        # (membership and visibility come from the audience already loaded).
        assert len(real) == 8

    def test_with_audience(self, maya, arjun, lee, group, django_assert_num_queries):
        message = say(group, arjun, "q")
        with django_assert_num_queries(2):
            result = notifications.for_reaction(
                message, maya, "sad", room=group, audience=[maya.pk, arjun.pk]
            )
        assert [pk for pk, _ in result] == [arjun.pk]
        with django_assert_num_queries(0):
            assert (
                notifications.for_reaction(
                    message, maya, "sad", room=group, audience=[maya.pk]
                )
                == []
            )
        mute(group, arjun)
        assert (
            notifications.for_reaction(
                message, maya, "sad", room=group, audience=[arjun.pk]
            )
            == []
        )


@pytest.mark.django_db
class TestReactionToggleLoop:
    def test_loop_notifies_once_and_another_dm_still_gets_through(
        self, maya, arjun, lee, room, django_capture_on_commit_callbacks
    ):
        from unittest import mock

        from chat.models import Room
        from chat.reactions import set_reaction

        message = say(room, arjun, "q")
        dm = Room.objects.create(name="arjun-lee", type=Room.RoomTypes.PRIVATE)
        dm.members.add(arjun, lee)
        with inbox_sends() as sent:
            with django_capture_on_commit_callbacks(execute=True):
                for _ in range(8):
                    set_reaction(maya, room, str(message.id), "heart", True)
                    set_reaction(maya, room, str(message.id), "heart", False)
            assert [c.args[0] for c in sent.call_args_list] == [arjun.pk]
            # Another person's direct message still reaches arjun.
            notifications.send(build(dm, say(dm, lee, "hi")).items(), lee.pk)
        assert [c.args[0] for c in sent.call_args_list] == [arjun.pk, arjun.pk]
        assert sent.call_args_list[1].args[1]["data"]["kind"] == "direct"


def make_users_pks(count):
    from chat.tests import make_users

    return [u.pk for u in make_users("s", count)]


@pytest.mark.django_db
class TestRateLimit:
    def test_eleventh_is_dropped(self, maya, arjun):
        from unittest import mock

        payload = {"kind": "direct", "room": "r"}
        senders = make_users_pks(11)
        with inbox_sends() as sent:
            for sender in senders:
                notifications.send([(arjun.pk, payload)], sender)
            notifications.send([(maya.pk, payload)], senders[0])
        assert [c.args[0] for c in sent.call_args_list] == [arjun.pk] * 10 + [maya.pk]

    def test_one_sender_cant_use_up_the_budget(self, maya, arjun, lee):
        """One sender's 10 DMs, then a second sender still notifies."""
        from unittest import mock

        payload = {"kind": "direct", "room": "r"}
        with inbox_sends() as sent:
            for _ in range(10):
                notifications.send([(arjun.pk, payload)], maya.pk)
            notifications.send([(arjun.pk, payload)], lee.pk)
        silent = [c.args[1]["data"]["silent"] for c in sent.call_args_list]
        # Past the per-sender cap the frames still go, silently; the second
        # sender still alerts.
        assert silent == [False] * 3 + [True] * 7 + [False]

    def test_fourth_dm_is_silent_and_nid_unique(self, maya, arjun):
        from unittest import mock

        payload = {"kind": "direct", "room": "r", "body": "x"}
        with inbox_sends() as sent:
            for _ in range(4):
                notifications.send([(arjun.pk, payload)], maya.pk)
        frames = [c.args[1]["data"] for c in sent.call_args_list]
        assert [f["silent"] for f in frames] == [False, False, False, True]
        assert frames[3]["body"] == "x"
        nids = [f["nid"] for f in frames]
        assert len(set(nids)) == 4
        assert all(len(n) == 32 and int(n, 16) >= 0 for n in nids)
        assert "nid" not in payload  # the caller's payload isn't changed

    def test_silent_frames_dont_use_the_shared_budget(self, maya, arjun):
        from unittest import mock

        payload = {"kind": "direct", "room": "r"}
        senders = make_users_pks(9)
        with inbox_sends() as sent:
            for _ in range(20):  # 3 alerts, 17 silent
                notifications.send([(arjun.pk, payload)], maya.pk)
            for sender in senders:  # 7 more alerts fit the 10; 2 dropped
                notifications.send([(arjun.pk, payload)], sender)
        frames = [c.args[1]["data"] for c in sent.call_args_list]
        assert sum(not f["silent"] for f in frames) == 10
        assert sum(f["silent"] for f in frames) == 17

    def test_over_the_shared_cap_is_dropped_not_silent(self, maya, arjun):
        from unittest import mock

        payload = {"kind": "direct", "room": "r"}
        senders = make_users_pks(11)
        with inbox_sends() as sent:
            for sender in senders:
                notifications.send([(arjun.pk, payload)], sender)
        assert sent.call_count == 10

    def test_refused_per_sender_doesnt_count_overall(self, maya, arjun):
        from django.core.cache import cache

        payload = {"kind": "direct", "room": "r"}
        from unittest import mock

        with inbox_sends():
            for _ in range(10):
                notifications.send([(arjun.pk, payload)], maya.pk)
        assert len(cache.get(f"notify:{arjun.pk}")) == notifications.SENDER_LIMIT

    def test_window_is_a_minute(self):
        from core import ratelimit

        assert all(ratelimit.hit("notify:x", 10, 60, now=0.0) for _ in range(10))
        assert not ratelimit.hit("notify:x", 10, 60, now=59.9)
        assert ratelimit.hit("notify:x", 10, 60, now=60.0)

    def test_failed_send_is_logged_and_skipped(self, maya, arjun, caplog):
        from unittest import mock

        from chat.realtime import inbox_group

        payload = {"kind": "direct", "room": "r"}
        calls = []

        async def flaky(group, event):
            calls.append(group)
            if group == inbox_group(maya.pk):
                raise RuntimeError("down")

        layer = mock.Mock(group_send=flaky)
        with mock.patch("chat.realtime.get_channel_layer", return_value=layer):
            notifications.send([(maya.pk, payload), (arjun.pk, payload)], 0)
        assert calls == [inbox_group(maya.pk), inbox_group(arjun.pk)]
        assert "Couldn't send inbox.notify to user" in caplog.text


async def notify_frames(inbox):
    frames = []
    while not await inbox.receive_nothing(timeout=0.2):
        frame = await inbox.receive_json_from()
        if frame["type"] == "notify":
            frames.append(frame)
    return frames


@pytest.mark.django_db(transaction=True)
class TestSocketPath:
    async def test_message_and_edit(self, maya, arjun, lee, group):
        inbox = make_inbox(arjun)
        await inbox.connect()
        await inbox.receive_json_from()
        socket = make_communicator(group.id, maya)
        await socket.connect()
        await socket.send_json_to({"type": "save_message", "message": "plain"})
        saved = await socket.receive_json_from()
        assert await notify_frames(inbox) == []
        # Mentions added by an edit never notify.
        await socket.send_json_to(
            {"type": "edit_message", "id": saved["id"], "message": "@arjun now"}
        )
        await socket.receive_json_from()
        assert await notify_frames(inbox) == []
        await socket.send_json_to({"type": "save_message", "message": "@arjun hi"})
        await socket.receive_json_from()
        [frame] = await notify_frames(inbox)
        assert frame["kind"] == "mention" and frame["body"] == "@arjun hi"
        await socket.disconnect()
        await inbox.disconnect()

    async def test_sender_gets_none(self, maya, arjun, room):
        inbox = make_inbox(maya)
        await inbox.connect()
        await inbox.receive_json_from()
        socket = make_communicator(room.id, maya)
        await socket.connect()
        await socket.send_json_to({"type": "save_message", "message": "@maya me"})
        await socket.receive_json_from()
        assert await notify_frames(inbox) == []
        await socket.disconnect()
        await inbox.disconnect()

    async def test_rate_limited_but_counts_update(self, maya, arjun, room):
        inbox = make_inbox(arjun)
        await inbox.connect()
        await inbox.receive_json_from()
        socket = make_communicator(room.id, maya)
        await socket.connect()
        for i in range(12):
            await socket.send_json_to({"type": "save_message", "message": f"m{i}"})
            await socket.receive_json_from()
        activity, notified = [], []
        while not await inbox.receive_nothing(timeout=0.3):
            frame = await inbox.receive_json_from()
            if frame["type"] == "room_activity":
                activity.append(frame["unread"])
            elif frame["type"] == "notify":
                notified.append((frame["body"], frame["silent"]))
        assert activity[-1] == 12
        # One sender alerts a person at most SENDER_LIMIT times a minute;
        # later messages still update the notification, silently.
        assert notified == [(f"m{i}", i >= 3) for i in range(12)]
        await socket.disconnect()
        await inbox.disconnect()


@pytest.mark.django_db
class TestSaveMessageQueryBudget:
    """handle_save_message costs the same however many members there are:
    no query per recipient for mute or settings."""

    def run(self, room, sender, text):
        from unittest import mock

        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from chat.channels.consumers import ChatConsumer

        consumer = ChatConsumer()
        consumer.user = sender
        consumer.room = room
        consumer.room_group_name = "g"
        consumer.out = []
        sent = []
        with CaptureQueriesContext(connection) as ctx:
            with self.on_commit(execute=True):
                consumer.handle_save_message({"message": text})
                for kind, value in consumer.out:
                    if kind == "then":  # the second sync call of the save
                        for kind, events in value():
                            assert kind == "inboxes"
                            sent += [
                                pk
                                for pk, event in events
                                if event["type"] == "inbox.notify"
                            ]
        return len(ctx.captured_queries), sent

    def test_flat_with_members(
        self, maya, arjun, lee, group, django_capture_on_commit_callbacks
    ):
        from django.core.cache import cache

        from chat import presence
        from chat.tests import make_users

        self.on_commit = django_capture_on_commit_callbacks
        presence.mark_read(maya, group)  # an update both times, not an insert
        mute(group, arjun)
        small, sent = self.run(group, maya, "@arjun @lee hi")
        assert sorted(sent) == sorted([arjun.pk, lee.pk])
        extra = make_users("p", 30)
        group.members.add(*extra)
        for user in extra[::2]:
            mute(group, user)
            prefs(user, notify_mentions=False)
        cache.clear()
        text = "@arjun @lee " + " ".join(f"@{u.username}" for u in extra)
        big, sent = self.run(group, maya, text)
        assert len(sent) == 2 + 15
        # Mention rows are one bulk insert; settings one query for all.
        assert big == small

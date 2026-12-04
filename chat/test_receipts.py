"""Read receipts and the privacy switches (phase C4): the receipt under your
newest message, the `seen` frame, reciprocity, and hidden online status."""

from datetime import timedelta
from unittest import mock

import pytest
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from account.models import Preference
from chat import presence, receipts
from chat.models import Connection, Membership, Message, ReadState
from chat.services import MAX_GROUP_MEMBERS, create_group_room
from chat.tests import (  # noqa: F401 (fixtures)
    arjun,
    group,
    lee,
    make_communicator,
    make_inbox,
    maya,
    next_frame_of_type,
    room,
)

User = get_user_model()
BASE = timezone.now() - timedelta(hours=2)


def at(minutes):
    return BASE + timedelta(minutes=minutes)


def say(room, user, minutes, kind=Message.Kinds.TEXT, visible=None, deleted=False):
    message = Message.objects.create(
        room=room, user=user, content=f"m{minutes}", kind=kind
    )
    Message.objects.filter(pk=message.pk).update(
        created_at=at(minutes), deleted_at=at(minutes) if deleted else None
    )
    message.visible_for.add(*(visible if visible is not None else room.members.all()))
    message.refresh_from_db()
    return message


def read(user, room, minutes):
    ReadState.objects.update_or_create(
        user=user, room=room, defaults={"last_read_at": at(minutes)}
    )


def hide(user, **fields):
    Preference.objects.update_or_create(user=user, defaults=fields)


def usernames(receipt):
    return [r["username"] for r in receipt["seen_by"]]


@pytest.fixture
def room_sends():
    """Every send_to_room call as (room id, event)."""
    calls = []
    with mock.patch(
        "chat.realtime.send_to_room",
        side_effect=lambda room_id, event: calls.append((room_id, event)),
    ):
        yield calls


@pytest.mark.django_db
class TestReceiptFor:
    def test_none_without_an_own_message(self, maya, arjun, room):
        say(room, arjun, 1)
        assert receipts.receipt_for(maya, room) is None

    def test_direct_unseen_then_seen(self, maya, arjun, room):
        message = say(room, maya, 1)
        assert receipts.receipt_for(maya, room) == {
            "message": str(message.id),
            "seen_by": [],
            "everyone": False,
        }
        read(arjun, room, 1)
        receipt = receipts.receipt_for(maya, room)
        assert usernames(receipt) == ["arjun"]
        assert receipt["seen_by"][0]["read_at"] == at(1).isoformat()
        assert receipt["everyone"] is True

    def test_read_before_the_message_is_not_seen(self, maya, arjun, room):
        say(room, maya, 5)
        read(arjun, room, 4)
        assert usernames(receipts.receipt_for(maya, room)) == []

    def test_only_the_newest_message_and_new_one_resets(self, maya, arjun, room):
        say(room, maya, 1)
        read(arjun, room, 2)
        newest = say(room, maya, 3)
        receipt = receipts.receipt_for(maya, room)
        assert receipt["message"] == str(newest.id)
        assert receipt["seen_by"] == []

    def test_deleted_and_system_messages_are_skipped(self, maya, arjun, room):
        kept = say(room, maya, 1)
        say(room, maya, 2, deleted=True)
        say(room, maya, 3, kind=Message.Kinds.SYSTEM)
        assert receipts.receipt_for(maya, room)["message"] == str(kept.id)

    def test_action_messages_count(self, maya, arjun, room):
        action = say(room, maya, 1, kind=Message.Kinds.ACTION)
        assert receipts.receipt_for(maya, room)["message"] == str(action.id)

    def test_viewer_who_hides_gets_none(self, maya, arjun, room):
        say(room, maya, 1)
        read(arjun, room, 1)
        hide(maya, read_receipts=False)
        assert receipts.receipt_for(maya, room) is None

    def test_reader_who_hides_is_never_counted(self, maya, arjun, room):
        say(room, maya, 1)
        read(arjun, room, 1)
        hide(arjun, read_receipts=False)
        receipt = receipts.receipt_for(maya, room)
        assert receipt["seen_by"] == []
        assert receipt["everyone"] is False

    def test_missing_preference_row_means_shared(self, maya, arjun, room):
        say(room, maya, 1)
        read(arjun, room, 1)
        assert not Preference.objects.exists()
        assert usernames(receipts.receipt_for(maya, room)) == ["arjun"]

    def test_other_privacy_switch_does_not_matter(self, maya, arjun, room):
        say(room, maya, 1)
        read(arjun, room, 1)
        hide(arjun, show_online=False)
        assert usernames(receipts.receipt_for(maya, room)) == ["arjun"]

    def test_not_a_member_gets_none(self, maya, arjun, room):
        stranger = User.objects.create_user("eve", password="pw")
        assert receipts.receipt_for(stranger, room) is None

    def test_removed_members_are_not_counted(self, maya, arjun, lee, group):
        say(group, maya, 1)
        read(arjun, group, 5)
        read(lee, group, 5)
        Membership.objects.filter(room=group, user=lee).delete()
        assert usernames(receipts.receipt_for(maya, group)) == ["arjun"]

    def test_late_joiner_who_cannot_see_it_is_not_a_reader(
        self, maya, arjun, lee, group
    ):
        message = say(group, maya, 1, visible=[maya, arjun])
        read(arjun, group, 5)
        read(lee, group, 5)  # in the room, but the message isn't visible to lee
        receipt = receipts.receipt_for(maya, group)
        assert receipt["message"] == str(message.id)
        assert usernames(receipt) == ["arjun"]
        # lee can't see it, so he doesn't hold back "everyone" either.
        assert receipt["everyone"] is True

    def test_cleared_history_is_not_a_reader(self, maya, arjun, lee, group):
        message = say(group, maya, 1)
        read(arjun, group, 5)
        read(lee, group, 5)
        lee.visible_for.remove(message)  # lee cleared the history
        assert usernames(receipts.receipt_for(maya, group)) == ["arjun"]

    def test_group_everyone_needs_every_visible_member(self, maya, arjun, lee, group):
        say(group, maya, 1)
        read(arjun, group, 1)
        receipt = receipts.receipt_for(maya, group)
        assert usernames(receipt) == ["arjun"] and receipt["everyone"] is False
        read(lee, group, 1)
        receipt = receipts.receipt_for(maya, group)
        assert sorted(usernames(receipt)) == ["arjun", "lee"]
        assert receipt["everyone"] is True

    def test_everyone_never_with_a_member_who_hides(self, maya, arjun, lee, group):
        say(group, maya, 1)
        read(arjun, group, 1)
        read(lee, group, 1)
        hide(lee, read_receipts=False)
        receipt = receipts.receipt_for(maya, group)
        assert usernames(receipt) == ["arjun"]
        assert receipt["everyone"] is False

    def test_everyone_with_nobody_else_is_false(self, maya, arjun, group):
        Membership.objects.filter(room=group).exclude(user=maya).delete()
        say(group, maya, 1)
        assert receipts.receipt_for(maya, group)["everyone"] is False

    def test_json_serialisable(self, maya, arjun, room):
        import json

        say(room, maya, 1)
        read(arjun, room, 1)
        json.dumps(receipts.receipt_for(maya, room))


def seen_events(room_sends):
    return [
        (event["visible_to"], event["data"])
        for _room, event in room_sends
        if event.get("data", {}).get("type") == "seen"
    ]


@pytest.mark.django_db
class TestSeenFrames:
    def test_author_gets_a_seen_frame_after_commit(
        self, maya, arjun, room, room_sends, django_capture_on_commit_callbacks
    ):
        message = say(room, maya, 1)
        with django_capture_on_commit_callbacks(execute=False) as callbacks:
            presence.mark_read(arjun, room, at(2))
            assert seen_events(room_sends) == []  # nothing before commit
        for callback in callbacks:
            callback()
        [(visible_to, frame)] = seen_events(room_sends)
        assert visible_to == [maya.pk]  # authors only
        assert frame == {
            "type": "seen",
            "user": "arjun",
            "name": "arjun",
            "read_at": at(2).isoformat(),
            "message": str(message.id),
            "everyone": True,
        }

    def test_name_is_the_display_name(self, maya, arjun, lee, room_sends, group):
        say(group, maya, 1)
        with mock.patch("chat.realtime.transaction.on_commit", lambda f: f()):
            presence.mark_read(lee, group, at(2))
        [(_, frame)] = seen_events(room_sends)
        assert (frame["user"], frame["name"], frame["everyone"]) == (
            "lee",
            "Lee",
            False,
        )

    def run(self, reader, room, when, callbacks):
        with callbacks(execute=True):
            presence.mark_read(reader, room, at(when))

    def test_one_frame_per_author_with_their_own_newest_message(
        self, maya, arjun, lee, group, room_sends, django_capture_on_commit_callbacks
    ):
        mine = say(group, maya, 1)
        theirs = say(group, arjun, 2)
        say(group, arjun, 3)
        newest_arjun = Message.objects.filter(room=group, user=arjun).latest(
            "created_at"
        )
        self.run(lee, group, 10, django_capture_on_commit_callbacks)
        events = {tuple(v): f["message"] for v, f in seen_events(room_sends)}
        assert events == {
            (maya.pk,): str(mine.id),
            (arjun.pk,): str(newest_arjun.id),
        }
        assert theirs.id != newest_arjun.id

    def test_nothing_when_the_newest_message_is_still_unread(
        self, maya, arjun, room, room_sends, django_capture_on_commit_callbacks
    ):
        say(room, maya, 1)
        say(room, maya, 9)
        self.run(arjun, room, 5, django_capture_on_commit_callbacks)
        assert seen_events(room_sends) == []

    def test_nothing_when_already_read(
        self, maya, arjun, room, room_sends, django_capture_on_commit_callbacks
    ):
        say(room, maya, 1)
        self.run(arjun, room, 2, django_capture_on_commit_callbacks)
        room_sends.clear()
        self.run(arjun, room, 2, django_capture_on_commit_callbacks)
        self.run(arjun, room, 1, django_capture_on_commit_callbacks)  # late writer
        assert seen_events(room_sends) == []

    def test_a_late_older_marker_never_moves_back_or_notifies(
        self, maya, arjun, room, room_sends, django_capture_on_commit_callbacks
    ):
        say(room, maya, 5)
        self.run(arjun, room, 6, django_capture_on_commit_callbacks)
        room_sends.clear()
        self.run(arjun, room, 3, django_capture_on_commit_callbacks)
        assert ReadState.objects.get(user=arjun).last_read_at == at(6)
        assert seen_events(room_sends) == []

    def test_reader_who_hides_triggers_nothing(
        self, maya, arjun, room, room_sends, django_capture_on_commit_callbacks
    ):
        say(room, maya, 1)
        hide(arjun, read_receipts=False)
        self.run(arjun, room, 2, django_capture_on_commit_callbacks)
        assert seen_events(room_sends) == []
        assert ReadState.objects.get(user=arjun).last_read_at == at(2)  # still read

    def test_author_who_hides_gets_nothing(
        self, maya, arjun, room, room_sends, django_capture_on_commit_callbacks
    ):
        say(room, maya, 1)
        hide(maya, read_receipts=False)
        self.run(arjun, room, 2, django_capture_on_commit_callbacks)
        assert seen_events(room_sends) == []

    def test_hidden_authors_are_skipped_others_still_told(
        self, maya, arjun, lee, group, room_sends, django_capture_on_commit_callbacks
    ):
        say(group, maya, 1)
        say(group, arjun, 2)
        hide(maya, read_receipts=False)
        self.run(lee, group, 10, django_capture_on_commit_callbacks)
        assert [v for v, _f in seen_events(room_sends)] == [[arjun.pk]]

    def test_message_the_reader_cannot_see_does_not_count(
        self, maya, arjun, lee, group, room_sends, django_capture_on_commit_callbacks
    ):
        say(group, maya, 1, visible=[maya, arjun])  # lee joined later
        self.run(lee, group, 10, django_capture_on_commit_callbacks)
        assert seen_events(room_sends) == []

    def test_deleted_messages_are_not_seen(
        self, maya, arjun, room, room_sends, django_capture_on_commit_callbacks
    ):
        say(room, maya, 1, deleted=True)
        self.run(arjun, room, 2, django_capture_on_commit_callbacks)
        assert seen_events(room_sends) == []

    def test_own_messages_do_not_notify_yourself(
        self, maya, room, room_sends, django_capture_on_commit_callbacks
    ):
        say(room, maya, 1)
        self.run(maya, room, 2, django_capture_on_commit_callbacks)
        assert seen_events(room_sends) == []

    def test_removed_author_is_not_notified(
        self, maya, arjun, lee, group, room_sends, django_capture_on_commit_callbacks
    ):
        say(group, maya, 1)
        Membership.objects.filter(room=group, user=maya).delete()
        self.run(lee, group, 10, django_capture_on_commit_callbacks)
        assert seen_events(room_sends) == []

    def test_a_failed_send_is_logged_and_does_not_break_the_read(
        self, maya, arjun, room, caplog, django_capture_on_commit_callbacks
    ):
        say(room, maya, 1)
        with mock.patch("chat.realtime.send_to_room", side_effect=RuntimeError("x")):
            self.run(arjun, room, 2, django_capture_on_commit_callbacks)
        assert ReadState.objects.get(user=arjun).last_read_at == at(2)
        assert "Couldn't send chat_response/seen" in caplog.text
        assert str(room.pk) in caplog.text

    def test_a_failed_lookup_is_logged_and_does_not_break_the_read(
        self, maya, arjun, room, caplog
    ):
        say(room, maya, 1)
        with mock.patch("chat.receipts.seen_frames", side_effect=RuntimeError("x")):
            presence.mark_read(arjun, room, at(2))
        assert ReadState.objects.get(user=arjun).last_read_at == at(2)
        assert "Couldn't send seen" in caplog.text


@pytest.mark.django_db
class TestChatPageReceipt:
    def test_context_has_the_receipt(self, client, maya, arjun, room):
        message = say(room, maya, 1)
        read(arjun, room, 1)
        client.force_login(maya)
        response = client.get(reverse("chat:chat"), {"room": room.id})
        receipt = response.context["receipt"]
        assert receipt["message"] == str(message.id)
        assert usernames(receipt) == ["arjun"]

    def test_none_without_a_room_or_when_hidden(self, client, maya, arjun, room):
        say(room, maya, 1)
        read(arjun, room, 1)
        client.force_login(maya)
        assert client.get(reverse("chat:chat")).context["receipt"] is None
        hide(maya, read_receipts=False)
        response = client.get(reverse("chat:chat"), {"room": room.id})
        assert response.context["receipt"] is None

    def test_opening_the_page_tells_the_author(
        self, client, maya, arjun, room, room_sends, django_capture_on_commit_callbacks
    ):
        say(room, maya, 1)
        client.force_login(arjun)
        with django_capture_on_commit_callbacks(execute=True):
            client.get(reverse("chat:chat"), {"room": room.id})
        [(visible_to, frame)] = seen_events(room_sends)
        assert visible_to == [maya.pk] and frame["user"] == "arjun"


def big_group(maya, count=MAX_GROUP_MEMBERS):
    people = [
        User.objects.create_user(f"p{i}", password="pw", first_name=f"P{i}")
        for i in range(count - 1)
    ]
    return create_group_room(maya, "Everyone", [p.username for p in people]), people


@pytest.mark.django_db
class TestQueryCounts:
    def test_receipt_for_is_flat_at_max_members(self, maya):
        room, people = big_group(maya)
        say(room, maya, 1)
        for person in people[:20]:
            hide(person, show_online=False)  # prefs rows exist for some
        for person in people:
            read(person, room, 2)
        with CaptureQueriesContext(connection) as ctx:
            receipt = receipts.receipt_for(maya, room)
        assert len(ctx.captured_queries) <= 3
        assert len(receipt["seen_by"]) == MAX_GROUP_MEMBERS - 1
        assert receipt["everyone"] is True

    def test_seen_frames_flat_with_a_frame_per_author(self, maya):
        room, people = big_group(maya)
        for i, author in enumerate([maya, *people[:-1]]):
            say(room, author, i + 1)
        reader = people[-1]
        with CaptureQueriesContext(connection) as ctx:
            frames = receipts.seen_frames(reader, room, None, at(100))
        assert len(ctx.captured_queries) <= 4
        assert len(frames) == MAX_GROUP_MEMBERS - 1

    def test_mark_read_total_stays_bounded(self, maya, django_assert_max_num_queries):
        room, people = big_group(maya)
        for i, author in enumerate([maya, *people[:-1]]):
            say(room, author, i + 1)
        # First read of the room (read time, get-or-create), the EXISTS and
        # the four receipt queries; the sends are mocked out. The count does
        # not depend on how many members or authors there are.
        with mock.patch("chat.realtime.send_to_room"):
            with django_assert_max_num_queries(10):
                presence.mark_read(people[-1], room, at(100), notify=True)


@pytest.mark.django_db(transaction=True)
class TestSeenOverSockets:
    async def test_read_frame_reaches_only_the_author(self, maya, arjun, room):
        message = await database_sync_to_async(say)(room, maya, 1)
        author = make_communicator(room.id, maya)
        reader = make_communicator(room.id, arjun)
        await author.connect()
        await reader.connect()
        await reader.send_json_to({"type": "read"})
        frame = await next_frame_of_type(author, "seen")
        assert (frame["user"], frame["message"], frame["everyone"]) == (
            "arjun",
            str(message.id),
            True,
        )
        assert await reader.receive_nothing(timeout=0.3)
        await author.disconnect()
        await reader.disconnect()

    async def test_reader_who_hides_sends_no_frame(self, maya, arjun, room):
        await database_sync_to_async(say)(room, maya, 1)
        await database_sync_to_async(hide)(arjun, read_receipts=False)
        author = make_communicator(room.id, maya)
        reader = make_communicator(room.id, arjun)
        await author.connect()
        await reader.connect()
        await reader.send_json_to({"type": "read"})
        assert await author.receive_nothing(timeout=0.5)
        await author.disconnect()
        await reader.disconnect()

    async def test_sending_a_message_tells_the_author_of_the_one_above(
        self, maya, arjun, room
    ):
        """The save follow-up marks the room read, so it emits `seen` too."""
        await database_sync_to_async(say)(room, maya, 1)
        author = make_communicator(room.id, maya)
        replier = make_communicator(room.id, arjun)
        await author.connect()
        await replier.connect()
        await replier.send_json_to({"type": "save_message", "message": "yo"})
        assert (await next_frame_of_type(author, "save_message"))["message"] == "yo"
        frame = await next_frame_of_type(author, "seen")
        assert frame["user"] == "arjun"
        await author.disconnect()
        await replier.disconnect()

    async def test_a_third_member_never_sees_the_frame(self, maya, arjun, lee, group):
        await database_sync_to_async(say)(group, maya, 1)
        author = make_communicator(group.id, maya)
        bystander = make_communicator(group.id, arjun)
        reader = make_communicator(group.id, lee)
        for socket in (author, bystander, reader):
            await socket.connect()
        await reader.send_json_to({"type": "read"})
        await next_frame_of_type(author, "seen")
        assert await bystander.receive_nothing(timeout=0.4)
        for socket in (author, bystander, reader):
            await socket.disconnect()


def go_online(user):
    Connection.objects.create(
        user=user, channel_name=f"test-{user.pk}", last_seen=timezone.now()
    )


@pytest.mark.django_db
class TestHiddenOnline:
    def test_hidden_user_is_excluded_from_online_usernames(self, maya, arjun, room):
        go_online(arjun)
        contacts = presence.contacts_of(maya)
        assert presence.online_usernames(contacts) == {"arjun"}
        hide(arjun, show_online=False)
        assert presence.online_usernames(contacts) == set()

    def test_missing_row_shows_online(self, maya, arjun, room):
        go_online(arjun)
        assert not Preference.objects.exists()
        assert presence.online_usernames(presence.contacts_of(maya)) == {"arjun"}

    def test_receipts_switch_does_not_hide_presence(self, maya, arjun, room):
        go_online(arjun)
        hide(arjun, read_receipts=False)
        assert presence.online_usernames(presence.contacts_of(maya)) == {"arjun"}

    def test_visibility_change_tells_contacts_and_own_tabs(
        self, maya, arjun, lee, group, django_capture_on_commit_callbacks
    ):
        go_online(maya)
        hide(lee, show_online=False)  # sees nobody, so gets no presence
        hide(maya, show_online=False)
        sent = []
        with mock.patch(
            "chat.presence.realtime.send_to_inboxes",
            side_effect=lambda events, **kw: sent.extend(events),
        ):
            with django_capture_on_commit_callbacks(execute=True):
                presence.visibility_changed(maya)
        assert sorted(pk for pk, _ in sent) == sorted([arjun.pk, maya.pk])
        by_pk = dict(sent)
        assert by_pk[arjun.pk] == {
            "type": "inbox.presence",
            "user": "maya",
            "online": False,
        }
        assert by_pk[maya.pk] == {"type": "inbox.snapshot", "online": []}

    def test_turning_it_on_sends_online_and_a_real_snapshot(
        self, maya, arjun, room, django_capture_on_commit_callbacks
    ):
        go_online(maya)
        go_online(arjun)
        sent = []
        with mock.patch(
            "chat.presence.realtime.send_to_inboxes",
            side_effect=lambda events, **kw: sent.extend(events),
        ):
            with django_capture_on_commit_callbacks(execute=True):
                presence.visibility_changed(maya)
        by_pk = dict(sent)
        assert by_pk[arjun.pk]["online"] is True
        assert by_pk[maya.pk] == {"type": "inbox.snapshot", "online": ["arjun"]}

    def test_offline_user_sends_nothing(
        self, maya, arjun, room, django_capture_on_commit_callbacks
    ):
        with mock.patch("chat.presence.realtime.send_to_inboxes") as send:
            with django_capture_on_commit_callbacks(execute=True):
                presence.visibility_changed(maya)
        send.assert_not_called()

    def test_saving_the_setting_triggers_it_only_when_it_changes(
        self, client, maya, arjun, room
    ):
        client.force_login(maya)
        url = reverse("account:settings_privacy")
        with mock.patch("chat.presence.visibility_changed") as changed:
            client.post(url, {"field": "read_receipts"})
            changed.assert_not_called()
            client.post(url, {"field": "show_online"})  # off
            assert changed.call_count == 1
            client.post(url, {"field": "show_online"})  # still off
            assert changed.call_count == 1
            client.post(url, {"field": "show_online", "show_online": "on"})
            assert changed.call_count == 2

    def test_a_failed_send_is_logged(
        self, maya, arjun, room, caplog, django_capture_on_commit_callbacks
    ):
        go_online(maya)
        with mock.patch(
            "chat.presence.realtime.send_to_inboxes", side_effect=RuntimeError("x")
        ):
            with django_capture_on_commit_callbacks(execute=True):
                presence.visibility_changed(maya)
        assert "Couldn't send presence" in caplog.text

    def test_online_query_count_is_flat_at_max_members(self, maya):
        room, people = big_group(maya)
        for person in people:
            go_online(person)
        for person in people[:25]:
            hide(person, show_online=False)
        with CaptureQueriesContext(connection) as ctx:
            online = presence.online_usernames(presence.contacts_of(maya))
        assert len(ctx.captured_queries) == 1
        assert len(online) == MAX_GROUP_MEMBERS - 1 - 25


@pytest.mark.django_db(transaction=True)
class TestHiddenOnlineSockets:
    async def test_hidden_user_is_offline_to_others_and_sees_nobody(
        self, maya, arjun, room
    ):
        await database_sync_to_async(hide)(arjun, show_online=False)
        maya_inbox = make_inbox(maya)
        await maya_inbox.connect()
        await maya_inbox.receive_json_from()
        arjun_inbox = make_inbox(arjun)
        await arjun_inbox.connect()
        # He sees nobody online (maya is), and nobody hears that he arrived.
        assert await arjun_inbox.receive_json_from() == {
            "type": "presence_snapshot",
            "online": [],
        }
        assert await maya_inbox.receive_nothing(timeout=0.4)
        await maya_inbox.send_json_to({"type": "ping"})
        assert (await maya_inbox.receive_json_from())["online"] == []
        await arjun_inbox.send_json_to({"type": "ping"})
        assert (await arjun_inbox.receive_json_from())["online"] == []
        await arjun_inbox.disconnect()
        assert await maya_inbox.receive_nothing(timeout=0.4)
        await maya_inbox.disconnect()

    async def test_hider_gets_no_presence_for_others(self, maya, arjun, room):
        await database_sync_to_async(hide)(arjun, show_online=False)
        arjun_inbox = make_inbox(arjun)
        await arjun_inbox.connect()
        await arjun_inbox.receive_json_from()
        maya_inbox = make_inbox(maya)
        await maya_inbox.connect()
        assert (await maya_inbox.receive_json_from())["online"] == []
        assert await arjun_inbox.receive_nothing(timeout=0.4)
        await maya_inbox.disconnect()
        assert await arjun_inbox.receive_nothing(timeout=0.4)
        await arjun_inbox.disconnect()

    async def test_saving_the_setting_updates_contacts_and_own_tabs(
        self, client, maya, arjun, room
    ):
        from asgiref.sync import sync_to_async

        maya_inbox = make_inbox(maya)
        arjun_inbox = make_inbox(arjun)
        await maya_inbox.connect()
        await maya_inbox.receive_json_from()
        await arjun_inbox.connect()
        assert (await arjun_inbox.receive_json_from())["online"] == ["maya"]
        assert (await maya_inbox.receive_json_from())["type"] == "presence"

        await sync_to_async(client.force_login)(arjun)
        url = reverse("account:settings_privacy")
        await sync_to_async(client.post)(url, {"field": "show_online"})  # off
        assert await next_frame_of_type(maya_inbox, "presence") == {
            "type": "presence",
            "user": "arjun",
            "online": False,
        }
        assert await next_frame_of_type(arjun_inbox, "presence_snapshot") == {
            "type": "presence_snapshot",
            "online": [],
        }
        await sync_to_async(client.post)(
            url, {"field": "show_online", "show_online": "on"}
        )
        assert (await next_frame_of_type(maya_inbox, "presence"))["online"] is True
        assert (await next_frame_of_type(arjun_inbox, "presence_snapshot"))[
            "online"
        ] == ["maya"]
        await maya_inbox.disconnect()
        await arjun_inbox.disconnect()


@pytest.mark.django_db
class TestLateJoinerHiding:
    def test_late_joiner_hiding_does_not_change_everyone(self, maya, arjun, lee, group):
        message = say(group, maya, 1, visible=[maya, arjun])
        read(arjun, group, 5)
        hide(lee, read_receipts=False)  # joined after: can't see the message
        assert receipts.receipt_for(maya, group)["everyone"] is True
        frames = receipts.seen_frames(arjun, group, None, at(5))
        assert [f["everyone"] for _, f in frames] == [True]
        assert frames[0][1]["message"] == str(message.id)

    def test_eligible_member_hiding_still_blocks_everyone(
        self, maya, arjun, lee, group
    ):
        say(group, maya, 1)
        read(arjun, group, 5)
        read(lee, group, 5)
        hide(lee, read_receipts=False)
        assert receipts.receipt_for(maya, group)["everyone"] is False

    def test_hidden_reader_costs_one_query(self, maya, arjun, room):
        say(room, maya, 1)
        hide(arjun, read_receipts=False)
        with CaptureQueriesContext(connection) as ctx:
            assert receipts.seen_frames(arjun, room, None, at(5)) == []
        assert len(ctx.captured_queries) == 1


@pytest.mark.django_db
class TestReceiptEndpoint:
    def url(self, room):
        return reverse("chat:room_receipt", args=[room.id])

    def test_member_gets_receipt(self, client, maya, arjun, room):
        message = say(room, maya, 1)
        read(arjun, room, 1)
        client.force_login(maya)
        response = client.get(self.url(room))
        assert response.status_code == 200
        assert "no-cache" in response["Cache-Control"]
        receipt = response.json()["receipt"]
        assert receipt["message"] == str(message.id)
        assert usernames(receipt) == ["arjun"]
        assert receipt["everyone"] is True

    def test_no_message_gives_null(self, client, maya, room):
        client.force_login(maya)
        assert client.get(self.url(room)).json() == {"receipt": None}

    def test_non_member_is_refused_like_summary(self, client, maya, room):
        stranger = User.objects.create_user("eve", password="pw")
        client.force_login(stranger)
        summary = client.get(reverse("chat:summary", args=[room.id]))
        assert client.get(self.url(room)).status_code == summary.status_code == 404

    def test_anonymous_redirects(self, client, room):
        assert client.get(self.url(room)).status_code == 302

    def test_post_not_allowed(self, client, maya, room):
        client.force_login(maya)
        assert client.post(self.url(room)).status_code == 405

    def test_hidden_viewer_gets_null(self, client, maya, arjun, room):
        say(room, maya, 1)
        read(arjun, room, 1)
        hide(maya, read_receipts=False)
        client.force_login(maya)
        assert client.get(self.url(room)).json() == {"receipt": None}

    def test_retargets_after_deleting_newest(self, client, maya, arjun, room):
        first = say(room, maya, 1)
        newest = say(room, maya, 3)
        read(arjun, room, 2)
        client.force_login(maya)
        assert client.get(self.url(room)).json()["receipt"]["message"] == str(newest.id)
        Message.objects.filter(pk=newest.pk).update(deleted_at=at(4))
        receipt = client.get(self.url(room)).json()["receipt"]
        assert receipt["message"] == str(first.id)
        assert usernames(receipt) == ["arjun"]

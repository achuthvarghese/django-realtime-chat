"""P11c polish: badges clear in your other tabs (`room_read`), "Added to X"
says who added you (`added_by`), a deleted message's id in `room_refresh`,
and a correct 2FA code clears that account's failures."""

import pytest
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.urls import reverse

from chat import presence
from chat.models import Message, ReadState
from chat.tests import (  # noqa: F401 (fixtures)
    arjun,
    group,
    inbox_sends,
    lee,
    make_communicator,
    make_inbox,
    maya,
    next_frame_of_type,
    room,
)

User = get_user_model()


def say(room, user, text="hi"):
    message = Message.objects.create(room=room, user=user, content=text)
    message.visible_for.add(*room.members.all())
    return message


@pytest.fixture
def presence_sends():
    """Every send_to_inbox call from chat.presence as (user pk, event)."""
    from unittest import mock

    calls = []
    with mock.patch(
        "chat.presence.realtime.send_to_inbox",
        side_effect=lambda pk, event: calls.append((pk, event)),
    ):
        yield calls


@pytest.mark.django_db
class TestRoomRead:
    def test_opening_an_unread_room_tells_your_other_tabs(
        self, client, maya, arjun, room, presence_sends
    ):
        say(room, arjun)
        client.force_login(maya)
        client.get(f"/chat/?room={room.id}")
        [(pk, event)] = presence_sends
        read_at = event.pop("read_at")
        assert (pk, event) == (
            maya.pk,
            {"type": "inbox.room_read", "room": str(room.id)},
        )
        state = ReadState.objects.get(user=maya, room=room)
        assert read_at == state.last_read_at.isoformat()

    def test_nothing_unread_sends_nothing(
        self, client, maya, arjun, room, presence_sends
    ):
        say(room, maya)  # your own messages never count
        client.force_login(maya)
        client.get(f"/chat/?room={room.id}")
        presence_sends.clear()
        client.get(f"/chat/?room={room.id}")  # already read
        assert presence_sends == []

    def test_has_unread_follows_the_read_state(self, maya, arjun, room):
        assert not presence.has_unread(maya, room.pk)
        say(room, arjun)
        assert presence.has_unread(maya, room.pk)
        presence.mark_read(maya, room)
        assert not presence.has_unread(maya, room.pk)

    def test_read_frame_cost_stays_small(
        self, maya, arjun, room, presence_sends, django_assert_max_num_queries
    ):
        presence.mark_read(maya, room)
        say(room, arjun)
        # Old read time, the write, one EXISTS over the newly read range, and
        # the four queries that tell the authors it was seen (chat/receipts.py).
        with django_assert_max_num_queries(7):
            presence.mark_read(maya, room, notify=True)
        assert len(presence_sends) == 1

    def test_a_failed_send_still_marks_read(self, maya, arjun, room, caplog):
        from unittest import mock

        say(room, arjun)
        with mock.patch(
            "chat.presence.realtime.send_to_inbox", side_effect=RuntimeError
        ):
            presence.mark_read(maya, room, notify=True)
        assert not presence.has_unread(maya, room.pk)
        assert "Couldn't send room_read" in caplog.text


@pytest.mark.django_db(transaction=True)
class TestRoomReadFrame:
    async def test_read_frame_reaches_only_your_inboxes(self, maya, arjun, room):
        await database_sync_to_async(say)(room, arjun)
        mine, theirs = make_inbox(maya), make_inbox(arjun)
        for inbox in (mine, theirs):
            await inbox.connect()
            await inbox.receive_json_from()  # presence snapshot
        socket = make_communicator(room.id, maya)
        await socket.connect()
        await socket.send_json_to({"type": "read"})
        frame = await next_frame_of_type(mine, "room_read")
        assert frame.pop("read_at")
        assert frame == {"type": "room_read", "room": str(room.id)}
        while not await theirs.receive_nothing(timeout=0.2):
            assert (await theirs.receive_json_from())["type"] != "room_read"
        for communicator in (socket, mine, theirs):
            await communicator.disconnect()


@pytest.mark.django_db
class TestAddedBy:
    def test_new_group_names_the_creator_for_others_only(
        self, maya, arjun, lee, inbox_sends, django_capture_on_commit_callbacks
    ):
        from chat.services import create_group_room

        with django_capture_on_commit_callbacks(execute=True):
            create_group_room(maya, "Team", ["arjun", "lee"])
        added = {
            pk: e["added_by"] for pk, e in inbox_sends if e["frame"] == "room_added"
        }
        assert added == {maya.pk: None, arjun.pk: "maya", lee.pk: "maya"}

    def test_added_to_a_group(
        self, maya, arjun, lee, inbox_sends, django_capture_on_commit_callbacks
    ):
        from chat.groups import add_members
        from chat.services import create_group_room

        group = create_group_room(maya, "Team", ["arjun"])
        inbox_sends.clear()
        with django_capture_on_commit_callbacks(execute=True):
            add_members(group, arjun, ["lee"])
        [event] = [e for _pk, e in inbox_sends if e.get("frame") == "room_added"]
        assert event["added_by"] == "arjun"

    def test_direct_chat(
        self, maya, arjun, inbox_sends, django_capture_on_commit_callbacks
    ):
        from chat.services import get_or_create_direct_room

        with django_capture_on_commit_callbacks(execute=True):
            get_or_create_direct_room(maya, arjun)
        added = {pk: e["added_by"] for pk, e in inbox_sends}
        assert added == {maya.pk: None, arjun.pk: "maya"}


@pytest.mark.django_db(transaction=True)
async def test_inbox_forwards_added_by(maya, arjun):
    from chat.services import create_group_room

    inbox = make_inbox(arjun)
    await inbox.connect()
    await inbox.receive_json_from()
    await database_sync_to_async(create_group_room)(maya, "Team", ["arjun"])
    frame = await next_frame_of_type(inbox, "room_added")
    assert frame["added_by"] == "maya"
    await inbox.disconnect()


@pytest.mark.django_db
class TestTwoFactorCountersClear:
    """A correct code clears the account's 2FA failures, not the address's."""

    def test_correct_code_clears_account_failures(self, client):
        import pyotp

        from account import totp
        from core import ratelimit

        user = User.objects.create_user("maya", password="s3cure-Passw0rd!")
        device = totp.start_setup(user)
        device.confirmed_at = device.created_at
        device.save()
        secret = totp.device_secret(device)
        client.post(
            reverse("account:login"),
            {"username": "maya", "password": "s3cure-Passw0rd!"},
        )
        verify = reverse("account:login_verify")
        for _ in range(4):
            assert client.post(verify, {"code": "000000"}).status_code == 400
        assert ratelimit.exceeded("2fa:user:maya", 4, 900)
        response = client.post(verify, {"code": pyotp.TOTP(secret).now()})
        assert response.status_code == 302
        assert not ratelimit.exceeded("2fa:user:maya", 1, 900)
        # The per-address count stays.
        assert ratelimit.exceeded("2fa:ip:127.0.0.1", 4, 900)

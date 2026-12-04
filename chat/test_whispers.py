"""Whispers (phase C3): a group message only the sender and the chosen
recipients see. Every test about a leak proves a non-recipient in the same
group gets nothing: no frame, no count, no notification, no row."""

from datetime import timedelta

import pytest
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from chat import presence, receipts, services
from chat.models import Membership, Mention, Message, ReadState
from chat.presenters import (
    message_data,
    reply_data,
    room_summaries_for_users,
    rooms_for,
)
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
from chat.views import history_page

User = get_user_model()

ONLY_GROUPS = "Whispers are for groups"
UNKNOWN = "You can only whisper to people in this chat"
EVERYONE = "Send it as a normal message"
SAME_PEOPLE = "Replies to a whisper go to the same people"


# Helpers


@pytest.fixture
def sam(db):
    return User.objects.create_user("sam", password="pw", first_name="Sam")


@pytest.fixture
def team(maya, arjun, lee, sam):
    """maya (admin), arjun, lee and sam: whispers from maya to arjun leave lee
    and sam out."""
    return create_group_room(maya, "Team", ["arjun", "lee", "sam"])


def whisper(room, sender, recipients, text="psst", reply_to=None, kind="text"):
    """A whisper as the consumer saves it, minus the sockets."""
    message = Message.objects.create(
        content=text,
        room=room,
        user=sender,
        whisper=True,
        reply_to=reply_to,
        kind=kind,
    )
    message.whisper_to.add(*recipients)
    message.visible_for.add(sender, *recipients)
    return message


def normal(room, sender, text="hello"):
    message = Message.objects.create(content=text, room=room, user=sender)
    message.visible_for.add(*room.members.all())
    return message


async def open_room(room, user):
    socket = make_communicator(room.id, user)
    connected, _ = await socket.connect()
    assert connected
    return socket


async def open_inbox(user):
    inbox = make_inbox(user)
    await inbox.connect()
    await inbox.receive_json_from()  # presence snapshot
    return inbox


async def collect(communicator, timeout=0.4):
    """Every frame that arrives until the socket stays quiet."""
    frames = []
    while not await communicator.receive_nothing(timeout=timeout):
        frame = await communicator.receive_json_from()
        if frame["type"] != "presence":  # other tabs coming online
            frames.append(frame)
    return frames


async def send_whisper(sender, names, text="psst", **extra):
    await sender.send_json_to(
        {"type": "save_message", "message": text, "whisper_to": names, **extra}
    )


async def error_for(sender, names, **extra):
    await send_whisper(sender, names, **extra)
    frame = await sender.receive_json_from()
    assert frame["type"] == "error", frame
    assert frame["for"] == "save_message"
    assert frame["code"] == 400
    return frame["message"]


# Sending and validation


@pytest.mark.django_db(transaction=True)
class TestSending:
    async def test_whisper_reaches_sender_and_recipients_only(
        self, maya, arjun, lee, sam, team
    ):
        sender, recipient, other, third = [
            await open_room(team, u) for u in (maya, arjun, lee, sam)
        ]
        await send_whisper(sender, ["arjun"], "psst")
        mine = await sender.receive_json_from()
        theirs = await recipient.receive_json_from()
        for frame in (mine, theirs):
            assert frame["type"] == "save_message"
            assert frame["message"] == "psst"
            assert frame["whisper_to"] == [{"username": "arjun", "name": "arjun"}]
        assert await other.receive_nothing(timeout=0.5)
        assert await third.receive_nothing(timeout=0.1)
        for s in (sender, recipient, other, third):
            await s.disconnect()

    async def test_saved_audience_and_snapshot(self, maya, arjun, lee, sam, team):
        sender = await open_room(team, maya)
        await send_whisper(sender, ["sam", "arjun"])
        frame = await sender.receive_json_from()
        # Ordered by display name ("Sam" has a first name, arjun's name is
        # his username), case-insensitive.
        assert [p["username"] for p in frame["whisper_to"]] == ["arjun", "sam"]

        def check():
            message = Message.objects.get(pk=frame["id"])
            return (
                message.whisper,
                {u.username for u in message.visible_for.all()},
                {u.username for u in message.whisper_to.all()},
            )

        assert await database_sync_to_async(check)() == (
            True,
            {"maya", "arjun", "sam"},
            {"arjun", "sam"},
        )
        await sender.disconnect()

    async def test_names_are_deduped_and_own_name_ignored(self, maya, arjun, lee, team):
        sender = await open_room(team, maya)
        await send_whisper(sender, ["arjun", "arjun", "maya"])
        frame = await sender.receive_json_from()
        assert [p["username"] for p in frame["whisper_to"]] == ["arjun"]
        await sender.disconnect()

    async def test_action_whisper(self, maya, arjun, lee, team):
        sender = await open_room(team, maya)
        await send_whisper(sender, ["arjun"], "waves", kind="action")
        frame = await sender.receive_json_from()
        assert (frame["kind"], frame["whisper_to"][0]["username"]) == (
            "action",
            "arjun",
        )
        await sender.disconnect()

    async def test_normal_message_has_null_whisper_to(self, maya, arjun, lee, team):
        sender = await open_room(team, maya)
        await sender.send_json_to({"type": "save_message", "message": "hi"})
        assert (await sender.receive_json_from())["whisper_to"] is None
        await sender.disconnect()

    @pytest.mark.parametrize("empty", [[], None])
    async def test_empty_whisper_to_is_a_normal_message(
        self, maya, arjun, lee, team, empty
    ):
        sender = await open_room(team, maya)
        other = await open_room(team, lee)
        await send_whisper(sender, empty)
        assert (await sender.receive_json_from())["whisper_to"] is None
        assert (await other.receive_json_from())["whisper_to"] is None
        await sender.disconnect()
        await other.disconnect()

    async def test_direct_chats_refuse(self, maya, arjun, room):
        sender = await open_room(room, maya)
        assert await error_for(sender, ["arjun"]) == ONLY_GROUPS
        assert not await database_sync_to_async(Message.objects.exists)()
        await sender.disconnect()

    @pytest.mark.parametrize(
        "names",
        [
            ["nobody"],  # unknown
            ["maya"],  # only yourself
            ["ARJUN"],  # names are exact
            "arjun",  # not a list
            {"arjun": 1},
            [1],
            [None],
            [["arjun"]],
            ["x" * 151],
            ["arjun"] * 0 + ["u%d" % i for i in range(MAX_GROUP_MEMBERS + 1)],
        ],
    )
    async def test_unknown_names_refused(self, maya, arjun, lee, team, names):
        sender = await open_room(team, maya)
        assert await error_for(sender, names) == UNKNOWN
        assert not await database_sync_to_async(Message.objects.exists)()
        await sender.disconnect()

    async def test_non_member_refused(self, maya, arjun, lee, team):
        outsider = await database_sync_to_async(User.objects.create_user)(
            "zed", password="pw"
        )
        assert outsider.pk
        sender = await open_room(team, maya)
        assert await error_for(sender, ["zed"]) == UNKNOWN
        await sender.disconnect()

    async def test_former_member_refused(self, maya, arjun, lee, team):
        await database_sync_to_async(
            lambda: team.memberships.filter(user=lee).delete()
        )()
        sender = await open_room(team, maya)
        assert await error_for(sender, ["lee"]) == UNKNOWN
        await sender.disconnect()

    async def test_everyone_else_refused(self, maya, arjun, lee, team):
        # A three-person group: arjun + lee is everyone else.
        await database_sync_to_async(
            lambda: team.memberships.filter(user__username="sam").delete()
        )()
        sender = await open_room(team, maya)
        assert await error_for(sender, ["arjun", "lee"]) == EVERYONE
        assert await error_for(sender, ["arjun", "lee", "maya"]) == EVERYONE
        await send_whisper(sender, ["arjun"])
        assert (await sender.receive_json_from())["type"] == "save_message"
        await sender.disconnect()

    async def test_errors_go_only_to_the_sender(self, maya, arjun, lee, team):
        sender = await open_room(team, maya)
        other = await open_room(team, arjun)
        await error_for(sender, ["nobody"])
        assert await other.receive_nothing(timeout=0.3)
        await sender.disconnect()
        await other.disconnect()

    async def test_removed_member_cannot_whisper(self, maya, arjun, lee, team):
        sender = await open_room(team, lee)
        await database_sync_to_async(
            lambda: team.memberships.filter(user=lee).delete()
        )()
        await send_whisper(sender, ["arjun"])
        frame = await sender.receive_json_from()
        assert frame["code"] == 403
        assert not await database_sync_to_async(Message.objects.exists)()

    def test_system_message_cannot_be_a_whisper(self, maya, team):
        with pytest.raises(IntegrityError), transaction.atomic():
            Message.objects.create(
                content="x",
                room=team,
                user=maya,
                kind=Message.Kinds.SYSTEM,
                whisper=True,
            )

    def test_deleting_a_recipient_user_shrinks_the_label(self, maya, arjun, lee, team):
        message = whisper(team, maya, [arjun, lee])
        arjun.delete()
        data = message_data(Message.objects.get(pk=message.pk))
        assert [p["username"] for p in data["whisper_to"]] == ["lee"]


# Replies


@pytest.mark.django_db(transaction=True)
class TestReplies:
    async def reply(self, user, team, original, **extra):
        socket = await open_room(team, user)
        await socket.send_json_to(
            {
                "type": "save_message",
                "message": "re",
                "reply_to": str(original.id),
                **extra,
            }
        )
        return socket

    async def test_reply_to_a_whisper_is_a_whisper_to_the_same_people(
        self, maya, arjun, lee, sam, team
    ):
        original = await database_sync_to_async(whisper)(team, maya, [arjun, lee])
        other = await open_room(team, sam)
        socket = await self.reply(arjun, team, original)
        frame = await socket.receive_json_from()
        # arjun replies: the audience is maya (original sender) and lee.
        assert [p["username"] for p in frame["whisper_to"]] == ["lee", "maya"]
        assert frame["reply_to"]["available"] is True
        assert await other.receive_nothing(timeout=0.4)
        await socket.disconnect()
        await other.disconnect()

    async def test_reply_audience_is_enforced_on_the_saved_message(
        self, maya, arjun, lee, sam, team
    ):
        original = await database_sync_to_async(whisper)(team, maya, [arjun, lee])
        socket = await self.reply(arjun, team, original)
        frame = await socket.receive_json_from()

        def audience():
            message = Message.objects.get(pk=frame["id"])
            return message.whisper, {u.username for u in message.visible_for.all()}

        assert await database_sync_to_async(audience)() == (
            True,
            {"arjun", "maya", "lee"},
        )
        await socket.disconnect()

    async def test_sender_replying_to_own_whisper_keeps_recipients(
        self, maya, arjun, lee, sam, team
    ):
        original = await database_sync_to_async(whisper)(team, maya, [arjun])
        socket = await self.reply(maya, team, original)
        frame = await socket.receive_json_from()
        assert [p["username"] for p in frame["whisper_to"]] == ["arjun"]
        await socket.disconnect()

    async def test_matching_whisper_to_is_accepted(self, maya, arjun, lee, sam, team):
        original = await database_sync_to_async(whisper)(team, maya, [arjun, lee])
        socket = await self.reply(arjun, team, original, whisper_to=["maya", "lee"])
        assert (await socket.receive_json_from())["type"] == "save_message"
        await socket.disconnect()

    @pytest.mark.parametrize("names", [["maya"], ["maya", "lee", "sam"], ["sam"]])
    async def test_other_audience_refused(self, maya, arjun, lee, sam, team, names):
        original = await database_sync_to_async(whisper)(team, maya, [arjun, lee])
        socket = await self.reply(arjun, team, original, whisper_to=names)
        frame = await socket.receive_json_from()
        assert (frame["type"], frame["message"]) == ("error", SAME_PEOPLE)
        assert frame["for"] == "save_message"
        await socket.disconnect()

    async def test_non_recipient_cannot_reply(self, maya, arjun, lee, sam, team):
        original = await database_sync_to_async(whisper)(team, maya, [arjun])
        socket = await self.reply(lee, team, original)
        frame = await socket.receive_json_from()
        assert (frame["type"], frame["message"]) == (
            "error",
            "You can't reply to that message",
        )
        await socket.disconnect()

    async def test_whisper_can_reply_to_a_normal_message(
        self, maya, arjun, lee, sam, team
    ):
        original = await database_sync_to_async(normal)(team, lee, "question")
        socket = await self.reply(maya, team, original, whisper_to=["arjun"])
        frame = await socket.receive_json_from()
        assert frame["reply_to"]["excerpt"] == "question"
        assert [p["username"] for p in frame["whisper_to"]] == ["arjun"]
        await socket.disconnect()

    async def test_reply_when_everyone_else_left(self, maya, arjun, lee, sam, team):
        original = await database_sync_to_async(whisper)(team, maya, [arjun])
        await database_sync_to_async(
            lambda: team.memberships.filter(user__in=[maya]).delete()
        )()
        socket = await self.reply(arjun, team, original)
        frame = await socket.receive_json_from()
        assert frame["type"] == "error"
        await socket.disconnect()

    async def test_reply_quote_is_never_sent_to_non_recipients(
        self, maya, arjun, lee, sam, team
    ):
        original = await database_sync_to_async(whisper)(team, maya, [arjun], "secret")
        bystander = await open_room(team, lee)
        socket = await self.reply(arjun, team, original)
        await socket.receive_json_from()
        assert await bystander.receive_nothing(timeout=0.4)
        await socket.disconnect()
        await bystander.disconnect()

    def test_quote_of_a_whisper_for_non_recipient_is_unavailable(
        self, maya, arjun, lee, sam, team
    ):
        original = whisper(team, maya, [arjun], "secret")
        # A reply row whose audience somehow includes lee still can't quote
        # an original lee cannot see.
        reply = Message.objects.create(
            content="re", room=team, user=arjun, reply_to=original, whisper=True
        )
        reply.visible_for.add(arjun, lee)
        data = reply_data(
            Message.objects.select_related("reply_to__user").get(pk=reply.pk), False
        )
        assert data == {"id": str(original.id), "available": False}
        page, _ = history_page(team, lee)
        assert [m["id"] for m in page] == [str(reply.id)]
        assert page[0]["reply_to"] == {"id": str(original.id), "available": False}
        assert "secret" not in str(page)


# Room frames: edit, delete, react


@pytest.mark.django_db(transaction=True)
class TestRoomFrames:
    async def setup_sockets(self, team, maya, arjun, lee, sam):
        sender = await open_room(team, maya)
        recipient = await open_room(team, arjun)
        other = await open_room(team, lee)
        await send_whisper(sender, ["arjun"], "psst")
        saved = await sender.receive_json_from()
        await recipient.receive_json_from()
        return sender, recipient, other, saved

    async def test_edit_reaches_audience_only(self, maya, arjun, lee, sam, team):
        sender, recipient, other, saved = await self.setup_sockets(
            team, maya, arjun, lee, sam
        )
        await sender.send_json_to(
            {"type": "edit_message", "id": saved["id"], "message": "psst 2"}
        )
        for socket in (sender, recipient):
            frame = await socket.receive_json_from()
            assert (frame["type"], frame["message"]) == ("message_updated", "psst 2")
            assert frame["whisper_to"][0]["username"] == "arjun"
        assert await other.receive_nothing(timeout=0.5)
        for s in (sender, recipient, other):
            await s.disconnect()

    async def test_delete_reaches_audience_only_and_keeps_the_label(
        self, maya, arjun, lee, sam, team
    ):
        sender, recipient, other, saved = await self.setup_sockets(
            team, maya, arjun, lee, sam
        )
        await sender.send_json_to({"type": "delete_message", "id": saved["id"]})
        for socket in (sender, recipient):
            frame = await socket.receive_json_from()
            assert frame["deleted"] is True
            assert frame["message"] == ""
            assert frame["whisper_to"] == [{"username": "arjun", "name": "arjun"}]
        assert await other.receive_nothing(timeout=0.5)
        for s in (sender, recipient, other):
            await s.disconnect()

    async def test_reactions_reach_audience_only(self, maya, arjun, lee, sam, team):
        sender, recipient, other, saved = await self.setup_sockets(
            team, maya, arjun, lee, sam
        )
        await recipient.send_json_to(
            {"type": "react", "id": saved["id"], "emoji": "heart", "on": True}
        )
        for socket in (sender, recipient):
            frame = await socket.receive_json_from()
            assert frame["type"] == "reactions_updated"
        assert await other.receive_nothing(timeout=0.5)
        # The bystander cannot react to or learn about it.
        await other.send_json_to(
            {"type": "react", "id": saved["id"], "emoji": "heart", "on": True}
        )
        frame = await other.receive_json_from()
        assert frame["type"] == "error"
        for s in (sender, recipient, other):
            await s.disconnect()

    async def test_non_recipient_cannot_edit_or_delete(
        self, maya, arjun, lee, sam, team
    ):
        sender, recipient, other, saved = await self.setup_sockets(
            team, maya, arjun, lee, sam
        )
        for frame_type in ("edit_message", "delete_message"):
            await other.send_json_to(
                {"type": frame_type, "id": saved["id"], "message": "x"}
            )
            frame = await other.receive_json_from()
            assert frame["code"] == 403
        # Even the recipient is not the author.
        await recipient.send_json_to({"type": "delete_message", "id": saved["id"]})
        assert (await recipient.receive_json_from())["code"] == 403
        for s in (sender, recipient, other):
            await s.disconnect()

    async def test_edit_mentions_only_audience(self, maya, arjun, lee, sam, team):
        sender, recipient, other, saved = await self.setup_sockets(
            team, maya, arjun, lee, sam
        )
        await sender.send_json_to(
            {
                "type": "edit_message",
                "id": saved["id"],
                "message": "@arjun and @lee",
            }
        )
        frame = await sender.receive_json_from()
        assert [m["user"] for m in frame["mentions"]] == ["arjun"]

        def rows():
            return set(
                Mention.objects.filter(message_id=saved["id"]).values_list(
                    "user__username", flat=True
                )
            )

        assert await database_sync_to_async(rows)() == {"arjun"}
        for s in (sender, recipient, other):
            await s.disconnect()


# Inbox fan-out, counts and notifications


@pytest.mark.django_db(transaction=True)
class TestInbox:
    async def test_inbox_activity_only_for_the_audience(
        self, maya, arjun, lee, sam, team
    ):
        arjun_inbox = await open_inbox(arjun)
        lee_inbox = await open_inbox(lee)
        sam_inbox = await open_inbox(sam)
        sender = await open_room(team, maya)
        await send_whisper(sender, ["arjun"], "psst")
        await sender.receive_json_from()
        frame = await next_frame_of_type(arjun_inbox, "room_activity")
        assert frame["unread"] == 1
        assert frame["message"]["whisper_to"][0]["username"] == "arjun"
        assert frame["message"]["message"] == "psst"
        assert await collect(lee_inbox) == []
        assert await collect(sam_inbox) == []
        for s in (sender, arjun_inbox, lee_inbox, sam_inbox):
            await s.disconnect()

    async def test_mention_and_notification_only_for_the_audience(
        self, maya, arjun, lee, sam, team
    ):
        arjun_inbox = await open_inbox(arjun)
        lee_inbox = await open_inbox(lee)
        sender = await open_room(team, maya)
        await send_whisper(sender, ["arjun"], "@arjun and @lee")
        frame = await sender.receive_json_from()
        assert [m["user"] for m in frame["mentions"]] == ["arjun"]
        frames = await collect(arjun_inbox)
        assert [f["type"] for f in frames] == ["room_activity", "notify"]
        assert frames[0]["mentions"] == 1
        assert frames[0]["for_you"] == "mention"
        # The notification body says it is a whisper; the title is unchanged.
        assert frames[1]["body"] == "Whisper: @arjun and @lee"
        assert frames[1]["title"] == "Maya mentioned you in Team".replace(
            "Maya", "maya"
        )
        assert await collect(lee_inbox) == []

        def lee_state():
            return (
                Mention.objects.filter(user=lee).count(),
                presence.unread_and_mentions(lee, [team.pk])[team.pk],
            )

        assert await database_sync_to_async(lee_state)() == (0, (0, 0))
        for s in (sender, arjun_inbox, lee_inbox):
            await s.disconnect()

    async def test_reply_notification_goes_to_the_original_author_only(
        self, maya, arjun, lee, sam, team
    ):
        original = await database_sync_to_async(whisper)(team, maya, [arjun, lee])
        maya_inbox = await open_inbox(maya)
        sam_inbox = await open_inbox(sam)
        replier = await open_room(team, arjun)
        await replier.send_json_to(
            {"type": "save_message", "message": "ok", "reply_to": str(original.id)}
        )
        await replier.receive_json_from()
        frames = await collect(maya_inbox)
        assert [f["type"] for f in frames] == ["room_activity", "notify"]
        assert frames[0]["for_you"] == "reply"
        assert frames[1]["body"] == "Whisper: ok"
        assert await collect(sam_inbox) == []
        for s in (replier, maya_inbox, sam_inbox):
            await s.disconnect()

    async def test_edit_and_delete_refresh_only_the_audience(
        self, maya, arjun, lee, sam, team
    ):
        arjun_inbox = await open_inbox(arjun)
        lee_inbox = await open_inbox(lee)
        sender = await open_room(team, maya)
        await send_whisper(sender, ["arjun"], "psst")
        saved = await sender.receive_json_from()
        await collect(arjun_inbox)
        await sender.send_json_to(
            {"type": "edit_message", "id": saved["id"], "message": "psst2"}
        )
        await sender.receive_json_from()
        assert [f["type"] for f in await collect(arjun_inbox)] == ["room_refresh"]
        await sender.send_json_to({"type": "delete_message", "id": saved["id"]})
        await sender.receive_json_from()
        frames = await collect(arjun_inbox)
        assert frames[0]["deleted"] == saved["id"]
        assert await collect(lee_inbox) == []
        for s in (sender, arjun_inbox, lee_inbox):
            await s.disconnect()

    async def test_reaction_notification_only_to_the_author(
        self, maya, arjun, lee, sam, team
    ):
        message = await database_sync_to_async(whisper)(team, maya, [arjun, lee])
        maya_inbox = await open_inbox(maya)
        sam_inbox = await open_inbox(sam)
        reactor = await open_room(team, arjun)
        await reactor.send_json_to(
            {"type": "react", "id": str(message.id), "emoji": "heart", "on": True}
        )
        await reactor.receive_json_from()
        frames = await collect(maya_inbox)
        assert [f["type"] for f in frames] == ["notify"]
        assert await collect(sam_inbox) == []
        for s in (reactor, maya_inbox, sam_inbox):
            await s.disconnect()

    def test_counts_only_for_the_audience(self, maya, arjun, lee, sam, team):
        whisper(team, maya, [arjun], "@arjun hi")
        assert presence.unread_and_mentions(arjun, [team.pk])[team.pk][0] == 1
        for bystander in (lee, sam):
            assert presence.unread_and_mentions(bystander, [team.pk])[team.pk] == (0, 0)
            assert presence.room_counts(bystander, team.pk, True) == (0, 0)
        counts = presence.room_counts_for_users(
            team.pk, [arjun.pk, lee.pk, sam.pk], True
        )
        assert counts == {arjun.pk: (1, 0), lee.pk: (0, 0), sam.pk: (0, 0)}

    def test_notification_builder_ignores_non_audience(self, maya, arjun, lee, team):
        from chat import notifications
        from chat.models import Membership

        message = whisper(team, maya, [arjun], "hey @arjun")
        memberships = list(
            Membership.objects.filter(room=team, user__in=[maya, arjun]).select_related(
                "user"
            )
        )
        built = dict(
            notifications.for_new_message(team, message, memberships, [lee], None)
        )
        # Even if a caller passed lee as mentioned, only members of the
        # audience passed in can be notified.
        assert lee.pk not in built


# Reading: history, search, previews, receipts, clearing


@pytest.mark.django_db
class TestReading:
    def test_history_hides_whispers_from_non_recipients(
        self, client, maya, arjun, lee, sam, team
    ):
        normal(team, maya, "open")
        secret = whisper(team, maya, [arjun], "secret")
        expected = {
            maya: ["open", "secret"],
            arjun: ["open", "secret"],
            lee: ["open"],
            sam: ["open"],
        }
        for user, texts in expected.items():
            client.force_login(user)
            page = client.get(reverse("chat:chat") + f"?room={team.id}")
            assert page.status_code == 200
            assert ("secret" in page.content.decode()) == ("secret" in texts)
            history = client.get(reverse("chat:history", args=[team.id])).json()[
                "messages"
            ]
            assert [m["message"] for m in history] == texts
        client.force_login(lee)
        response = client.get(
            reverse("chat:history", args=[team.id]) + f"?before={secret.id}"
        )
        # The whisper's id is not a cursor for someone who can't see it.
        assert response.status_code == 400

    def test_history_shape_and_label(self, maya, arjun, lee, team):
        normal(team, maya, "open")
        whisper(team, maya, [lee, arjun], "secret")
        page, _ = history_page(team, maya)
        assert page[0]["whisper_to"] is None
        assert page[1]["whisper_to"] == [
            {"username": "arjun", "name": "arjun"},
            {"username": "lee", "name": "Lee"},
        ]

    def test_label_survives_a_clear_and_a_leaver(self, maya, arjun, lee, team):
        message = whisper(team, maya, [arjun, lee], "secret")
        services.clear_room_for(arjun, team)
        team.memberships.filter(user=lee).delete()
        assert message.whisper_to.count() == 2
        page, _ = history_page(team, maya)
        assert [p["username"] for p in page[0]["whisper_to"]] == ["arjun", "lee"]

    def test_search_excludes_whispers_for_non_recipients(
        self, client, maya, arjun, lee, sam, team
    ):
        whisper(team, maya, [arjun], "needle one")
        normal(team, maya, "needle two")
        for user, count in ((maya, 2), (arjun, 2), (lee, 1), (sam, 1)):
            client.force_login(user)
            results = client.get(reverse("chat:search"), {"q": "needle"}).json()[
                "results"
            ]
            assert len(results) == count
            assert ("needle one" in str(results)) == (user in (maya, arjun))
        client.force_login(arjun)
        hit = client.get(reverse("chat:search"), {"q": "needle one"}).json()["results"]
        assert hit[0]["whisper_to"] == [{"username": "arjun", "name": "arjun"}]

    def test_room_previews_only_for_the_audience(self, maya, arjun, lee, sam, team):
        normal(team, maya, "open")
        whisper(team, maya, [arjun], "secret")
        for fetch in (
            lambda user: rooms_for(user)[0],
            lambda user: room_summaries_for_users(team.pk, [user])[user.pk],
        ):
            assert fetch(arjun)["last_content"] == "secret"
            assert fetch(arjun)["last_whisper"] is True
            assert fetch(maya)["last_whisper"] is True
            for bystander in (lee, sam):
                row = fetch(bystander)
                assert row["last_content"] == "open"
                assert row["last_whisper"] is False

    def test_summary_for_someone_who_only_sees_older_history(
        self, maya, arjun, lee, sam, team
    ):
        # Beyond the newest COUNT_CAP messages: the second path.
        normal(team, maya, "open")
        for i in range(presence.COUNT_CAP + 2):
            whisper(team, maya, [arjun], f"w{i}")
        row = room_summaries_for_users(team.pk, [lee, arjun])
        assert row[lee.pk]["last_content"] == "open"
        assert row[lee.pk]["last_whisper"] is False
        assert row[arjun.pk]["last_whisper"] is True

    def test_receipts_count_only_the_audience(self, maya, arjun, lee, sam, team):
        now = timezone.now()
        message = whisper(team, maya, [arjun])
        Message.objects.filter(pk=message.pk).update(
            created_at=now - timedelta(minutes=5)
        )
        ReadState.objects.create(user=lee, room=team, last_read_at=now)
        ReadState.objects.create(user=sam, room=team, last_read_at=now)
        receipt = receipts.receipt_for(maya, team)
        assert receipt["seen_by"] == []
        assert receipt["everyone"] is False
        ReadState.objects.create(user=arjun, room=team, last_read_at=now)
        receipt = receipts.receipt_for(maya, team)
        assert [r["username"] for r in receipt["seen_by"]] == ["arjun"]
        # Seen by everyone means everyone in the audience: lee and sam never
        # read it (they cannot) and do not count against it.
        assert receipt["everyone"] is True

    def test_seen_frames_ignore_a_non_recipient_reading(
        self, maya, arjun, lee, sam, team
    ):
        now = timezone.now()
        message = whisper(team, maya, [arjun])
        Message.objects.filter(pk=message.pk).update(
            created_at=now - timedelta(minutes=5)
        )
        ReadState.objects.create(user=arjun, room=team, last_read_at=now)
        assert receipts.seen_frames(lee, team, None, now) == []
        frames = receipts.seen_frames(arjun, team, None, now)
        assert [(pk, f["message"], f["everyone"]) for pk, f in frames] == [
            (maya.pk, str(message.id), True)
        ]

    def test_clearing_history_keeps_the_recipient_snapshot(
        self, maya, arjun, lee, team
    ):
        message = whisper(team, maya, [arjun, lee])
        services.clear_room_for(arjun, team)
        assert not message.visible_for.filter(pk=arjun.pk).exists()
        assert set(message.whisper_to.all()) == {arjun, lee}
        assert not Message.objects.filter(
            room=team, visible_for=arjun, whisper=True
        ).exists()

    def test_delete_mine_only_names_the_audience(self, maya, arjun, lee, sam, team):
        message = whisper(team, maya, [arjun])
        seen = services.delete_own_messages(maya, team)
        assert set(seen) == {maya.pk, arjun.pk}
        assert seen[arjun.pk] == [str(message.id)]
        message.refresh_from_db()
        assert message.deleted_at is not None and message.content == ""
        assert message.whisper is True


@pytest.mark.django_db(transaction=True)
class TestClearing:
    async def test_delete_mine_announced_to_the_audience_only(
        self, maya, arjun, lee, sam, team
    ):
        message = await database_sync_to_async(whisper)(team, maya, [arjun])
        sender = await open_room(team, maya)
        recipient = await open_room(team, arjun)
        other = await open_room(team, lee)
        await sender.send_json_to({"type": "clear_room", "delete_mine": True})
        got = await next_frame_of_type(recipient, "messages_deleted")
        assert got["ids"] == [str(message.id)]
        assert await other.receive_nothing(timeout=0.5)
        for s in (sender, recipient, other):
            await s.disconnect()


# Query counts


@pytest.mark.django_db
class TestQueries:
    def sized(self, maya, arjun, count):
        users = [
            User.objects.create_user(f"u{i}", password="pw")
            for i in range(MAX_GROUP_MEMBERS - 3)
        ]
        room = create_group_room(maya, "Big", ["arjun", *[u.username for u in users]])
        for i in range(count):
            whisper(room, maya, [arjun, *users[: i % 5 + 1]], f"w{i}")
        return room

    def test_history_and_search_query_counts_are_flat(self, maya, arjun, client):
        room = self.sized(maya, arjun, 3)
        with CaptureQueriesContext(connection) as small:
            history_page(room, maya)
        for i in range(30):
            whisper(room, maya, [arjun], f"x{i}")
        with CaptureQueriesContext(connection) as large:
            history_page(room, maya)
        assert len(large) == len(small)

        client.force_login(maya)
        client.get(reverse("chat:search"), {"q": "x"})  # warm up
        with CaptureQueriesContext(connection) as search:
            client.get(reverse("chat:search"), {"q": "x"})
        for i in range(10):
            whisper(room, maya, [arjun], f"x-more{i}")
        with CaptureQueriesContext(connection) as more:
            client.get(reverse("chat:search"), {"q": "x"})
        assert len(more) == len(search)

    def test_summaries_for_a_full_room_stay_flat(self, maya, arjun):
        room = self.sized(maya, arjun, 5)
        users = list(room.members.all())
        with CaptureQueriesContext(connection) as ctx:
            summaries = room_summaries_for_users(room.pk, users)
        assert len(summaries) == MAX_GROUP_MEMBERS - 1
        assert len(ctx) <= 8


SAY_WHO = "Say who to whisper to, like /whisper @name"


@pytest.mark.django_db(transaction=True)
class TestWhisperCommandGuard:
    @pytest.mark.parametrize(
        "text",
        [
            "/whisper @arjun hi",
            "/whisper@arjun hi",
            "  /WHISPER hi",
            "​﻿/Whisper",
            "\n/whisperx",
        ],
    )
    async def test_command_without_recipients_is_refused(
        self, maya, arjun, lee, team, text
    ):
        sender = await open_room(team, maya)
        other = await open_room(team, lee)
        await sender.send_json_to({"type": "save_message", "message": text})
        frame = await sender.receive_json_from()
        assert (frame["type"], frame["message"]) == ("error", SAY_WHO)
        assert frame["for"] == "save_message"
        assert not await database_sync_to_async(Message.objects.exists)()
        assert await other.receive_nothing(timeout=0.3)
        await sender.disconnect()
        await other.disconnect()

    @pytest.mark.parametrize("text", ["hello /whisper", "/whis", "/me waves"])
    async def test_other_text_is_a_normal_message(self, maya, arjun, lee, team, text):
        sender = await open_room(team, maya)
        await sender.send_json_to({"type": "save_message", "message": text})
        assert (await sender.receive_json_from())["type"] == "save_message"
        await sender.disconnect()

    async def test_command_text_with_recipients_is_a_whisper(
        self, maya, arjun, lee, team
    ):
        sender = await open_room(team, maya)
        await send_whisper(sender, ["arjun"], "/whisper is the command")
        assert (await sender.receive_json_from())["whisper_to"] is not None
        await sender.disconnect()


@pytest.mark.django_db(transaction=True)
class TestRejoinAndForeignAudience:
    async def test_readded_recipient_regains_the_whisper_and_replies(
        self, maya, arjun, lee, sam, team
    ):
        original = await database_sync_to_async(whisper)(team, maya, [arjun], "secret")

        def leave_and_rejoin():
            team.memberships.filter(user=arjun).delete()
            Membership.objects.create(room=team, user=arjun)

        await database_sync_to_async(leave_and_rejoin)()
        page, _ = await database_sync_to_async(history_page)(team, arjun)
        assert [m["message"] for m in page] == ["secret"]
        # A later reply to it reaches him again.
        sender = await open_room(team, maya)
        recipient = await open_room(team, arjun)
        await sender.send_json_to(
            {"type": "save_message", "message": "re", "reply_to": str(original.id)}
        )
        frame = await recipient.receive_json_from()
        assert [p["username"] for p in frame["whisper_to"]] == ["arjun"]
        await sender.disconnect()
        await recipient.disconnect()

    async def test_normal_reply_with_foreign_whisper_to_creates_nothing(
        self, maya, arjun, lee, sam, team
    ):
        original = await database_sync_to_async(whisper)(team, maya, [arjun], "secret")
        sender = await open_room(team, arjun)
        await sender.send_json_to(
            {
                "type": "save_message",
                "message": "re",
                "reply_to": str(original.id),
                "whisper_to": ["sam"],
            }
        )
        frame = await sender.receive_json_from()
        assert (frame["type"], frame["message"]) == ("error", SAME_PEOPLE)
        count = await database_sync_to_async(Message.objects.filter(room=team).count)()
        assert count == 1  # only the original
        await sender.disconnect()

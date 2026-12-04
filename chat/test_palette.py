"""Command palette backend (P10e): message search, "action" messages (/me),
"delete my messages for everyone" on clear, and the jump-to-message param."""

import uuid
from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from chat import notifications, services
from chat.models import Membership, Mention, Message, Reaction, Room
from chat.presence import unread_counts
from chat.presenters import rooms_for
from chat.tests import make_communicator
from chat.views import SEARCH_LIMIT, history_page

User = get_user_model()


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def maya(db):
    return User.objects.create_user(
        "maya", password="pw", first_name="Maya", last_name="Rao"
    )


@pytest.fixture
def arjun(db):
    return User.objects.create_user(
        "arjun", password="pw", first_name="Arjun", last_name="Kumar"
    )


@pytest.fixture
def lee(db):
    return User.objects.create_user("lee", password="pw")


@pytest.fixture
def dm(maya, arjun):
    room = Room.objects.create(name="maya-arjun", type=Room.RoomTypes.PRIVATE)
    room.members.add(maya, arjun)
    return room


@pytest.fixture
def team(maya, arjun, lee):
    room = Room.objects.create(name="Team", type=Room.RoomTypes.GROUP)
    room.members.add(maya, arjun, lee)
    return room


def say(
    room,
    user,
    text,
    kind=Message.Kinds.TEXT,
    seen_by=None,
    at=None,
    reply_to=None,
):
    """A message visible to `seen_by` (default: every current member)."""
    message = Message.objects.create(
        content=text, room=room, user=user, kind=kind, reply_to=reply_to
    )
    if at is not None:
        Message.objects.filter(pk=message.pk).update(created_at=at)
        message.refresh_from_db()
    members = list(room.members.all()) if seen_by is None else seen_by
    message.visible_for.add(*members)
    return message


def search(client, q, **extra):
    return client.get(reverse("chat:search"), {"q": q}, **extra)


def ids(response):
    return [r["id"] for r in response.json()["results"]]


@pytest.mark.django_db
class TestSearch:
    def test_requires_login(self, client):
        response = search(client, "hello")
        assert response.status_code == 302
        assert reverse("account:login") in response.url

    def test_get_only(self, client, maya):
        client.force_login(maya)
        assert client.post(reverse("chat:search"), {"q": "hello"}).status_code == 405

    @pytest.mark.parametrize("q", ["", " ", "a", " a ", "  x  "])
    def test_short_queries_return_nothing(self, client, maya, dm, q):
        say(dm, maya, "a x apple")
        client.force_login(maya)
        response = search(client, q)
        assert response.status_code == 200
        assert response.json() == {"results": []}

    def test_missing_query(self, client, maya):
        client.force_login(maya)
        assert client.get(reverse("chat:search")).json() == {"results": []}

    def test_result_shape(self, client, maya, arjun, dm):
        message = say(dm, arjun, "Deploy window is 14:00")
        client.force_login(maya)
        results = search(client, "deploy").json()["results"]
        assert results == [
            {
                "id": str(message.id),
                "room": {
                    "id": str(dm.id),
                    "title": "Arjun Kumar",
                    "initials": "AK",
                    "is_group": False,
                    "color": "",
                },
                "user": "arjun",
                "name": "Arjun Kumar",
                "initials": "AK",
                "kind": "text",
                "whisper_to": None,
                "excerpt": "Deploy window is 14:00",
                "created_at": message.created_at.isoformat(),
                "url": f"/chat/?room={dm.id}&message={message.id}",
            }
        ]

    def test_group_room_title_and_flag(self, client, maya, team):
        say(team, maya, "standup notes")
        client.force_login(maya)
        room = search(client, "standup").json()["results"][0]["room"]
        assert room == {
            "id": str(team.id),
            "title": "Team",
            "initials": "TE",
            "is_group": True,
            "color": "",
        }

    def test_actions_are_found(self, client, maya, dm):
        say(dm, maya, "waves hello", kind=Message.Kinds.ACTION)
        client.force_login(maya)
        assert search(client, "waves").json()["results"][0]["kind"] == "action"

    def test_case_insensitive(self, client, maya, dm):
        say(dm, maya, "Deploy Window")
        client.force_login(maya)
        assert len(search(client, "dEPLOY wIN").json()["results"]) == 1

    def test_other_peoples_rooms_are_not_searched(self, client, maya, arjun, lee):
        elsewhere = Room.objects.create(name="a-l", type=Room.RoomTypes.PRIVATE)
        elsewhere.members.add(arjun, lee)
        say(elsewhere, arjun, "secret deploy plan")
        client.force_login(maya)
        assert search(client, "deploy").json() == {"results": []}

    def test_left_rooms_are_not_searched(self, client, maya, team):
        say(team, maya, "deploy notes")
        Membership.objects.filter(room=team, user=maya).delete()
        client.force_login(maya)
        assert search(client, "deploy").json() == {"results": []}

    def test_cleared_messages_are_hidden(self, client, maya, arjun, dm):
        old = say(dm, arjun, "deploy one")
        new = say(dm, arjun, "deploy two")
        maya.visible_for.remove(old)
        client.force_login(maya)
        assert ids(search(client, "deploy")) == [str(new.id)]

    def test_messages_from_before_joining_are_hidden(self, client, maya, arjun, lee):
        room = Room.objects.create(name="G", type=Room.RoomTypes.GROUP)
        room.members.add(maya, arjun)
        before = say(room, arjun, "deploy before lee")
        Membership.objects.create(room=room, user=lee)
        after = say(room, arjun, "deploy after lee")
        client.force_login(lee)
        assert ids(search(client, "deploy")) == [str(after.id)]
        assert str(before.id) not in ids(search(client, "deploy"))

    def test_deleted_and_system_messages_are_hidden(self, client, maya, dm):
        gone = say(dm, maya, "deploy gone")
        Message.objects.filter(pk=gone.pk).update(deleted_at=timezone.now())
        say(dm, maya, "deploy event", kind=Message.Kinds.SYSTEM)
        shown = say(dm, maya, "deploy shown")
        client.force_login(maya)
        assert ids(search(client, "deploy")) == [str(shown.id)]

    def test_deleted_text_is_never_searchable(self, client, maya, dm):
        # Deleting blanks the text, so nothing is left to match.
        message = say(dm, maya, "needle")
        Message.objects.filter(pk=message.pk).update(deleted_at=timezone.now())
        client.force_login(maya)
        assert search(client, "needle").json() == {"results": []}

    def test_percent_and_underscore_are_literal(self, client, maya, dm):
        pct = say(dm, maya, "100% sure")
        under = say(dm, maya, "snake_case name")
        say(dm, maya, "1000 sure")
        say(dm, maya, "snakeXcase name")
        client.force_login(maya)
        assert ids(search(client, "0% s")) == [str(pct.id)]
        assert ids(search(client, "ke_ca")) == [str(under.id)]
        assert search(client, "%%").json() == {"results": []}
        assert search(client, "__").json() == {"results": []}

    def test_limit_and_order(self, client, maya, dm):
        start = timezone.now() - timedelta(minutes=60)
        made = [
            say(dm, maya, f"deploy {i}", at=start + timedelta(minutes=i))
            for i in range(25)
        ]
        client.force_login(maya)
        found = ids(search(client, "deploy"))
        assert len(found) == 20
        assert found == [str(m.id) for m in reversed(made)][:20]

    def test_equal_times_order_by_id(self, client, maya, dm):
        at = timezone.now()
        made = [say(dm, maya, f"same {i}", at=at) for i in range(4)]
        client.force_login(maya)
        found = ids(search(client, "same"))
        assert found == [str(m.id) for m in sorted(made, key=lambda m: m.id)][::-1]

    def test_long_query_is_truncated_to_100(self, client, maya, dm):
        message = say(dm, maya, "a" * 100)
        client.force_login(maya)
        assert ids(search(client, "a" * 500)) == [str(message.id)]

    def test_excerpt_is_short_and_around_the_match(self, client, maya, dm):
        text = "lorem " * 60 + "NEEDLE here " + "ipsum " * 60
        say(dm, maya, text)
        client.force_login(maya)
        excerpt = search(client, "needle").json()["results"][0]["excerpt"]
        assert len(excerpt) <= 120
        assert "NEEDLE" in excerpt
        assert excerpt.startswith("…") and excerpt.endswith("…")

    def test_excerpt_of_a_match_at_the_start(self):
        text = "needle " + "x " * 200
        excerpt = services.search_excerpt(text, "needle")
        assert excerpt.startswith("needle ")
        assert len(excerpt) == 120
        assert excerpt.endswith("…")

    def test_excerpt_collapses_whitespace(self):
        assert services.search_excerpt("a\n\n  b\tneedle", "needle") == "a b needle"

    def test_rate_limit(self, client, maya, arjun, dm):
        client.force_login(maya)
        for _ in range(SEARCH_LIMIT):
            assert search(client, "deploy").status_code == 200
        response = search(client, "deploy")
        assert response.status_code == 429
        assert response.json() == {"error": "Slow down"}
        # Per user.
        other = type(client)()
        other.force_login(arjun)
        assert search(other, "deploy").status_code == 200

    def test_short_queries_dont_use_the_rate_limit(self, client, maya, dm):
        say(dm, maya, "deploy")
        client.force_login(maya)
        for _ in range(SEARCH_LIMIT + 5):
            assert search(client, "d").json() == {"results": []}
        assert search(client, "deploy").status_code == 200

    def test_excerpt_matches_across_collapsed_whitespace(self):
        text = "word " * 40 + "alpha beta " + "tail " * 40
        assert "alpha beta" in services.search_excerpt(text, "alpha \n  beta")

    def test_query_count_is_flat(self, client, maya, dm):
        client.force_login(maya)
        say(dm, maya, "deploy 0")
        search(client, "warm")
        cache.clear()
        with CaptureQueriesContext(connection) as small:
            search(client, "deploy")
        for i in range(1, 12):
            other = User.objects.create_user(f"u{i}", password="pw")
            room = Room.objects.create(name=f"r{i}", type=Room.RoomTypes.PRIVATE)
            room.members.add(maya, other)
            say(room, other, f"deploy {i}")
        cache.clear()
        with CaptureQueriesContext(connection) as large:
            response = search(client, "deploy")
        assert len(response.json()["results"]) == 12
        assert len(large) == len(small)


@pytest.mark.django_db(transaction=True)
class TestActionMessages:
    def frames(self, room, user, payloads, count=1):
        async def run():
            socket = make_communicator(room.id, user)
            assert (await socket.connect())[0]
            out = []
            for payload in payloads:
                await socket.send_json_to(payload)
                out.append(await socket.receive_json_from(timeout=2))
            await socket.disconnect()
            return out

        return async_to_sync(run)()

    def test_action_is_saved_and_broadcast(self, dm, maya):
        (frame,) = self.frames(
            dm, maya, [{"type": "save_message", "message": "waves", "kind": "action"}]
        )
        assert frame["type"] == "save_message"
        assert frame["kind"] == "action"
        assert frame["message"] == "waves"
        message = Message.objects.get(id=frame["id"])
        assert message.kind == Message.Kinds.ACTION and message.is_action
        assert message.content == "waves"

    def test_kind_text_and_absent_are_text(self, dm, maya):
        first, second = self.frames(
            dm,
            maya,
            [
                {"type": "save_message", "message": "one", "kind": "text"},
                {"type": "save_message", "message": "two"},
            ],
        )
        assert first["kind"] == "text" and second["kind"] == "text"

    @pytest.mark.parametrize(
        "kind", ["system", "ACTION", "", None, 1, True, ["action"], {"a": 1}]
    )
    def test_invalid_kind_is_refused(self, dm, maya, kind):
        (frame,) = self.frames(
            dm, maya, [{"type": "save_message", "message": "x", "kind": kind}]
        )
        assert frame["type"] == "error"
        assert frame["code"] == 400
        assert frame["for"] == "save_message"
        assert frame["message"] == "Invalid message kind"
        assert not Message.objects.filter(room=dm).exists()

    def test_action_cannot_reply(self, dm, maya, arjun):
        original = say(dm, arjun, "hello")
        (frame,) = self.frames(
            dm,
            maya,
            [
                {
                    "type": "save_message",
                    "message": "waves",
                    "kind": "action",
                    "reply_to": str(original.id),
                }
            ],
        )
        assert frame["type"] == "error"
        assert frame["message"] == "/me can't be a reply"
        assert Message.objects.filter(room=dm).count() == 1

    def test_text_can_reply_to_an_action(self, dm, maya, arjun):
        action = say(dm, arjun, "waves", kind=Message.Kinds.ACTION)
        (frame,) = self.frames(
            dm,
            maya,
            [
                {
                    "type": "save_message",
                    "message": "wave back",
                    "reply_to": str(action.id),
                }
            ],
        )
        assert frame["type"] == "save_message"
        assert frame["reply_to"]["id"] == str(action.id)
        assert frame["reply_to"]["excerpt"] == "waves"

    def test_action_can_be_edited_and_deleted(self, dm, maya):
        action = say(dm, maya, "waves", kind=Message.Kinds.ACTION)
        edited, deleted = self.frames(
            dm,
            maya,
            [
                {"type": "edit_message", "id": str(action.id), "message": "bows"},
                {"type": "delete_message", "id": str(action.id)},
            ],
        )
        assert edited["type"] == "message_updated"
        assert edited["kind"] == "action" and edited["message"] == "bows"
        assert edited["edited"] is True
        assert deleted["type"] == "message_updated"
        assert deleted["deleted"] is True and deleted["kind"] == "action"
        action.refresh_from_db()
        assert action.deleted_at is not None and action.content == ""

    def test_action_can_be_reacted_to(self, dm, maya, arjun):
        action = say(dm, arjun, "waves", kind=Message.Kinds.ACTION)
        (frame,) = self.frames(
            dm,
            maya,
            [{"type": "react", "id": str(action.id), "emoji": "heart", "on": True}],
        )
        assert frame["type"] == "reactions_updated"
        assert Reaction.objects.filter(message=action, user=maya).exists()

    def test_action_mentions(self, team, maya, arjun):
        (frame,) = self.frames(
            team,
            maya,
            [{"type": "save_message", "message": "waves at @arjun", "kind": "action"}],
        )
        assert frame["mentions"] == [{"user": "arjun", "name": "Arjun Kumar"}]
        assert list(
            Mention.objects.filter(message_id=frame["id"]).values_list(
                "user__username", flat=True
            )
        ) == ["arjun"]

    def test_action_counts_as_unread_and_mention(self, team, maya, arjun):
        action = say(team, maya, "waves at @arjun", kind=Message.Kinds.ACTION)
        Mention.objects.create(message=action, user=arjun)
        assert unread_counts(arjun, [team.pk]) == {team.pk: 1}
        row = rooms_for(arjun)[0]
        assert row["unread"] == 1 and row["mentions"] == 1
        # Preview data for "* Name text".
        assert row["last_kind"] == "action"
        assert row["last_name"] == "Maya Rao"
        assert row["last_content"] == "waves at @arjun"

    def test_system_events_still_dont_count(self, dm, maya, arjun):
        say(dm, maya, "added", kind=Message.Kinds.SYSTEM)
        assert unread_counts(arjun, [dm.pk]) == {dm.pk: 0}
        assert rooms_for(arjun)[0]["last_kind"] == ""

    def test_history_carries_kind(self, dm, maya):
        say(dm, maya, "waves", kind=Message.Kinds.ACTION)
        page, _more = history_page(dm, maya)
        assert [m["kind"] for m in page] == ["action"]

    def test_notification_body_for_an_action(self, dm, maya, arjun):
        message = say(dm, maya, "waves", kind=Message.Kinds.ACTION)
        memberships = list(dm.memberships.select_related("user"))
        ((pk, payload),) = notifications.for_new_message(
            dm, message, memberships, [], None
        )
        assert pk == arjun.pk
        assert payload["body"] == "* Maya Rao waves"
        assert payload["title"] == "Maya Rao"

    def test_notification_body_for_text_is_unchanged(self, dm, maya, arjun):
        message = say(dm, maya, "hello")
        memberships = list(dm.memberships.select_related("user"))
        ((_pk, payload),) = notifications.for_new_message(
            dm, message, memberships, [], None
        )
        assert payload["body"] == "hello"


@pytest.mark.django_db
class TestActionConstraint:
    def test_an_action_cannot_be_a_reply(self, dm, maya):
        from django.db import IntegrityError

        original = say(dm, maya, "hello")
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Message.objects.create(
                    content="x",
                    room=dm,
                    user=maya,
                    kind=Message.Kinds.ACTION,
                    reply_to=original,
                )


async def next_frame(socket, frame_type, attempts=6):
    for _ in range(attempts):
        frame = await socket.receive_json_from(timeout=2)
        if frame["type"] == frame_type:
            return frame
    raise AssertionError(f"no {frame_type} frame")


@pytest.mark.django_db(transaction=True)
class TestClearAndDeleteMine:
    def setup_history(self, dm, maya, arjun):
        mine = say(dm, maya, "mine visible to both")
        arjun_cleared = say(dm, maya, "mine cleared by arjun", seen_by=[maya])
        maya_cleared = say(dm, maya, "mine cleared by me", seen_by=[arjun])
        action = say(dm, maya, "waves", kind=Message.Kinds.ACTION)
        theirs = say(dm, arjun, "theirs")
        gone = say(dm, maya, "gone already")
        Message.objects.filter(pk=gone.pk).update(deleted_at=timezone.now(), content="")
        react = Reaction.objects.create(message=mine, user=arjun, emoji="heart")
        Mention.objects.create(message=mine, user=arjun)
        return mine, arjun_cleared, maya_cleared, action, theirs, react

    async def test_delete_mine_deletes_for_everyone(self, dm, maya, arjun):
        (
            mine,
            arjun_cleared,
            maya_cleared,
            action,
            theirs,
            _,
        ) = await database_sync_to_async(self.setup_history)(dm, maya, arjun)
        quote = await database_sync_to_async(say)(dm, arjun, "re", reply_to=mine)

        mine_socket = make_communicator(dm.id, maya)
        mine_tab = make_communicator(dm.id, maya)
        other = make_communicator(dm.id, arjun)
        for socket in (mine_socket, mine_tab, other):
            assert (await socket.connect())[0]

        await mine_socket.send_json_to({"type": "clear_room", "delete_mine": True})

        # Every tab of the clearer hears it was cleared.
        for socket in (mine_socket, mine_tab):
            frame = await next_frame(socket, "clear_room")
            assert frame == {"type": "clear_room", "cleared": True, "for": "maya"}
        # The other member learns of exactly the messages they could see.
        deleted = await next_frame(other, "messages_deleted")
        assert sorted(deleted["ids"]) == sorted(
            [str(mine.id), str(maya_cleared.id), str(action.id)]
        )
        # ... and does not get the clear frame.
        assert await other.receive_nothing(timeout=0.3)

        def check():
            for message in (mine, arjun_cleared, maya_cleared, action):
                message.refresh_from_db()
                assert message.deleted_at is not None
                assert message.content == ""
            theirs.refresh_from_db()
            assert theirs.deleted_at is None and theirs.content == "theirs"
            assert not Reaction.objects.filter(message=mine).exists()
            assert not Mention.objects.filter(message=mine).exists()
            assert not Message.visible_for.through.objects.filter(
                user=maya, message__room=dm
            ).exists()
            # Arjun keeps his view; his reply's quote now reads as deleted.
            page, _more = history_page(dm, arjun)
            reply = next(m for m in page if m["id"] == str(quote.id))
            assert reply["reply_to"]["deleted"] is True
            assert "excerpt" not in reply["reply_to"]

        await database_sync_to_async(check)()
        for socket in (mine_socket, mine_tab, other):
            await socket.disconnect()

    async def test_plain_clear_keeps_everyones_messages(self, dm, maya, arjun):
        mine, *_rest = await database_sync_to_async(self.setup_history)(dm, maya, arjun)
        socket = make_communicator(dm.id, maya)
        tab = make_communicator(dm.id, maya)
        other = make_communicator(dm.id, arjun)
        for s in (socket, tab, other):
            assert (await s.connect())[0]
        await socket.send_json_to({"type": "clear_room"})
        for s in (socket, tab):  # fix B1: the other tab hears too
            assert (await next_frame(s, "clear_room"))["cleared"] is True
        assert await other.receive_nothing(timeout=0.3)

        def check():
            mine.refresh_from_db()
            assert mine.deleted_at is None and mine.content
            assert Reaction.objects.filter(message=mine).exists()
            assert Mention.objects.filter(message=mine).exists()

        await database_sync_to_async(check)()
        for s in (socket, tab, other):
            await s.disconnect()

    async def test_delete_mine_false_is_a_plain_clear(self, dm, maya, arjun):
        mine, *_rest = await database_sync_to_async(self.setup_history)(dm, maya, arjun)
        socket = make_communicator(dm.id, maya)
        assert (await socket.connect())[0]
        await socket.send_json_to({"type": "clear_room", "delete_mine": False})
        await next_frame(socket, "clear_room")
        await database_sync_to_async(mine.refresh_from_db)()
        assert mine.deleted_at is None
        await socket.disconnect()

    @pytest.mark.parametrize("value", ["true", 1, None, [], "yes"])
    async def test_delete_mine_must_be_a_boolean(self, dm, maya, arjun, value):
        mine, *_rest = await database_sync_to_async(self.setup_history)(dm, maya, arjun)
        socket = make_communicator(dm.id, maya)
        assert (await socket.connect())[0]
        await socket.send_json_to({"type": "clear_room", "delete_mine": value})
        frame = await socket.receive_json_from(timeout=2)
        assert frame["type"] == "error" and frame["for"] == "clear_room"
        assert frame["message"] == "Invalid value"
        await database_sync_to_async(mine.refresh_from_db)()
        assert mine.deleted_at is None
        assert await database_sync_to_async(
            Message.visible_for.through.objects.filter(
                user=maya, message__room=dm
            ).exists
        )()
        await socket.disconnect()

    async def test_only_current_members_are_told(self, team, maya, arjun, lee):
        def prepare():
            message = say(team, maya, "to everyone")
            # Lee left: his visibility row remains but he is not a member.
            Membership.objects.filter(room=team, user=lee).delete()
            return message

        message = await database_sync_to_async(prepare)()
        socket = make_communicator(team.id, maya)
        member = make_communicator(team.id, arjun)
        for s in (socket, member):
            assert (await s.connect())[0]
        await socket.send_json_to({"type": "clear_room", "delete_mine": True})
        frame = await next_frame(member, "messages_deleted")
        assert frame["ids"] == [str(message.id)]
        await socket.disconnect()
        await member.disconnect()

    async def test_clear_refreshes_room_lists(self, dm, maya, arjun):
        from chat.tests import make_inbox

        await database_sync_to_async(self.setup_history)(dm, maya, arjun)
        inbox = make_inbox(arjun)
        assert (await inbox.connect())[0]
        await inbox.receive_json_from(timeout=2)  # presence snapshot
        socket = make_communicator(dm.id, maya)
        assert (await socket.connect())[0]
        await socket.send_json_to({"type": "clear_room", "delete_mine": True})
        seen = []
        while not await inbox.receive_nothing(timeout=0.3):
            seen.append(await inbox.receive_json_from(timeout=2))
        assert {"type": "room_refresh", "room": str(dm.id)} in seen
        await socket.disconnect()
        await inbox.disconnect()

    async def test_plain_clear_refreshes_the_clearers_other_tabs(self, dm, maya, arjun):
        """P11e: a plain clear (no delete_mine) still tells the clearer's
        inbox sockets to refetch the row, so the badges clear in every tab;
        the other member's list hears nothing."""
        from chat.tests import make_inbox

        await database_sync_to_async(self.setup_history)(dm, maya, arjun)
        mine = make_inbox(maya)
        theirs = make_inbox(arjun)
        for inbox in (mine, theirs):
            assert (await inbox.connect())[0]
            await inbox.receive_json_from(timeout=2)  # presence snapshot
        socket = make_communicator(dm.id, maya)
        assert (await socket.connect())[0]
        await socket.send_json_to({"type": "clear_room"})
        await next_frame(socket, "clear_room")
        seen = []
        while not await mine.receive_nothing(timeout=0.3):
            seen.append(await mine.receive_json_from(timeout=2))
        assert seen.count({"type": "room_refresh", "room": str(dm.id)}) == 1
        others = []
        while not await theirs.receive_nothing(timeout=0.3):
            others.append(await theirs.receive_json_from(timeout=2))
        assert not [f for f in others if f.get("type") == "room_refresh"]
        await socket.disconnect()
        for inbox in (mine, theirs):
            await inbox.disconnect()

    def test_summary_after_clear_has_no_unread(self, dm, maya, arjun, client):
        say(dm, arjun, "one")
        say(dm, arjun, "two @maya")
        services.clear_room_for(maya, dm)
        client.force_login(maya)
        row = client.get(f"/chat/rooms/{dm.id}/summary/").json()
        assert row["unread"] == 0
        assert row.get("mentions", 0) == 0

    def test_ids_are_chunked(self, dm, maya, arjun, monkeypatch):
        monkeypatch.setattr(services, "DELETED_IDS_CHUNK", 2)
        made = [say(dm, maya, f"m{i}") for i in range(5)]

        async def run():
            socket = make_communicator(dm.id, maya)
            other = make_communicator(dm.id, arjun)
            for s in (socket, other):
                assert (await s.connect())[0]
            await socket.send_json_to({"type": "clear_room", "delete_mine": True})
            got = []
            for _ in range(3):
                got.append((await next_frame(other, "messages_deleted"))["ids"])
            await socket.disconnect()
            await other.disconnect()
            return got

        chunks = async_to_sync(run)()
        assert [len(c) for c in chunks] == [2, 2, 1]
        assert sorted(sum(chunks, [])) == sorted(str(m.id) for m in made)

    def test_delete_own_messages_query_count_is_flat(self, team, maya, arjun, lee):
        def run(count):
            for i in range(count):
                message = say(team, maya, f"m{i}")
                Reaction.objects.create(message=message, user=arjun, emoji="heart")
                Mention.objects.create(message=message, user=lee)
            with CaptureQueriesContext(connection) as ctx:
                with transaction.atomic():
                    seen = services.delete_own_messages(maya, team)
                    services.clear_room_for(maya, team)
            assert len(seen[arjun.pk]) == count
            return len(ctx)

        assert run(2) == run(40)

    def test_nothing_to_delete(self, dm, maya):
        with transaction.atomic():
            assert services.delete_own_messages(maya, dm) == {}


@pytest.mark.django_db
class TestJumpParam:
    def test_valid_id_is_passed_on(self, client, maya, dm):
        client.force_login(maya)
        target = uuid.uuid4()
        response = client.get(
            reverse("chat:chat"), {"room": dm.id, "message": str(target)}
        )
        assert response.context["jump_message_id"] == str(target)

    @pytest.mark.parametrize(
        "value", ["", "nope", "<script>", "1234", "../../x", "z" * 36]
    )
    def test_invalid_id_is_dropped(self, client, maya, dm, value):
        client.force_login(maya)
        response = client.get(reverse("chat:chat"), {"room": dm.id, "message": value})
        assert response.status_code == 200
        assert response.context["jump_message_id"] == ""

    def test_no_message_param(self, client, maya, dm):
        client.force_login(maya)
        response = client.get(reverse("chat:chat"), {"room": dm.id})
        assert response.context["jump_message_id"] == ""

    def test_without_a_room_it_is_ignored(self, client, maya):
        client.force_login(maya)
        response = client.get(reverse("chat:chat"), {"message": str(uuid.uuid4())})
        assert response.context["jump_message_id"] == ""

    def test_unavailable_room_still_redirects(self, client, maya):
        client.force_login(maya)
        response = client.get(
            reverse("chat:chat"),
            {"room": str(uuid.uuid4()), "message": str(uuid.uuid4())},
        )
        assert response.status_code == 302
        assert response.url == reverse("chat:chat")

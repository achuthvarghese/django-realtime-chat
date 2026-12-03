"""P11d faster fan-out: counts worked out once per message for every member
(room_counts_for_users), batched inbox sends, batched rate limits and a
bounded room_summaries_for_users."""

import asyncio
from datetime import timedelta
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from chat import notifications, presence
from chat.models import Mention, Message, ReadState, Room
from chat.presenters import room_summaries_for_users, room_summary
from chat.realtime import inbox_group, send_to_inboxes
from chat.tests import (  # noqa: F401 (fixtures)
    arjun,
    group,
    lee,
    make_users,
    maya,
    room,
)
from core import ratelimit

User = get_user_model()


def post(room, user, text="hi", at=None, visible=None, reply_to=None, mention=()):
    message = Message.objects.create(
        room=room, user=user, content=text, reply_to=reply_to
    )
    if at is not None:
        Message.objects.filter(pk=message.pk).update(created_at=at)
        message.refresh_from_db()
    message.visible_for.add(*(visible or room.members.all()))
    for person in mention:
        Mention.objects.create(message=message, user=person)
    return message


def read(user, room, at):
    ReadState.objects.update_or_create(
        user=user, room=room, defaults={"last_read_at": at}
    )


def one_by_one(room, users):
    group = room.type == Room.RoomTypes.GROUP
    return {u.pk: presence.room_counts(u, room.id, group) for u in users}


@pytest.mark.django_db
class TestRoomCountsForUsers:
    def test_matches_room_counts_for_each_person(self, maya, arjun, lee, group):
        """Mentions pair with their own person, replies count only while the
        original is visible, own and deleted messages and hidden ones don't
        count, and the never-read person counts everything."""
        start = timezone.now() - timedelta(hours=1)
        tick = iter(range(1000))

        def at():
            return start + timedelta(seconds=next(tick))

        lees = post(group, lee, "mine", at=at())
        hidden_from_lee = post(group, lee, "gone", at=at(), visible=[maya, arjun])
        read(arjun, group, at())
        post(group, maya, "@lee", at=at(), mention=[lee])
        post(group, maya, "reply", at=at(), reply_to=lees)
        post(group, maya, "reply to hidden", at=at(), reply_to=hidden_from_lee)
        post(group, maya, "only maya and arjun", at=at(), visible=[maya, arjun])
        deleted = post(group, arjun, "deleted", at=at(), mention=[lee])
        Message.objects.filter(pk=deleted.pk).update(deleted_at=timezone.now())
        post(group, arjun, "@maya", at=at(), mention=[maya])
        read(maya, group, at() - timedelta(seconds=3))
        people = [maya, arjun, lee]

        got = presence.room_counts_for_users(group.id, [u.pk for u in people], True)

        assert got == one_by_one(group, people)
        assert got[lee.pk] == (4, 2)  # never read; @lee and the reply

    def test_stops_at_the_cap(self, maya, arjun, lee, group):
        start = timezone.now() - timedelta(hours=1)
        for i in range(presence.COUNT_CAP + 5):
            post(
                group, maya, f"@lee {i}", at=start + timedelta(seconds=i), mention=[lee]
            )
        got = presence.room_counts_for_users(group.id, [arjun.pk, lee.pk], True)
        cap = presence.COUNT_CAP
        assert got == {arjun.pk: (cap, 0), lee.pk: (cap, cap)}

    def test_direct_chats_have_no_mentions(self, maya, arjun, room):
        post(room, maya, "@arjun", mention=[arjun])
        assert presence.room_counts_for_users(room.id, [arjun.pk], False) == {
            arjun.pk: (1, 0)
        }

    def test_one_query_however_many_people_or_messages(self, maya, arjun, group):
        people = make_users("p", 30)
        group.members.add(*people)
        for i in range(150):
            post(group, maya, f"m{i}", mention=people[:2])
        read(arjun, group, timezone.now() - timedelta(days=1))
        with CaptureQueriesContext(connection) as ctx:
            got = presence.room_counts_for_users(
                group.id, [maya.pk, arjun.pk, *(p.pk for p in people)], True
            )
        assert len(ctx.captured_queries) == 1
        assert got[maya.pk] == (0, 0)
        assert got[people[0].pk] == (presence.COUNT_CAP, presence.COUNT_CAP)


@pytest.mark.django_db
class TestRoomSummariesForUsers:
    def test_matches_room_summary_with_cleared_history(self, maya, arjun, lee, group):
        """lee can't see any of the newest messages (cleared history), so
        their last message comes from the fallback query."""
        start = timezone.now() - timedelta(hours=1)
        post(group, arjun, "old one lee sees", at=start)
        for i in range(presence.COUNT_CAP + 3):
            post(
                group,
                maya,
                f"m{i}",
                at=start + timedelta(seconds=i + 1),
                visible=[maya, arjun],
            )
        newcomer = make_users("new", 1)[0]
        group.members.add(newcomer)
        people = [maya, arjun, lee, newcomer]
        got = room_summaries_for_users(group.id, people)
        for person in people:
            assert got[person.pk] == room_summary(person, group.id)
        assert got[lee.pk]["last_content"] == "old one lee sees"
        assert got[newcomer.pk]["last_at"] is None


@pytest.mark.django_db
class TestInboxEventCarriesCounts:
    def test_inbox_handler_runs_no_queries(self, maya, group):
        from chat.channels.consumers import InboxConsumer

        consumer = InboxConsumer()
        consumer.user = maya
        consumer.send = mock.AsyncMock()
        event = {
            "type": "inbox.message",
            "room": str(group.id),
            "group": True,
            "author": 0,
            "mentioned": [maya.pk],
            "reply_to_author": None,
            "data": {"content": "hi"},
            "counts": [3, 1],
        }
        with CaptureQueriesContext(connection) as ctx:
            asyncio.run(consumer.inbox_message(event))
        assert ctx.captured_queries == []
        frame = consumer.send.call_args.kwargs["text_data"]
        assert '"unread": 3' in frame and '"mentions": 1' in frame
        assert '"for_you": "mention"' in frame


class TestSendToInboxes:
    def test_one_hop_order_kept_failures_logged(self, caplog):
        sent = []

        async def group_send(group, event):
            sent.append((group, event["n"]))
            if event["n"] == 1:
                raise RuntimeError("down")

        layer = mock.Mock(group_send=group_send)
        with mock.patch(
            "chat.realtime.async_to_sync",
            wraps=__import__("asgiref.sync", fromlist=["async_to_sync"]).async_to_sync,
        ) as hops:
            failed = send_to_inboxes(
                [
                    (1, {"type": "inbox.x", "n": 0}),
                    (2, {"type": "inbox.x", "n": 1}),
                    (1, {"type": "inbox.x", "n": 2}),
                ],
                layer=layer,
            )
        assert hops.call_count == 1
        assert failed == 1
        assert sent == [(inbox_group(1), 0), (inbox_group(2), 1), (inbox_group(1), 2)]
        assert "Couldn't send inbox.x to user 2" in caplog.text


class TestHitMany:
    def setup_method(self):
        cache.clear()

    def test_same_answers_as_hit_one_by_one(self):
        requests = [
            ("a", 2, 60),
            ("b", 1, 60),
            ("a", 2, 60),
            ("a", 2, 60),
            ("b", 1, 60),
        ]
        assert ratelimit.hit_many(requests, now=0.0) == [True, True, True, False, False]
        # Refused hits weren't counted; the window still slides.
        assert ratelimit.hit("a", 2, 60, now=59.9) is False
        assert ratelimit.hit_many([("a", 2, 60), ("b", 1, 60)], now=60.0) == [
            True,
            True,
        ]

    def test_one_get_many_and_one_set_many(self):
        # (The local-memory cache implements these with get/set; Redis
        # turns each into one round trip.)
        requests = [(f"k{i}", 10, 60) for i in range(50)]
        with mock.patch.object(
            cache, "get_many", wraps=cache.get_many
        ) as get_many, mock.patch.object(
            cache, "set_many", wraps=cache.set_many
        ) as set_many:
            assert all(ratelimit.hit_many(requests))
        assert (get_many.call_count, set_many.call_count) == (1, 1)


@pytest.mark.django_db
class TestNotificationRateLimitsBatched:
    def setup_method(self):
        cache.clear()

    def test_49_recipients_cost_four_cache_calls(self, maya):
        people = make_users("r", 49)
        payload = {"kind": "mention", "room": "r"}
        with mock.patch(
            "chat.notifications.realtime.send_to_inboxes"
        ) as sent, mock.patch.object(
            cache, "get_many", wraps=cache.get_many
        ) as get_many, mock.patch.object(
            cache, "set_many", wraps=cache.set_many
        ) as set_many:
            notifications.send([(p.pk, payload) for p in people], maya.pk)
        assert get_many.call_count + set_many.call_count == 4
        [events] = sent.call_args.args
        assert [pk for pk, _e in events] == [p.pk for p in people]
        assert not any(e["data"]["silent"] for _pk, e in events)


@pytest.mark.django_db
class TestModesKeepOrder:
    def setup_method(self):
        cache.clear()

    def test_repeated_recipient_counts_in_order(self, maya, arjun):
        import time

        now = time.time()
        cache.set(f"notify:{arjun.pk}", [now] * (notifications.NOTIFY_LIMIT - 1), 60)
        modes = notifications._modes([arjun.pk, arjun.pk], maya.pk)
        assert modes == ["alert", None]


@pytest.mark.django_db
@pytest.mark.parametrize("seed", range(12))
def test_counts_and_summaries_match_one_by_one(seed, maya, arjun, lee, group):
    """Random visibility, deletes, mentions, replies, read times and time
    ties: the batched results equal the per-person ones."""
    import random

    rng = random.Random(seed)
    people = [maya, arjun, lee]
    start = timezone.now() - timedelta(hours=1)
    with mock.patch.object(presence, "COUNT_CAP", 6):
        messages = []
        for _ in range(rng.randint(0, 25)):
            visible = [p for p in people if rng.random() < 0.7]
            reply_to = rng.choice(messages) if messages and rng.random() < 0.3 else None
            m = post(
                group,
                rng.choice(people),
                at=start + timedelta(seconds=rng.randint(0, 8)),
                visible=visible or [maya],
                reply_to=reply_to,
                mention=[p for p in people if rng.random() < 0.2],
            )
            if rng.random() < 0.15:
                Message.objects.filter(pk=m.pk).update(deleted_at=timezone.now())
            messages.append(m)
        for p in people:
            if rng.random() < 0.6:
                read(p, group, start + timedelta(seconds=rng.randint(0, 8)))
        got = presence.room_counts_for_users(group.id, [p.pk for p in people], True)
        assert got == one_by_one(group, people)
    summaries = room_summaries_for_users(group.id, people)
    for p in people:
        assert summaries[p.pk] == room_summary(p, group.id)

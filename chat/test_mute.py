"""Mute per chat (P10d): the model field, `muted` in room objects, the mute
endpoint, the Details form and Settings → Notifications."""

import uuid

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from chat.models import Membership, Room
from chat.tests import (  # noqa: F401 (fixtures)
    arjun,
    group,
    inbox_sends,
    lee,
    make_messages,
    maya,
    room,
)

User = get_user_model()

JSON = {"HTTP_ACCEPT": "application/json"}


def mute(room, user, when=None):
    from django.utils import timezone

    Membership.objects.filter(room=room, user=user).update(
        muted_at=when or timezone.now()
    )


def muted_at(room, user):
    return Membership.objects.get(room=room, user=user).muted_at


@pytest.mark.django_db(transaction=True)
class TestMuteMigration:
    def test_migrations_apply_and_reverse(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        def columns(table):
            with connection.cursor() as cursor:
                return {
                    c.name
                    for c in connection.introspection.get_table_description(
                        cursor, table
                    )
                }

        executor = MigrationExecutor(connection)
        executor.migrate(
            [("chat", "0007_mention"), ("account", "0002_conform_usernames")]
        )
        assert "muted_at" not in columns("chat_room_members")
        assert "notify_direct" not in columns("account_preference")
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        assert "muted_at" in columns("chat_room_members")
        assert {
            "notify_direct",
            "notify_mentions",
            "notify_replies",
            "notify_reactions",
            "notify_show_text",
        } <= columns("account_preference")


@pytest.mark.django_db
class TestDefaults:
    def test_membership_not_muted(self, maya, room):
        assert muted_at(room, maya) is None

    def test_preference_defaults_cover_users_without_a_row(self, maya):
        from account.models import Preference

        pref = Preference.for_user(maya)
        assert pref.pk is None
        assert all(getattr(pref, f) for f in Preference.NOTIFY_FIELDS)

    def test_leaving_resets_mute(self, maya, arjun, lee, group):
        from chat import groups

        mute(group, lee)
        groups.leave(group, lee)
        groups.add_members(group, maya, ["lee"])
        assert muted_at(group, lee) is None


@pytest.mark.django_db
class TestMutedInSummaries:
    def test_rooms_for_marks_only_the_viewers_mutes(self, maya, arjun, room):
        from chat.presenters import room_summary, rooms_for

        mute(room, maya)
        assert [r["muted"] for r in rooms_for(maya)] == [True]
        assert [r["muted"] for r in rooms_for(arjun)] == [False]
        assert room_summary(maya, room.id)["muted"] is True

    def test_unread_stays_the_real_count(self, maya, arjun, room):
        from chat.presenters import room_summary

        make_messages(room, arjun, 3)
        mute(room, maya)
        assert room_summary(maya, room.id)["unread"] == 3

    def test_rooms_for_adds_no_query(self, maya, arjun, django_assert_num_queries):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from chat.presenters import rooms_for

        def queries():
            with CaptureQueriesContext(connection) as ctx:
                rooms_for(maya)
            return len(ctx.captured_queries)

        r = Room.objects.create(name="g0", type=Room.RoomTypes.GROUP)
        r.members.add(maya, arjun)
        before = queries()
        for i in range(5):
            r = Room.objects.create(name=f"g{i + 1}", type=Room.RoomTypes.GROUP)
            r.members.add(maya, arjun)
            mute(r, maya)
        assert queries() == before

    def test_room_summaries_for_users_matches_and_stays_flat(
        self, maya, arjun, lee, group
    ):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from chat.presenters import room_summaries_for_users, room_summary
        from chat.tests import make_users

        mute(group, lee)
        result = room_summaries_for_users(group.id, [maya, arjun, lee])
        assert result[lee.pk]["muted"] is True
        assert result[maya.pk]["muted"] is False
        for user in (maya, arjun, lee):
            assert result[user.pk] == room_summary(user, group.id)

        with CaptureQueriesContext(connection) as small:
            room_summaries_for_users(group.id, [maya, arjun, lee])
        extra = make_users("p", 20)
        group.members.add(*extra)
        for u in extra[::2]:
            mute(group, u)
        with CaptureQueriesContext(connection) as big:
            result = room_summaries_for_users(group.id, [maya, arjun, lee, *extra])
        assert len(big.captured_queries) == len(small.captured_queries)
        assert [result[u.pk]["muted"] for u in extra[:2]] == [True, False]

    def test_summary_endpoints_carry_muted(self, client, maya, room):
        mute(room, maya)
        client.force_login(maya)
        one = client.get(reverse("chat:summary", args=[room.id])).json()
        assert one["muted"] is True
        many = client.get(reverse("chat:summaries")).json()["rooms"]
        assert many[0]["muted"] is True


@pytest.mark.django_db
class TestMuteEndpoint:
    def url(self, room):
        return reverse("chat:mute", args=[room.id])

    def test_url(self, room):
        assert self.url(room) == f"/chat/rooms/{room.id}/mute/"

    def test_requires_login_and_post(self, client, maya, room):
        assert client.post(self.url(room), {"muted": "1"}).status_code == 302
        client.force_login(maya)
        assert client.get(self.url(room)).status_code == 405

    def test_non_member_gets_404(self, client, room):
        eve = User.objects.create_user("eve", password="pw")
        client.force_login(eve)
        assert client.post(self.url(room), {"muted": "1"}, **JSON).status_code == 404
        missing = reverse("chat:mute", args=[uuid.uuid4()])
        assert client.post(missing, {"muted": "1"}).status_code == 404

    def test_json_mute_and_unmute(self, client, maya, arjun, room):
        client.force_login(maya)
        response = client.post(self.url(room), {"muted": "1"}, **JSON)
        assert response.json() == {"ok": True, "muted": True}
        assert muted_at(room, maya) is not None
        assert muted_at(room, arjun) is None
        response = client.post(self.url(room), {"muted": "0"}, **JSON)
        assert response.json() == {"ok": True, "muted": False}
        assert muted_at(room, maya) is None

    def test_muting_again_keeps_muted_at(self, client, maya, room):
        from datetime import timedelta

        from django.utils import timezone

        earlier = timezone.now() - timedelta(days=3)
        mute(room, maya, earlier)
        client.force_login(maya)
        client.post(self.url(room), {"muted": "1"}, **JSON)
        assert muted_at(room, maya) == earlier

    def test_bad_value(self, client, maya, room):
        client.force_login(maya)
        response = client.post(self.url(room), {"muted": "yes"}, **JSON)
        assert response.status_code == 400
        assert muted_at(room, maya) is None

    def test_no_js_redirects_back(self, client, maya, room):
        client.force_login(maya)
        response = client.post(self.url(room), {"muted": "1"})
        assert response.status_code == 302
        assert response.url == f"/chat/?room={room.id}"

    def test_safe_next_only(self, client, maya, room):
        client.force_login(maya)
        response = client.post(
            self.url(room), {"muted": "1", "next": "/account/settings/notifications/"}
        )
        assert response.url == "/account/settings/notifications/"
        response = client.post(
            self.url(room), {"muted": "0", "next": "https://evil.example/"}
        )
        assert response.url == f"/chat/?room={room.id}"

    def test_refresh_goes_to_the_actor_only(
        self, client, maya, arjun, room, inbox_sends, django_capture_on_commit_callbacks
    ):
        client.force_login(maya)
        with django_capture_on_commit_callbacks(execute=True):
            client.post(self.url(room), {"muted": "1"}, **JSON)
        assert inbox_sends == [
            (
                maya.pk,
                {"type": "inbox.rooms_muted", "rooms": [str(room.id)], "muted": True},
            )
        ]
        inbox_sends.clear()
        with django_capture_on_commit_callbacks(execute=True):
            client.post(self.url(room), {"muted": "0"}, **JSON)
        assert inbox_sends == [
            (
                maya.pk,
                {"type": "inbox.rooms_muted", "rooms": [str(room.id)], "muted": False},
            )
        ]
        inbox_sends.clear()
        with django_capture_on_commit_callbacks(execute=True):
            client.post(self.url(room), {"muted": "0"}, **JSON)  # no change
        assert inbox_sends == []


@pytest.mark.django_db
class TestDetailsMuteForm:
    def test_details_shows_mute_toggle(self, client, maya, room):
        client.force_login(maya)
        url = reverse("chat:details", args=[room.id])
        html = client.get(url).content.decode()
        assert "data-mute-form" in html
        assert 'name="muted" value="1"' in html
        assert 'aria-pressed="false"' in html
        assert "Mute notifications" in html
        mute(room, maya)
        response = client.get(url)
        html = response.content.decode()
        assert response.context["muted"] is True
        assert 'name="muted" value="0"' in html
        assert 'aria-pressed="true"' in html
        assert "Unmute notifications" in html

    def test_details_builds_only_this_rooms_summary(self, client, maya, arjun):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        rooms = []
        for i in range(6):
            r = Room.objects.create(name=f"g{i}", type=Room.RoomTypes.GROUP)
            r.members.add(maya, arjun)
            make_messages(r, arjun, 2)
            rooms.append(r)
        client.force_login(maya)
        url = reverse("chat:details", args=[rooms[0].id])
        client.get(url)
        with CaptureQueriesContext(connection) as ctx:
            client.get(url)
        # Only the open room's summary: the room list query is limited to it.
        [listing] = [
            q["sql"] for q in ctx.captured_queries if "last_content" in q["sql"]
        ]
        assert rooms[0].id.hex in listing


@pytest.mark.django_db
class TestNotificationSettings:
    url = "/account/settings/notifications/"

    def test_urls(self):
        assert reverse("account:notifications") == self.url
        assert reverse("account:unmute") == self.url + "unmute/"

    def test_page_lists_settings_and_muted_chats_newest_first(
        self, client, maya, arjun, room, group
    ):
        from datetime import timedelta

        from django.utils import timezone

        now = timezone.now()
        mute(room, maya, now - timedelta(days=2))
        mute(group, maya, now - timedelta(hours=1))
        client.force_login(maya)
        response = client.get(self.url)
        assert response.status_code == 200
        assert response.context["section"] == "notifications"
        rows = response.context["muted_rooms"]
        assert [r["id"] for r in rows] == [str(group.id), str(room.id)]
        assert rows[0]["title"] == "Design team"
        assert rows[0]["is_group"] is True
        assert rows[1]["title"] == "arjun"
        assert rows[1]["initials"] == "AR"
        assert rows[1]["muted_at"] == now - timedelta(days=2)
        html = response.content.decode()
        for hook in (
            "data-notify-form",
            "data-notify-status",
            'data-notify-device data-device-state="nojs"',
            "Needs JavaScript",
            "data-notify-device-text",
            "data-unmute-list",
            "data-unmute-submit",
            "data-unmute-status",
            "settings-notifications.js",
            "data-unmute-form",
            "Unmute selected",
            "<noscript>",
        ):
            assert hook in html
        assert html.count('name="rooms"') == 2
        assert 'name="notify_direct" value="on" checked' in html

    def test_empty_state(self, client, maya):
        client.force_login(maya)
        html = client.get(self.url).content.decode()
        assert "No muted chats." in html
        assert 'name="rooms"' not in html

    def test_others_mutes_are_not_listed(self, client, maya, arjun, room):
        mute(room, arjun)
        client.force_login(maya)
        assert client.get(self.url).context["muted_rooms"] == []

    def test_no_js_save_unchecked_is_off(self, client, maya):
        from account.models import Preference

        client.force_login(maya)
        response = client.post(
            self.url, {"notify_direct": "on", "notify_show_text": "on"}
        )
        assert response.status_code == 302
        assert response.url == self.url
        pref = Preference.objects.get(user=maya)
        assert (
            pref.notify_direct,
            pref.notify_mentions,
            pref.notify_replies,
            pref.notify_reactions,
            pref.notify_show_text,
        ) == (True, False, False, False, True)

    def test_json_save(self, client, maya):
        client.force_login(maya)
        response = client.post(self.url, {"notify_mentions": "on"}, **JSON)
        assert response.json() == {
            "ok": True,
            "notify_direct": False,
            "notify_mentions": True,
            "notify_replies": False,
            "notify_reactions": False,
            "notify_show_text": False,
        }

    def test_field_saves_only_that_setting(self, client, maya):
        """A stale tab posting its whole form for one change mustn't
        overwrite a setting changed elsewhere meanwhile."""
        from account.models import Preference

        Preference.objects.create(user=maya)
        client.force_login(maya)
        # Another tab turned reactions off.
        client.post(self.url, {"field": "notify_reactions"}, **JSON)
        # This tab still shows reactions on, and turns replies off.
        stale = {
            "field": "notify_replies",
            "notify_direct": "on",
            "notify_mentions": "on",
            "notify_reactions": "on",
            "notify_show_text": "on",
        }
        response = client.post(self.url, stale, **JSON)
        assert response.json()["notify_replies"] is False
        pref = Preference.objects.get(user=maya)
        assert (pref.notify_replies, pref.notify_reactions) == (False, False)
        assert pref.notify_direct and pref.notify_mentions and pref.notify_show_text

    def test_field_on(self, client, maya):
        from account.models import Preference

        Preference.objects.create(user=maya, notify_direct=False)
        client.force_login(maya)
        client.post(self.url, {"field": "notify_direct", "notify_direct": "on"}, **JSON)
        assert Preference.objects.get(user=maya).notify_direct is True

    def test_unknown_field(self, client, maya):
        from account.models import Preference

        client.force_login(maya)
        response = client.post(self.url, {"field": "palette"}, **JSON)
        assert response.status_code == 400
        assert not Preference.objects.filter(user=maya).exists()

    def test_save_keeps_appearance(self, client, maya):
        from account.models import Preference

        Preference.objects.create(user=maya, palette="moss", mode="light")
        client.force_login(maya)
        client.post(self.url, {}, **JSON)
        pref = Preference.objects.get(user=maya)
        assert (pref.palette, pref.mode, pref.notify_direct) == ("moss", "light", False)

    def test_no_lost_update_between_sections(self, client, maya):
        """A stale copy saving one section mustn't undo the other's change."""
        from account.models import Preference
        from account.views import save_preference

        Preference.objects.create(user=maya)
        stale = Preference.objects.get(user=maya)  # e.g. a request in flight
        save_preference(maya, {"notify_reactions": False})
        save_preference(maya, {"palette": "moss"})
        pref = Preference.objects.get(user=maya)
        assert (pref.palette, pref.notify_reactions) == ("moss", False)
        assert stale.notify_reactions is True  # untouched copy

    def test_saves_use_update_fields(self, client, maya):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from account.models import Preference

        Preference.objects.create(user=maya)
        client.force_login(maya)
        with CaptureQueriesContext(connection) as ctx:
            client.post("/account/settings/appearance/", {"palette": "moss"}, **JSON)
            client.post(self.url, {"notify_direct": "on"}, **JSON)
        updates = [
            q["sql"] for q in ctx.captured_queries if q["sql"].startswith("UPDATE")
        ]
        updates = [u for u in updates if "account_preference" in u]
        assert len(updates) == 2
        assert '"notify_direct"' not in updates[0] and '"mode"' not in updates[0]
        assert '"palette"' not in updates[1] and '"notify_direct"' in updates[1]

    def test_first_save_creates_the_row(self, client, maya):
        from account.models import Preference

        client.force_login(maya)
        client.post("/account/settings/appearance/", {"palette": "moss"}, **JSON)
        pref = Preference.objects.get(user=maya)
        assert pref.palette == "moss" and pref.notify_direct is True

    def test_requires_login(self, client):
        assert client.get(self.url).status_code == 302
        assert client.post(self.url + "unmute/").status_code == 302


@pytest.mark.django_db
class TestUnmuteSelected:
    url = "/account/settings/notifications/unmute/"

    def test_unmutes_only_own_selected(self, client, maya, arjun, lee, room, group):
        mute(room, maya)
        mute(group, maya)
        mute(group, arjun)
        client.force_login(maya)
        response = client.post(self.url, {"rooms": [str(room.id)]}, **JSON)
        assert response.json() == {"ok": True, "unmuted": [str(room.id)]}
        assert muted_at(room, maya) is None
        assert muted_at(group, maya) is not None

    def test_others_ids_are_ignored(self, client, maya, arjun, lee, group):
        mute(group, arjun)
        other = Room.objects.create(name="x", type=Room.RoomTypes.GROUP)
        other.members.add(arjun)
        mute(other, arjun)
        client.force_login(maya)
        response = client.post(
            self.url,
            {"rooms": [str(group.id), str(other.id), "nope", str(uuid.uuid4())]},
            **JSON,
        )
        assert response.json() == {"ok": True, "unmuted": []}
        assert muted_at(group, arjun) is not None
        assert muted_at(other, arjun) is not None

    def test_cap(self, client, maya, arjun, room):
        from chat.services import MAX_UNMUTE

        mute(room, maya)
        client.force_login(maya)
        ids = [str(uuid.uuid4()) for _ in range(MAX_UNMUTE)] + [str(room.id)]
        response = client.post(self.url, {"rooms": ids}, **JSON)
        assert response.json()["unmuted"] == []
        assert muted_at(room, maya) is not None

    def test_no_js_redirects_back(self, client, maya, room):
        mute(room, maya)
        client.force_login(maya)
        response = client.post(self.url, {"rooms": [str(room.id)]})
        assert response.status_code == 302
        assert response.url == "/account/settings/notifications/"

    def test_no_js_nothing_selected(self, client, maya, room):
        from django.contrib.messages import get_messages

        mute(room, maya)
        client.force_login(maya)
        response = client.post(self.url, {})
        assert response.url == "/account/settings/notifications/"
        notices = [m.message for m in get_messages(response.wsgi_request)]
        assert notices == ["Select the chats to unmute first."]
        assert muted_at(room, maya) is not None

    def test_one_frame_to_own_inbox_for_every_changed_room(
        self,
        client,
        maya,
        arjun,
        room,
        group,
        inbox_sends,
        django_capture_on_commit_callbacks,
    ):
        others = []
        for i in range(30):
            r = Room.objects.create(name=f"g{i}", type=Room.RoomTypes.GROUP)
            r.members.add(maya, arjun)
            mute(r, maya)
            others.append(r)
        mute(room, maya)
        mute(room, arjun)
        mute(group, arjun)  # not maya's mute: ignored
        client.force_login(maya)
        ids = [str(room.id), str(group.id)] + [str(r.id) for r in others]
        with django_capture_on_commit_callbacks(execute=True):
            client.post(self.url, {"rooms": ids}, **JSON)
        [(pk, event)] = inbox_sends
        assert pk == maya.pk
        assert event["type"] == "inbox.rooms_muted"
        assert event["muted"] is False
        assert sorted(event["rooms"]) == sorted([str(room.id)] + ids[2:])

    def test_nothing_changed_sends_nothing(
        self, client, maya, room, inbox_sends, django_capture_on_commit_callbacks
    ):
        client.force_login(maya)
        with django_capture_on_commit_callbacks(execute=True):
            client.post(self.url, {"rooms": [str(room.id)]}, **JSON)
        assert inbox_sends == []


@pytest.mark.django_db(transaction=True)
class TestRoomsMutedFrame:
    async def test_inbox_forwards_the_frame(self, maya, arjun, room):
        from channels.db import database_sync_to_async

        from chat.services import set_muted
        from chat.tests import make_inbox

        mine, theirs = make_inbox(maya), make_inbox(arjun)
        for inbox in (mine, theirs):
            await inbox.connect()
            await inbox.receive_json_from()  # presence snapshot
        await database_sync_to_async(set_muted)(maya, room, True)

        async def frames(inbox):
            seen = []
            while not await inbox.receive_nothing(timeout=0.2):
                frame = await inbox.receive_json_from()
                if frame["type"] != "presence":
                    seen.append(frame)
            return seen

        assert await frames(mine) == [
            {"type": "rooms_muted", "rooms": [str(room.id)], "muted": True}
        ]
        assert await frames(theirs) == []
        for inbox in (mine, theirs):
            await inbox.disconnect()

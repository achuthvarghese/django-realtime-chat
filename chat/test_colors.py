"""Group colours (P11b): admins pick one of 8 presets; blank keeps the
palette accent. Cosmetic, so no system message; the change goes out live in
room_updated (room sockets) and room_changed (inbox sockets)."""

import pytest
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.urls import reverse

from chat import groups
from chat.models import Message, Room
from chat.presenters import room_summary
from chat.services import create_group_room
from chat.tests import make_communicator, make_inbox, next_frame_of_type

User = get_user_model()


@pytest.fixture
def maya(db):
    return User.objects.create_user("maya", password="pw")


@pytest.fixture
def arjun(db):
    return User.objects.create_user("arjun", password="pw")


@pytest.fixture
def group(maya, arjun):
    return create_group_room(maya, "Design team", ["arjun"])


def post_color(client, room, color, json=True):
    headers = {"HTTP_ACCEPT": "application/json"} if json else {}
    return client.post(
        reverse("chat:group_action", args=[room.id, "color"]),
        {"color": color},
        **headers,
    )


@pytest.mark.django_db
class TestGroupColor:
    def test_presets(self):
        assert Room.Colors.values == [
            "coral",
            "amber",
            "lime",
            "teal",
            "sky",
            "indigo",
            "violet",
            "rose",
        ]

    def test_new_groups_have_no_colour(self, group, maya):
        assert group.color == ""
        assert room_summary(maya, group.id)["color"] == ""

    def test_admin_sets_and_clears_without_system_message(self, client, group, maya):
        before = Message.objects.filter(room=group).count()
        client.force_login(maya)
        assert post_color(client, group, "teal").json() == {
            "ok": True,
            "redirect": None,
        }
        group.refresh_from_db()
        assert group.color == "teal"
        assert room_summary(maya, group.id)["color"] == "teal"
        assert post_color(client, group, "").json()["ok"]
        group.refresh_from_db()
        assert group.color == ""
        assert Message.objects.filter(room=group).count() == before

    def test_member_cannot_set(self, client, group, arjun):
        client.force_login(arjun)
        response = post_color(client, group, "teal")
        assert response.status_code == 400
        assert response.json()["error"] == "Only admins can do that."
        group.refresh_from_db()
        assert group.color == ""

    @pytest.mark.parametrize("value", ["pink", "TEAL", "#ff0000", "x" * 50])
    def test_unknown_colour_refused(self, client, group, maya, value):
        client.force_login(maya)
        response = post_color(client, group, value)
        assert response.status_code == 400
        assert response.json()["error"] == "Pick one of the colours shown."
        group.refresh_from_db()
        assert group.color == ""

    def test_direct_chats_have_no_colour(self, client, maya, arjun):
        room = Room.objects.create(name="maya-arjun", type=Room.RoomTypes.PRIVATE)
        room.members.add(maya, arjun)
        client.force_login(maya)
        assert post_color(client, room, "teal").status_code == 400
        Room.objects.filter(pk=room.pk).update(color="teal")  # never via the UI
        assert room_summary(maya, room.id)["color"] == ""

    def test_details_panel_shows_swatches_to_admins_only(
        self, client, group, maya, arjun
    ):
        groups.set_color(group, maya, "rose")
        client.force_login(maya)
        html = client.get(reverse("chat:details", args=[group.id])).content.decode()
        assert 'data-color-option="rose"' in html and "details__colors" in html
        assert 'value="rose" checked' in html
        client.force_login(arjun)
        html = client.get(reverse("chat:details", args=[group.id])).content.decode()
        assert "details__colors" not in html
        assert 'data-color="rose"' in html  # the avatar still shows it

    def test_no_op_sends_nothing(self, group, maya, django_capture_on_commit_callbacks):
        groups.set_color(group, maya, "amber")
        with django_capture_on_commit_callbacks() as callbacks:
            groups.set_color(group, maya, "amber")
        assert callbacks == []


@pytest.mark.django_db(transaction=True)
class TestGroupColorLive:
    async def test_room_and_inbox_sockets_hear_the_change(self, maya, arjun):
        group = await database_sync_to_async(create_group_room)(maya, "Team", ["arjun"])
        room_socket = make_communicator(group.id, arjun)
        await room_socket.connect()
        inbox = make_inbox(arjun)
        await inbox.connect()
        await inbox.receive_json_from()  # presence snapshot

        await database_sync_to_async(groups.set_color)(group, maya, "violet")

        updated = await next_frame_of_type(room_socket, "room_updated")
        assert updated["color"] == "violet"
        changed = await next_frame_of_type(inbox, "room_changed")
        assert changed["room"]["color"] == "violet"
        await room_socket.disconnect()
        await inbox.disconnect()


@pytest.mark.django_db
class TestShortcutsSheet:
    def test_chat_page_has_sheet_and_menu_item(self, client, maya):
        client.force_login(maya)
        html = client.get(reverse("chat:chat")).content.decode()
        assert '<dialog class="shortcuts" id="shortcuts"' in html
        assert "data-shortcuts-open" in html and "Keyboard shortcuts" in html
        assert "chat/js/shortcuts.js" in html

    def test_sidebar_and_header_carry_the_colour(self, client, group, maya):
        groups.set_color(group, maya, "sky")
        client.force_login(maya)
        html = client.get(reverse("chat:chat") + f"?room={group.id}").content.decode()
        assert html.count('data-color="sky"') == 2  # sidebar row and chat header

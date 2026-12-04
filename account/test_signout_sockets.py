"""Signing out in one tab closes that browser session's other sockets
(4001), so those tabs reconnect, get 4401 and go to sign-in. Other browsers
of the same person stay connected."""

import pytest
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from realtime_chat.asgi import application

User = get_user_model()


def socket_for(path, session_key):
    return WebsocketCommunicator(
        application,
        path,
        headers=[
            (b"origin", b"http://localhost"),
            (b"cookie", f"sessionid={session_key}".encode()),
        ],
    )


@pytest.mark.django_db(transaction=True)
class TestSignOutClosesSessionSockets:
    async def test_other_tabs_close_and_other_browsers_stay(self):
        def setup():
            user = User.objects.create_user("maya", "maya@example.com", "x-Pass-123!")
            tab_browser, other_browser = Client(), Client()
            tab_browser.force_login(user)
            other_browser.force_login(user)
            return (
                tab_browser,
                tab_browser.session.session_key,
                other_browser.session.session_key,
            )

        browser, key, other_key = await database_sync_to_async(setup)()
        tab = socket_for("/inbox/", key)
        elsewhere = socket_for("/inbox/", other_key)
        for socket in (tab, elsewhere):
            assert (await socket.connect())[0]
            assert (await socket.receive_json_from(timeout=2))["type"] == (
                "presence_snapshot"
            )

        response = await database_sync_to_async(browser.post)(reverse("account:logout"))
        assert response.status_code == 302

        assert await tab.receive_output(timeout=2) == {
            "type": "websocket.close",
            "code": 4001,
        }
        assert await elsewhere.receive_nothing(timeout=0.3)

        # The tab reconnects with its old cookie: the session is gone.
        again = socket_for("/inbox/", key)
        await again.connect()
        assert (await again.receive_output(timeout=2))["code"] == 4401

        for socket in (tab, elsewhere, again):
            await socket.disconnect()

    async def test_room_sockets_close_too(self):
        def setup():
            from chat.services import create_group_room

            user = User.objects.create_user("maya", "maya@example.com", "x-Pass-123!")
            User.objects.create_user("arjun", "arjun@example.com", "x-Pass-123!")
            room = create_group_room(user, "Team", ["arjun"])
            browser = Client()
            browser.force_login(user)
            return browser, browser.session.session_key, room.id

        browser, key, room_id = await database_sync_to_async(setup)()
        socket = socket_for(f"/chat/{room_id}", key)
        assert (await socket.connect())[0]
        await database_sync_to_async(browser.post)(reverse("account:logout"))
        while True:
            output = await socket.receive_output(timeout=2)
            if output["type"] == "websocket.close":
                break
        assert output["code"] == 4001
        await socket.disconnect()

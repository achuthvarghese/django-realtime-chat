import re
import threading
from io import StringIO

import pytest
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client
from django.urls import reverse

from account import recovery, sessions
from account.models import RecoveryCode
from chat.models import Room
from realtime_chat.asgi import application

User = get_user_model()
PASSWORD = "s3cure-Passw0rd!"
NEW_PASSWORD = "an0ther-Strong-pass"
CODE_RE = re.compile(
    r"^[abcdefghjkmnpqrstuvwxyz23456789]{5}-[abcdefghjkmnpqrstuvwxyz23456789]{5}$"
)


@pytest.fixture
def user(db):
    return User.objects.create_user("maya", "maya@example.com", PASSWORD)


@pytest.fixture
def other(db):
    return User.objects.create_user("arjun", "arjun@example.com", PASSWORD)


def recover_data(code, **extra):
    data = {
        "username": "maya",
        "code": code,
        "new_password1": NEW_PASSWORD,
        "new_password2": NEW_PASSWORD,
    }
    data.update(extra)
    return data


def message_texts(response):
    return [m.message for m in get_messages(response.wsgi_request)]


@pytest.mark.django_db
class TestRecoveryService:
    def test_generate_returns_ten_unique_formatted_codes(self, user):
        codes = recovery.generate(user)
        assert len(codes) == len(set(codes)) == 10
        assert all(CODE_RE.match(c) for c in codes)
        assert RecoveryCode.objects.filter(user=user).count() == 10

    def test_only_hashes_are_stored(self, user):
        codes = recovery.generate(user)
        stored = set(RecoveryCode.objects.values_list("code_hash", flat=True))
        for code in codes:
            assert code not in stored
            assert code.replace("-", "") not in stored
        assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in stored)

    def test_set_shares_created_at(self, user):
        recovery.generate(user)
        assert RecoveryCode.objects.values("created_at").distinct().count() == 1

    def test_code_works_once(self, user):
        code = recovery.generate(user)[0]
        assert recovery.verify_and_consume("maya", code) == user
        assert recovery.verify_and_consume("maya", code) is None
        assert recovery.remaining(user) == 9

    def test_wrong_user_or_code_fails(self, user, other):
        code = recovery.generate(user)[0]
        recovery.generate(other)
        assert recovery.verify_and_consume("arjun", code) is None
        assert recovery.verify_and_consume("ghost", code) is None
        assert recovery.verify_and_consume("maya", "aaaaa-aaaaa") is None
        assert recovery.verify_and_consume("maya", "") is None
        assert recovery.remaining(user) == 10

    def test_input_is_normalised(self, user):
        code = recovery.generate(user)[0]
        loose = " " + code.upper().replace("-", " ") + " "
        assert recovery.verify_and_consume("Maya", loose) == user

    def test_inactive_user_fails(self, user):
        code = recovery.generate(user)[0]
        user.is_active = False
        user.save()
        assert recovery.verify_and_consume("maya", code) is None

    def test_regenerate_replaces_the_set(self, user):
        old = recovery.generate(user)
        new = recovery.generate(user)
        assert RecoveryCode.objects.filter(user=user).count() == 10
        assert recovery.verify_and_consume("maya", old[0]) is None
        assert recovery.verify_and_consume("maya", new[0]) == user

    def test_status(self, user):
        assert recovery.status(user) == {
            "enabled": False,
            "remaining": 0,
            "created_at": None,
        }
        codes = recovery.generate(user)
        recovery.verify_and_consume("maya", codes[0])
        status = recovery.status(user)
        assert status["enabled"] is True
        assert status["remaining"] == 9
        assert status["created_at"] is not None

    def test_revoke(self, user):
        recovery.generate(user)
        recovery.revoke(user)
        assert recovery.status(user)["enabled"] is False

    def test_configured_key_changes_hashes(self, user, settings):
        before = recovery.hash_code("aaaaa-aaaaa")
        settings.RECOVERY_CODE_KEY = "another-key"
        assert recovery.hash_code("aaaaa-aaaaa") != before

    def test_deleting_user_deletes_codes(self, user):
        recovery.generate(user)
        user.delete()
        assert RecoveryCode.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_consume_succeeds_once(user):
    code = recovery.generate(user)[0]
    results = []

    def attempt():
        try:
            results.append(recovery.verify_and_consume("maya", code))
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len([r for r in results if r is not None]) == 1


@pytest.mark.django_db
class TestRecoverView:
    def test_page_renders(self, client):
        response = client.get(reverse("account:recover"))
        assert response.status_code == 200
        assert set(response.context["form"].fields) == {
            "username",
            "code",
            "new_password1",
            "new_password2",
        }
        assert response.context["title"] == "Recover account"

    def test_signed_in_is_redirected(self, client, user):
        client.force_login(user)
        response = client.get(reverse("account:recover"))
        assert response.url == reverse("chat:chat")

    def test_success_resets_signs_in_and_consumes(self, client, user):
        codes = recovery.generate(user)
        response = client.post(reverse("account:recover"), recover_data(codes[0]))
        assert response.status_code == 302
        assert response.url == reverse("account:settings_security")
        user.refresh_from_db()
        assert user.check_password(NEW_PASSWORD)
        assert message_texts(response) == [
            "Password reset. You have 9 recovery codes left."
        ]
        assert client.get(reverse("account:settings_security")).status_code == 200
        assert recovery.remaining(user) == 9

    def test_last_code_message_is_singular(self, client, user):
        codes = recovery.generate(user)
        RecoveryCode.objects.exclude(code_hash=recovery.hash_code(codes[0])).update(
            used_at="2020-01-01T00:00:00Z"
        )
        # Leave one unused code besides the one being used.
        RecoveryCode.objects.filter(code_hash=recovery.hash_code(codes[1])).update(
            used_at=None
        )
        response = client.post(reverse("account:recover"), recover_data(codes[0]))
        assert message_texts(response) == [
            "Password reset. You have 1 recovery code left."
        ]

    def test_code_cannot_be_reused(self, client, user):
        code = recovery.generate(user)[0]
        client.post(reverse("account:recover"), recover_data(code))
        anon = Client()
        response = anon.post(
            reverse("account:recover"),
            recover_data(
                code, new_password1="x" + NEW_PASSWORD, new_password2="x" + NEW_PASSWORD
            ),
        )
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.check_password(NEW_PASSWORD)

    def test_other_sessions_are_revoked(self, client, user):
        other_browser = Client()
        other_browser.force_login(user)
        assert (
            other_browser.get(reverse("account:settings_security")).status_code == 200
        )
        code = recovery.generate(user)[0]
        client.post(reverse("account:recover"), recover_data(code))
        assert (
            other_browser.get(reverse("account:settings_security")).status_code == 302
        )
        assert client.get(reverse("account:settings_security")).status_code == 200

    @pytest.mark.parametrize("case", ["wrong", "unknown", "none", "used"])
    def test_every_failure_is_the_same(self, client, user, other, case):
        codes = recovery.generate(user)
        data = recover_data(codes[0])
        if case == "wrong":
            data["code"] = "aaaaa-aaaaa"
        elif case == "unknown":
            data["username"] = "ghost"
        elif case == "none":
            data["username"] = "arjun"
        elif case == "used":
            recovery.verify_and_consume("maya", codes[0])
        response = client.post(reverse("account:recover"), data)
        assert response.status_code == 200
        assert response.context["form"].non_field_errors() == [
            "That username and code don't match."
        ]
        user.refresh_from_db()
        assert user.check_password(PASSWORD)
        assert "_auth_user_id" not in client.session

    def test_password_errors_do_not_consume_or_count(self, client, user):
        code = recovery.generate(user)[0]
        for _ in range(8):
            response = client.post(
                reverse("account:recover"),
                recover_data(code, new_password1="short", new_password2="short"),
            )
            assert response.status_code == 200
            assert "new_password1" in response.context["form"].errors
        assert recovery.remaining(user) == 10
        response = client.post(reverse("account:recover"), recover_data(code))
        assert response.status_code == 302

    def test_mismatched_passwords(self, client, user):
        code = recovery.generate(user)[0]
        response = client.post(
            reverse("account:recover"),
            recover_data(code, new_password2=NEW_PASSWORD + "x"),
        )
        assert "new_password2" in response.context["form"].errors
        assert recovery.remaining(user) == 10

    def test_per_username_limit_returns_429(self, client, user):
        recovery.generate(user)
        for i in range(5):
            client.post(
                reverse("account:recover"),
                recover_data("aaaaa-aaaaa"),
                REMOTE_ADDR=f"10.0.0.{i}",
            )
        # Even the right code is refused once blocked.
        code = recovery.generate(user)[0]
        response = client.post(
            reverse("account:recover"), recover_data(code), REMOTE_ADDR="10.0.0.99"
        )
        assert response.status_code == 429
        assert response.context["form"].non_field_errors() == [
            "Too many attempts. Please try again later."
        ]
        user.refresh_from_db()
        assert user.check_password(PASSWORD)

    def test_per_ip_limit_returns_429(self, client, user):
        for i in range(20):
            client.post(
                reverse("account:recover"),
                recover_data("aaaaa-aaaaa", username=f"ghost{i}"),
            )
        response = client.post(
            reverse("account:recover"), recover_data("aaaaa-aaaaa", username="zed")
        )
        assert response.status_code == 429

    def test_recover_limit_is_separate_from_login(self, client, user):
        for _ in range(6):
            client.post(
                reverse("account:login"), {"username": "maya", "password": "nope"}
            )
        code = recovery.generate(user)[0]
        response = client.post(reverse("account:recover"), recover_data(code))
        assert response.status_code == 302


@pytest.mark.django_db
class TestSecurityViews:
    def test_page_context(self, client, user):
        client.force_login(user)
        response = client.get(reverse("account:settings_security"))
        assert response.status_code == 200
        ctx = response.context
        assert ctx["recovery"]["enabled"] is False
        assert ctx["new_codes"] is None
        assert ctx["recovery_missing"] is True
        assert "old_password" in ctx["password_form"].fields
        assert "password" in ctx["codes_form"].fields

    def test_requires_login(self, client):
        for name in (
            "account:settings_security",
            "account:security_password",
            "account:security_codes",
            "account:sign_out_others",
        ):
            response = client.get(reverse(name))
            assert response.status_code == 302
            assert "/account/login/" in response.url

    def test_banner_flag_on_other_sections(self, client, user):
        client.force_login(user)
        assert client.get(reverse("account:appearance")).context["recovery_missing"]
        recovery.generate(user)
        assert not client.get(reverse("account:appearance")).context["recovery_missing"]

    def test_old_url_redirects_permanently(self, client, user):
        client.force_login(user)
        response = client.get("/account/settings/password/")
        assert response.status_code == 301
        assert response.url == "/account/settings/security/"

    def test_old_url_post_still_changes_password(self, client, user):
        client.force_login(user)
        response = client.post(
            reverse("account:settings_password"),
            {
                "old_password": PASSWORD,
                "new_password1": NEW_PASSWORD,
                "new_password2": NEW_PASSWORD,
            },
        )
        assert response.status_code == 302
        user.refresh_from_db()
        assert user.check_password(NEW_PASSWORD)

    def test_change_password_message_and_signs_out_others(self, client, user):
        client.force_login(user)
        other_browser = Client()
        other_browser.force_login(user)
        response = client.post(
            reverse("account:security_password"),
            {
                "old_password": PASSWORD,
                "new_password1": NEW_PASSWORD,
                "new_password2": NEW_PASSWORD,
            },
        )
        assert response.url == reverse("account:settings_security")
        assert message_texts(response) == [
            "Password changed. Other devices were signed out."
        ]
        assert client.get(reverse("account:settings_security")).status_code == 200
        assert (
            other_browser.get(reverse("account:settings_security")).status_code == 302
        )

    def test_change_password_errors_rerender(self, client, user):
        client.force_login(user)
        response = client.post(
            reverse("account:security_password"),
            {"old_password": "nope", "new_password1": "a", "new_password2": "b"},
        )
        assert response.status_code == 400
        assert response.context["password_form"].is_bound
        assert response.context["password_form"].errors

    def test_generate_redirects_then_shows_codes_once_no_store(self, client, user):
        client.force_login(user)
        response = client.post(
            reverse("account:security_codes"),
            {"password": PASSWORD, "action": "generate"},
        )
        assert response.status_code == 302
        assert response.url == reverse("account:settings_security")
        assert recovery.status(user)["remaining"] == 10
        page = client.get(response.url)
        assert page["Cache-Control"] == "no-store"
        codes = page.context["new_codes"]
        assert len(codes) == 10
        assert all(code in page.content.decode() for code in codes)
        assert page.context["recovery_missing"] is False
        # A refresh shows no codes and doesn't make a new set.
        again = client.get(response.url)
        assert again.context["new_codes"] is None
        assert not any(code in again.content.decode() for code in codes)
        assert recovery.verify_and_consume("maya", codes[0]) == user

    def test_regenerate_replaces_codes(self, client, user):
        client.force_login(user)
        old = recovery.generate(user)
        client.post(
            reverse("account:security_codes"),
            {"password": PASSWORD, "action": "generate"},
        )
        new = client.get(reverse("account:settings_security")).context["new_codes"]
        assert set(new).isdisjoint(old)
        assert recovery.verify_and_consume("maya", old[0]) is None

    def test_wrong_password_changes_nothing(self, client, user):
        client.force_login(user)
        old = recovery.generate(user)
        for action in ("generate", "revoke"):
            response = client.post(
                reverse("account:security_codes"),
                {"password": "nope", "action": action},
            )
            assert response.status_code == 400
            assert response.context["codes_form"].errors["password"]
            assert response.context["new_codes"] is None
        assert recovery.verify_and_consume("maya", old[0]) == user

    def test_bad_action(self, client, user):
        client.force_login(user)
        response = client.post(
            reverse("account:security_codes"),
            {"password": PASSWORD, "action": "explode"},
        )
        assert response.status_code == 400
        assert not recovery.status(user)["enabled"]

    def test_revoke(self, client, user):
        client.force_login(user)
        recovery.generate(user)
        response = client.post(
            reverse("account:security_codes"),
            {"password": PASSWORD, "action": "revoke"},
        )
        assert response.url == reverse("account:settings_security")
        assert message_texts(response) == ["Recovery codes turned off."]
        assert not recovery.status(user)["enabled"]

    def test_wrong_passwords_are_throttled(self, client, user):
        client.force_login(user)
        for _ in range(5):
            client.post(
                reverse("account:security_codes"),
                {"password": "nope", "action": "generate"},
            )
        response = client.post(
            reverse("account:security_codes"),
            {"password": PASSWORD, "action": "generate"},
        )
        assert response.status_code == 400
        assert not recovery.status(user)["enabled"]

    def test_sign_out_others(self, client, user):
        client.force_login(user)
        other_browser = Client()
        other_browser.force_login(user)
        response = client.post(reverse("account:sign_out_others"))
        assert response.url == reverse("account:settings_security")
        assert message_texts(response) == ["Signed out of other devices."]
        assert client.get(reverse("account:settings_security")).status_code == 200
        assert (
            other_browser.get(reverse("account:settings_security")).status_code == 302
        )

    def test_sign_out_others_needs_post(self, client, user):
        client.force_login(user)
        assert client.get(reverse("account:sign_out_others")).status_code == 405

    def test_nav_lists_security(self, client, user):
        client.force_login(user)
        html = client.get(reverse("account:appearance")).content.decode()
        assert 'href="/account/settings/security/"' in html
        assert "Security" in html


@pytest.mark.django_db
class TestRevokeSessions:
    def test_only_the_users_other_sessions_go(self, user, other):
        mine, mine_too, keep, theirs = Client(), Client(), Client(), Client()
        for c, u in ((mine, user), (mine_too, user), (keep, user), (theirs, other)):
            c.force_login(u)
        keep_key = keep.session.session_key
        assert Session.objects.count() == 4
        assert sessions.revoke_sessions(user, keep_session_key=keep_key) == 2
        remaining = set(Session.objects.values_list("pk", flat=True))
        assert keep_key in remaining
        assert theirs.session.session_key in remaining
        assert len(remaining) == 2

    def test_no_keep_removes_all(self, user):
        Client().force_login(user)
        assert sessions.revoke_sessions(user) == 1
        assert Session.objects.count() == 0

    def test_expired_sessions_are_ignored(self, user):
        c = Client()
        c.force_login(user)
        Session.objects.update(expire_date="2000-01-01T00:00:00Z")
        assert sessions.revoke_sessions(user) == 0


def socket_for(path, client, headers=None):
    cookie = f"sessionid={client.cookies['sessionid'].value}".encode()
    return WebsocketCommunicator(
        application,
        path,
        headers=[(b"origin", b"http://localhost"), (b"cookie", cookie)],
    )


@pytest.mark.django_db(transaction=True)
class TestSocketsClose:
    async def test_revoke_closes_every_socket_with_4001(self, user):
        room = await database_sync_to_async(Room.objects.create)(
            name="solo", type=Room.RoomTypes.GROUP
        )
        await database_sync_to_async(room.members.add)(user)

        def login():
            c = Client()
            c.force_login(user)
            return c

        client_a = await database_sync_to_async(login)()
        client_b = await database_sync_to_async(login)()
        sockets = [
            socket_for(f"/chat/{room.id}", client_a),
            socket_for("/inbox/", client_a),
            socket_for(f"/chat/{room.id}", client_b),
            socket_for("/inbox/", client_b),
        ]
        for s in sockets:
            connected, _ = await s.connect()
            assert connected
        await sockets[1].receive_json_from()  # snapshots
        await sockets[3].receive_json_from()

        await database_sync_to_async(sessions.revoke_sessions)(
            user, keep_session_key=client_a.session.session_key
        )

        for s in sockets:
            message = await s.receive_output(timeout=2)
            assert message["type"] == "websocket.close"
            assert message["code"] == 4001

        # The kept session reconnects; the revoked one is refused with 4401.
        again = socket_for("/inbox/", client_a)
        assert (await again.connect())[0]
        await again.disconnect()
        refused = socket_for("/inbox/", client_b)
        assert (await refused.connect())[0]
        assert await refused.receive_output() == {
            "type": "websocket.close",
            "code": 4401,
        }

    async def test_other_users_sockets_stay_open(self, user, other):
        def login():
            c = Client()
            c.force_login(other)
            return c

        client = await database_sync_to_async(login)()
        inbox = socket_for("/inbox/", client)
        assert (await inbox.connect())[0]
        await inbox.receive_json_from()
        await database_sync_to_async(sessions.revoke_sessions)(user)
        assert await inbox.receive_nothing(timeout=0.2)
        await inbox.disconnect()


@pytest.mark.django_db
class TestResetPasswordCommand:
    def run(self, *args):
        out, err = StringIO(), StringIO()
        call_command("reset_password", *args, stdout=out, stderr=err)
        return out.getvalue().strip()

    def test_sets_random_password_and_revokes(self, user):
        Client().force_login(user)
        password = self.run("maya")
        user.refresh_from_db()
        assert user.check_password(password)
        assert len(password) >= 12
        assert Session.objects.count() == 0
        assert self.run("maya") != password

    def test_codes_kept_unless_asked(self, user):
        recovery.generate(user)
        self.run("maya")
        assert recovery.status(user)["enabled"]
        self.run("maya", "--revoke-codes")
        assert not recovery.status(user)["enabled"]

    def test_unknown_user(self, db):
        with pytest.raises(CommandError):
            self.run("ghost")


@pytest.mark.django_db
class TestAdmin:
    @pytest.fixture
    def admin_client(self, client, db):
        admin = User.objects.create_superuser("boss", "boss@example.com", PASSWORD)
        client.force_login(admin)
        return client

    def test_admin_password_change_revokes_sessions(self, admin_client, user):
        victim = Client()
        victim.force_login(user)
        response = admin_client.post(
            reverse("admin:auth_user_password_change", args=[user.pk]),
            {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD},
        )
        assert response.status_code == 302
        assert victim.get(reverse("account:settings_security")).status_code == 302

    def test_admin_own_password_change_keeps_current_session(self, admin_client):
        boss = User.objects.get(username="boss")
        response = admin_client.post(
            reverse("admin:auth_user_password_change", args=[boss.pk]),
            {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD},
        )
        assert response.status_code == 302
        assert admin_client.get(reverse("account:settings_security")).status_code == 200

    def test_failed_admin_password_change_keeps_sessions(self, admin_client, user):
        victim = Client()
        victim.force_login(user)
        admin_client.post(
            reverse("admin:auth_user_password_change", args=[user.pk]),
            {"password1": "a", "password2": "b"},
        )
        assert victim.get(reverse("account:settings_security")).status_code == 200

    def test_recovery_code_list_is_read_only_without_hash(self, admin_client, user):
        recovery.generate(user)
        url = reverse("admin:account_recoverycode_changelist")
        html = admin_client.get(url).content.decode()
        code_hash = RecoveryCode.objects.first().code_hash
        assert "maya" in html
        assert code_hash not in html
        assert (
            admin_client.get(reverse("admin:account_recoverycode_add")).status_code
            == 403
        )

    def test_revoke_codes_action(self, admin_client, user, other):
        recovery.generate(user)
        recovery.generate(other)
        one = RecoveryCode.objects.filter(user=user).first()
        admin_client.post(
            reverse("admin:account_recoverycode_changelist"),
            {"action": "revoke_codes", "_selected_action": [one.pk]},
        )
        assert not recovery.status(user)["enabled"]
        assert recovery.status(other)["enabled"]
        actions = admin_client.get(reverse("admin:account_recoverycode_changelist"))
        assert "delete_selected" not in actions.content.decode()


@pytest.mark.django_db
class TestSeedDemo:
    def test_maya_gets_codes_and_they_are_printed(self, settings):
        settings.DEBUG = True
        out = StringIO()
        call_command("seed_demo", stdout=out)
        maya = User.objects.get(username="maya")
        assert recovery.status(maya)["remaining"] == 10
        line = next(
            ln
            for ln in out.getvalue().splitlines()
            if ln.startswith("Recovery codes for maya")
        )
        printed = line.split(": ", 1)[1].split()
        assert len(printed) == 10
        assert recovery.verify_and_consume("maya", printed[0]) == maya
        assert not recovery.status(User.objects.get(username="arjun"))["enabled"]


@pytest.mark.django_db
class TestFixes:
    def test_sign_out_others_rotates_current_key(self, client, user):
        client.force_login(user)
        old_key = client.session.session_key
        client.post(reverse("account:sign_out_others"))
        assert client.session.session_key != old_key
        assert not Session.objects.filter(pk=old_key).exists()
        assert client.get(reverse("account:settings_security")).status_code == 200

    def test_password_change_drops_old_cookie(self, client, user):
        client.force_login(user)
        old_key = client.session.session_key
        client.post(
            reverse("account:security_password"),
            {
                "old_password": PASSWORD,
                "new_password1": NEW_PASSWORD,
                "new_password2": NEW_PASSWORD,
            },
        )
        assert not Session.objects.filter(pk=old_key).exists()

    def test_revoke_action_is_superuser_only(self, client, db, user):
        from django.contrib.auth.models import Permission

        recovery.generate(user)
        staff = User.objects.create_user("clerk", is_staff=True, password=PASSWORD)
        staff.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="account",
                content_type__model="recoverycode",
                codename="view_recoverycode",
            )
        )
        client.force_login(staff)
        url = reverse("admin:account_recoverycode_changelist")
        assert client.get(url).status_code == 200
        assert "revoke_codes" not in client.get(url).content.decode()
        one = RecoveryCode.objects.first()
        client.post(url, {"action": "revoke_codes", "_selected_action": [one.pk]})
        assert recovery.status(user)["enabled"]

    def test_failed_recover_does_not_echo_code(self, client, user):
        recovery.generate(user)
        response = client.post(reverse("account:recover"), recover_data("zzzzz-yyyyy"))
        assert response.status_code == 200
        assert "zzzzz-yyyyy" not in response.content.decode()
        assert "no-cache" in response["Cache-Control"]

    def test_blocked_recover_does_not_echo_code(self, client, user):
        for _ in range(5):
            client.post(reverse("account:recover"), recover_data("aaaaa-aaaaa"))
        response = client.post(reverse("account:recover"), recover_data("zzzzz-yyyyy"))
        assert response.status_code == 429
        assert "zzzzz-yyyyy" not in response.content.decode()

    def test_password_change_outside_views_revokes(self, user):
        victim = Client()
        victim.force_login(user)
        user.set_password(NEW_PASSWORD)
        user.save()
        assert Session.objects.count() == 0

    def test_deactivation_revokes(self, user):
        Client().force_login(user)
        user.is_active = False
        user.save()
        assert Session.objects.count() == 0

    def test_ordinary_saves_keep_sessions(self, user):
        Client().force_login(user)
        user.first_name = "Maya"
        user.save()
        user.save(update_fields=["last_login"])
        user.save(update_fields=["password"])  # hash upgrade at sign-in
        assert Session.objects.count() == 1

    def test_revoke_failure_is_logged_not_raised(self, user, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("down")

        monkeypatch.setattr(sessions, "get_channel_layer", boom)
        assert sessions.revoke_sessions(user) == 0

    def test_reset_password_revoke_codes(self, user):
        recovery.generate(user)
        call_command("reset_password", "maya", "--revoke-codes", stdout=StringIO())
        assert not recovery.status(user)["enabled"]


class TestNewCodesInSession:
    def _generate(self, client):
        return client.post(
            reverse("account:security_codes"),
            {"password": PASSWORD, "action": "generate"},
        )

    def test_codes_older_than_ttl_are_dropped(self, client, user, monkeypatch):
        from account import views

        client.force_login(user)
        self._generate(client)
        real_time = views.time.time
        monkeypatch.setattr(
            views.time, "time", lambda: real_time() + views.NEW_CODES_TTL + 1
        )
        response = client.get(reverse("account:settings_security"))
        assert response.context["new_codes"] is None
        assert views.NEW_CODES_KEY not in client.session

    def test_other_settings_page_drops_pending_codes(self, client, user):
        from account import views

        client.force_login(user)
        self._generate(client)
        client.get(reverse("account:appearance"))
        assert views.NEW_CODES_KEY not in client.session
        response = client.get(reverse("account:settings_security"))
        assert response.context["new_codes"] is None

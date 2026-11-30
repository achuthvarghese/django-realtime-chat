import io
import threading
from datetime import timedelta

import pyotp
import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from account import recovery, totp
from account.models import TOTPDevice

User = get_user_model()
PASSWORD = "s3cure-Passw0rd!"
STEP = 56_000_000  # a fixed 30-second step


@pytest.fixture(autouse=True)
def frozen_step(monkeypatch):
    state = {"step": STEP}
    monkeypatch.setattr(totp, "_current_step", lambda: state["step"])
    return state


@pytest.fixture
def user(db):
    return User.objects.create_user("maya", "maya@example.com", PASSWORD)


@pytest.fixture
def other(db):
    return User.objects.create_user("arjun", "arjun@example.com", PASSWORD)


def code_for(secret, step=STEP):
    return pyotp.TOTP(secret).at(step * 30)


def secret_of(user):
    return totp.device_secret(TOTPDevice.objects.get(user=user))


def enable(user):
    device = totp.start_setup(user)
    device.confirmed_at = timezone.now()
    device.save()
    return totp.device_secret(device)


def msgs(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


class TestService:
    def test_secret_is_encrypted_at_rest(self, user):
        device = totp.start_setup(user)
        assert totp.device_secret(device) not in device.secret
        assert len(totp.device_secret(device)) == 32

    def test_status_transitions(self, user):
        assert totp.status(user) == {
            "enabled": False,
            "pending": False,
            "confirmed_at": None,
        }
        totp.start_setup(user)
        assert totp.status(user)["pending"] is True
        assert totp.status(user)["enabled"] is False
        assert totp.confirm(user, code_for(secret_of(user)))
        status = totp.status(user)
        assert status["enabled"] and not status["pending"] and status["confirmed_at"]

    def test_setup_details(self, user):
        device = totp.start_setup(user)
        details = totp.setup_details(device)
        secret = totp.device_secret(device)
        assert details["uri"].startswith("otpauth://totp/Relay:maya?")
        assert f"secret={secret}" in details["uri"]
        assert details["secret_groups"].replace(" ", "") == secret
        assert details["secret_groups"].split(" ")[0] == secret[:4]
        assert details["qr_svg"].startswith("<svg") and "viewBox" in details["qr_svg"]

    def test_issuer_setting(self, user, settings):
        settings.TOTP_ISSUER = "Acme Chat"
        details = totp.setup_details(totp.start_setup(user))
        assert "issuer=Acme%20Chat" in details["uri"]

    def test_restarting_replaces_the_secret(self, user):
        first = secret_of(user) if totp.start_setup(user) else None
        totp.start_setup(user)
        assert secret_of(user) != first
        assert TOTPDevice.objects.filter(user=user).count() == 1

    def test_cannot_restart_when_on(self, user):
        enable(user)
        with pytest.raises(ValueError):
            totp.start_setup(user)

    def test_unconfirmed_never_verifies(self, user):
        totp.start_setup(user)
        assert not totp.verify(user, code_for(secret_of(user)))

    def test_expired_setup_is_ignored_and_cleaned(self, user):
        totp.start_setup(user)
        TOTPDevice.objects.update(created_at=timezone.now() - timedelta(hours=2))
        assert totp.status(user)["pending"] is False
        assert not totp.confirm(user, code_for(secret_of(user)))
        assert totp.cleanup() == 1
        assert not TOTPDevice.objects.exists()

    def test_cleanup_keeps_confirmed(self, user):
        enable(user)
        TOTPDevice.objects.update(created_at=timezone.now() - timedelta(days=9))
        assert totp.cleanup() == 0

    @pytest.mark.parametrize(
        "offset,ok", [(-2, False), (-1, True), (1, True), (2, False)]
    )
    def test_drift(self, user, offset, ok):
        secret = enable(user)
        assert totp.verify(user, code_for(secret, STEP + offset)) is ok

    def test_replay_is_rejected(self, user, frozen_step):
        secret = enable(user)
        code = code_for(secret)
        assert totp.verify(user, code)
        assert not totp.verify(user, code)
        # an older step is also used up; the next step works
        assert not totp.verify(user, code_for(secret, STEP - 1))
        assert totp.verify(user, code_for(secret, STEP + 1))

    def test_confirm_claims_the_step(self, user):
        totp.start_setup(user)
        secret = secret_of(user)
        assert totp.confirm(user, code_for(secret))
        assert not totp.verify(user, code_for(secret))

    def test_bad_input(self, user):
        enable(user)
        for bad in ["", "12345", "1234567", "abcdef", "١٢٣٤٥٦", None]:
            assert not totp.verify(user, bad)

    def test_spaces_in_code_are_ignored(self, user):
        secret = enable(user)
        code = code_for(secret)
        assert totp.verify(user, f"{code[:3]} {code[3:]}")

    def test_configured_keys_and_rotation(self, user, settings):
        from cryptography.fernet import Fernet

        old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        settings.TOTP_KEYS = [old]
        secret = enable(user)
        settings.TOTP_KEYS = [new, old]
        assert totp.device_secret(TOTPDevice.objects.get()) == secret
        settings.TOTP_KEYS = [new]
        assert totp.device_secret(TOTPDevice.objects.get()) is None

    def test_decrypt_failure_is_not_an_error(self, user, caplog):
        enable(user)
        TOTPDevice.objects.update(secret="garbage")
        assert not totp.verify(user, "123456")
        assert totp.is_enabled(user)
        assert "Could not decrypt" in caplog.text
        assert "garbage" not in caplog.text

    def test_disable(self, user):
        enable(user)
        totp.disable(user)
        assert not totp.is_enabled(user)

    def test_claim_check_constraint(self, user):
        from django.db import IntegrityError, transaction

        enable(user)
        with pytest.raises(IntegrityError), transaction.atomic():
            TOTPDevice.objects.update(last_used_step=-1)


@pytest.mark.django_db(transaction=True)
def test_concurrent_verify_succeeds_once():
    user = User.objects.create_user("maya", password=PASSWORD)
    secret = enable(user)
    code = code_for(secret)
    results = []

    def attempt():
        try:
            results.append(totp.verify(user, code))
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1


def login_post(client, **extra):
    return client.post(
        reverse("account:login"), {"username": "maya", "password": PASSWORD, **extra}
    )


def verify_post(client, code):
    return client.post(reverse("account:login_verify"), {"code": code})


@pytest.mark.django_db
class TestTwoStepSignIn:
    def test_without_2fa_signs_in_directly(self, client, user):
        assert login_post(client).url == reverse("chat:chat")
        assert "_auth_user_id" in client.session

    def test_password_alone_does_not_sign_in(self, client, user):
        enable(user)
        response = login_post(client)
        assert response.url == reverse("account:login_verify")
        assert "_auth_user_id" not in client.session
        assert client.get(reverse("chat:chat")).status_code == 302

    def test_unconfirmed_setup_does_not_require_a_code(self, client, user):
        totp.start_setup(user)
        assert login_post(client).url == reverse("chat:chat")

    def test_verify_page_renders(self, client, user):
        enable(user)
        login_post(client)
        response = client.get(reverse("account:login_verify"))
        assert response.status_code == 200
        assert response.context["username"] == "maya"
        assert response.context["title"] == "Two-step sign-in"
        assert "form" in response.context

    def test_verify_without_pending_goes_to_login(self, client, user):
        response = client.get(reverse("account:login_verify"))
        assert response.url == reverse("account:login")

    def test_correct_code_signs_in(self, client, user):
        secret = enable(user)
        login_post(client)
        response = verify_post(client, code_for(secret))
        assert response.url == reverse("chat:chat")
        assert client.session["_auth_user_id"] == str(user.pk)
        assert "2fa_pending" not in client.session

    def test_next_is_kept_and_checked(self, client, user):
        secret = enable(user)
        login_post(client, next="/?room=abc")
        assert verify_post(client, code_for(secret)).url == "/?room=abc"

    def test_external_next_is_dropped(self, client, user):
        secret = enable(user)
        login_post(client, next="https://evil.example/")
        assert verify_post(client, code_for(secret)).url == reverse("chat:chat")

    def test_wrong_code(self, client, user):
        enable(user)
        login_post(client)
        response = verify_post(client, "000000")
        assert response.status_code == 400
        assert "That code didn&#x27;t work." in response.content.decode()
        assert 'value="000000"' not in response.content.decode()
        assert "_auth_user_id" not in client.session

    def test_replayed_code_is_rejected(self, client, user):
        secret = enable(user)
        code = code_for(secret)
        login_post(client)
        verify_post(client, code)
        client.post(reverse("account:logout"))
        login_post(client)
        assert verify_post(client, code).status_code == 400

    def test_pending_expires(self, client, user):
        secret = enable(user)
        login_post(client)
        session = client.session
        session["2fa_pending"]["at"] -= 6 * 60
        session.save()
        response = verify_post(client, code_for(secret))
        assert response.url == reverse("account:login")
        assert "_auth_user_id" not in client.session
        assert "Sign-in timed out. Please start again." in msgs(response)

    def test_cancel(self, client, user):
        enable(user)
        login_post(client)
        response = client.post(reverse("account:login_cancel"))
        assert response.url == reverse("account:login")
        assert "2fa_pending" not in client.session
        assert client.get(reverse("account:login_verify")).status_code == 302

    def test_cancel_needs_post(self, client, user):
        assert client.get(reverse("account:login_cancel")).status_code == 405

    def test_recovery_code_at_step_two(self, client, user):
        enable(user)
        codes = recovery.generate(user)
        login_post(client)
        response = verify_post(client, codes[0])
        assert response.url == reverse("chat:chat")
        assert client.session["_auth_user_id"] == str(user.pk)
        assert "Signed in with a recovery code. You have 9 left." in msgs(response)
        assert recovery.remaining(user) == 9

    def test_last_recovery_code_message(self, client, user):
        enable(user)
        codes = recovery.generate(user)
        recovery.RecoveryCode.objects.exclude(
            code_hash=recovery.hash_code(codes[0])
        ).update(used_at=timezone.now())
        login_post(client)
        response = verify_post(client, codes[0])
        assert any("no recovery codes left" in m for m in msgs(response))

    def test_used_recovery_code_fails(self, client, user):
        enable(user)
        codes = recovery.generate(user)
        login_post(client)
        verify_post(client, codes[0])
        client.post(reverse("account:logout"))
        login_post(client)
        assert verify_post(client, codes[0]).status_code == 400

    def test_decrypt_failure_accepts_recovery_only(self, client, user):
        secret = enable(user)
        codes = recovery.generate(user)
        TOTPDevice.objects.update(secret="garbage")
        login_post(client)
        assert verify_post(client, code_for(secret)).status_code == 400
        assert verify_post(client, codes[0]).status_code == 302

    def test_throttle_after_five_failures(self, client, user):
        secret = enable(user)
        login_post(client)
        for _ in range(5):
            assert verify_post(client, "000000").status_code == 400
        response = verify_post(client, code_for(secret))
        assert response.status_code == 429
        assert "Too many attempts. Please try again later." in response.content.decode()
        assert "_auth_user_id" not in client.session

    def test_inactive_user_is_dropped(self, client, user):
        secret = enable(user)
        login_post(client)
        User.objects.filter(pk=user.pk).update(is_active=False)
        assert verify_post(client, code_for(secret)).url == reverse("account:login")

    def test_pending_user_cannot_be_swapped(self, client, user, other):
        secret = enable(user)
        enable(other)
        login_post(client)
        # a code for the other account's key does not work
        assert verify_post(client, code_for(secret_of(other))).status_code == 400

    def test_authenticated_user_is_redirected(self, client, user):
        client.force_login(user)
        assert client.get(reverse("account:login_verify")).url == reverse("chat:chat")


@pytest.mark.django_db
class TestAdminLogin:
    def test_redirects_to_site_login(self, client):
        response = client.get("/admin/login/?next=/admin/auth/user/")
        assert (
            response.url == reverse("account:login") + "?next=%2Fadmin%2Fauth%2Fuser%2F"
        )

    def test_external_next_falls_back(self, client):
        response = client.get("/admin/login/?next=https://evil.example/")
        assert response.url == reverse("account:login") + "?next=%2Fadmin%2F"

    def test_staff_goes_to_index(self, client):
        client.force_login(User.objects.create_superuser("boss", password=PASSWORD))
        assert client.get("/admin/login/").url == "/admin/"

    def test_admin_page_bounces_through_two_steps(self, client):
        boss = User.objects.create_superuser("boss", password=PASSWORD)
        secret = enable(boss)
        first = client.get("/admin/")
        assert first.status_code == 302 and "/login/" in first.url
        response = client.post(
            reverse("account:login"),
            {"username": "boss", "password": PASSWORD, "next": "/admin/"},
        )
        assert response.url == reverse("account:login_verify")
        assert client.get("/admin/").status_code == 302
        done = verify_post(client, code_for(secret))
        assert done.url == "/admin/"
        assert client.get("/admin/").status_code == 200


def setup_post(client, password=PASSWORD):
    return client.post(reverse("account:totp_setup"), {"password": password})


def confirm_post(client, code):
    return client.post(reverse("account:totp_confirm"), {"code": code})


def disable_post(client, code, password=PASSWORD):
    return client.post(
        reverse("account:totp_disable"), {"password": password, "code": code}
    )


@pytest.mark.django_db
class TestSecuritySettings:
    @pytest.fixture(autouse=True)
    def signed_in(self, client, user):
        client.force_login(user)

    def test_requires_login(self, client):
        client.logout()
        for name in ["totp_setup", "totp_confirm", "totp_cancel", "totp_disable"]:
            assert client.post(reverse(f"account:{name}")).status_code == 302

    def test_post_only(self, client):
        for name in ["totp_setup", "totp_confirm", "totp_cancel", "totp_disable"]:
            assert client.get(reverse(f"account:{name}")).status_code == 405

    def test_page_context_off(self, client):
        response = client.get(reverse("account:settings_security"))
        ctx = response.context
        assert ctx["totp"]["enabled"] is False
        assert ctx["totp_setup"] is None
        for name in ["totp_start_form", "totp_confirm_form", "totp_disable_form"]:
            assert name in ctx

    def test_setup_needs_password(self, client, user):
        response = setup_post(client, "wrong")
        assert response.status_code == 400
        assert "That password isn&#x27;t correct." in response.content.decode()
        assert not TOTPDevice.objects.exists()

    def test_setup_then_page_shows_key_without_caching(self, client, user):
        assert setup_post(client).url == reverse("account:settings_security")
        response = client.get(reverse("account:settings_security"))
        assert response.context["totp"]["pending"] is True
        assert response.context["totp_setup"]["secret_groups"]
        assert "no-store" in response["Cache-Control"]
        assert "<svg" in response.content.decode()

    def test_setup_again_replaces_secret(self, client, user):
        setup_post(client)
        first = secret_of(user)
        setup_post(client)
        assert secret_of(user) != first

    def test_setup_when_on_changes_nothing(self, client, user):
        secret = enable(user)
        setup_post(client)
        assert secret_of(user) == secret
        assert totp.is_enabled(user)

    def test_confirm_turns_on_and_makes_recovery_codes(self, client, user):
        setup_post(client)
        response = confirm_post(client, code_for(secret_of(user)))
        assert response.url == reverse("account:settings_security")
        assert totp.is_enabled(user)
        assert recovery.status(user)["enabled"]
        assert "recovery_new_codes" in client.session
        text = " ".join(msgs(response))
        assert "Authenticator app turned on. Other devices were signed out." in text
        assert "Save your new recovery codes below." in text
        page = client.get(reverse("account:settings_security"))
        assert page.context["new_codes"] and len(page.context["new_codes"]) == 10

    def test_confirm_keeps_existing_recovery_codes(self, client, user):
        codes = recovery.generate(user)
        setup_post(client)
        response = confirm_post(client, code_for(secret_of(user)))
        assert "recovery_new_codes" not in client.session
        assert "Save your new" not in " ".join(msgs(response))
        assert recovery.verify_and_consume("maya", codes[0]) is not None

    def test_confirm_signs_out_other_devices_not_this_one(self, client, user):
        from django.test import Client

        elsewhere = Client()
        elsewhere.force_login(user)
        setup_post(client)
        confirm_post(client, code_for(secret_of(user)))
        assert elsewhere.get(reverse("account:settings_security")).status_code == 302
        assert client.get(reverse("account:settings_security")).status_code == 200

    def test_confirm_wrong_code(self, client, user):
        setup_post(client)
        response = confirm_post(client, "000000")
        assert response.status_code == 400
        assert (
            "That code didn't work."
            in response.context["totp_confirm_form"].non_field_errors()
        )
        assert not totp.is_enabled(user)
        assert response.context["totp_setup"] is not None

    def test_confirm_without_setup(self, client, user):
        assert confirm_post(client, "123456").status_code == 400
        assert not totp.is_enabled(user)

    def test_confirm_throttled(self, client, user):
        setup_post(client)
        for _ in range(5):
            confirm_post(client, "000000")
        response = confirm_post(client, code_for(secret_of(user)))
        assert response.status_code == 429
        assert not totp.is_enabled(user)

    def test_confirm_replayed_code_after_disable_is_rejected(self, client, user):
        setup_post(client)
        code = code_for(secret_of(user))
        confirm_post(client, code)
        # same key, same step: a code is only good once
        assert not totp.verify(user, code)

    def test_cancel_deletes_pending(self, client, user):
        setup_post(client)
        response = client.post(reverse("account:totp_cancel"))
        assert response.url == reverse("account:settings_security")
        assert not TOTPDevice.objects.exists()

    def test_cancel_keeps_a_device_that_is_on(self, client, user):
        enable(user)
        client.post(reverse("account:totp_cancel"))
        assert totp.is_enabled(user)

    def test_status_page_when_on(self, client, user):
        enable(user)
        response = client.get(reverse("account:settings_security"))
        assert response.context["totp"]["enabled"] is True
        assert response.context["totp"]["confirmed_at"]
        assert response.context["totp_setup"] is None

    def test_disable_with_totp_code(self, client, user):
        from django.test import Client

        secret = enable(user)
        codes = recovery.generate(user)
        elsewhere = Client()
        elsewhere.force_login(user)
        response = disable_post(client, code_for(secret))
        assert response.url == reverse("account:settings_security")
        assert not totp.is_enabled(user)
        assert "Authenticator app turned off. Other devices were signed out." in msgs(
            response
        )
        assert recovery.status(user)["remaining"] == len(codes)
        assert elsewhere.get(reverse("account:settings_security")).status_code == 302

    def test_disable_with_recovery_code(self, client, user):
        enable(user)
        codes = recovery.generate(user)
        assert disable_post(client, codes[0]).status_code == 302
        assert not totp.is_enabled(user)

    def test_disable_wrong_password(self, client, user):
        secret = enable(user)
        response = disable_post(client, code_for(secret), password="nope")
        assert response.status_code == 400
        assert totp.is_enabled(user)

    def test_disable_wrong_code(self, client, user):
        enable(user)
        response = disable_post(client, "000000")
        assert response.status_code == 400
        assert totp.is_enabled(user)
        assert (
            "That code didn't work."
            in response.context["totp_disable_form"].non_field_errors()
        )

    def test_disable_throttled(self, client, user):
        secret = enable(user)
        for _ in range(5):
            disable_post(client, "000000")
        assert disable_post(client, code_for(secret)).status_code == 429
        assert totp.is_enabled(user)

    def test_disable_when_off_is_a_noop(self, client, user):
        assert disable_post(client, "000000").status_code == 302

    def test_other_users_device_is_untouched(self, client, user, other):
        enable(other)
        setup_post(client)
        confirm_post(client, code_for(secret_of(user)))
        disable_post(client, code_for(secret_of(user), STEP + 1))
        assert totp.is_enabled(other)

    def test_query_count_is_flat(self, client, user, django_assert_max_num_queries):
        enable(user)
        client.get(reverse("account:settings_security"))
        with django_assert_max_num_queries(25):
            client.get(reverse("account:settings_security"))


@pytest.mark.django_db
class TestRecover:
    def recover(self, client, code, username="maya"):
        return client.post(
            reverse("account:recover"),
            {
                "username": username,
                "code": code,
                "new_password1": "An0ther-Passw0rd!",
                "new_password2": "An0ther-Passw0rd!",
            },
        )

    def test_label(self, client):
        content = client.get(reverse("account:recover")).content.decode()
        assert "Recovery or authenticator code" in content

    def test_totp_code_resets_and_keeps_2fa(self, client, user):
        secret = enable(user)
        response = self.recover(client, code_for(secret))
        assert response.status_code == 302
        user.refresh_from_db()
        assert user.check_password("An0ther-Passw0rd!")
        assert totp.is_enabled(user)

    def test_totp_code_replay(self, client, user):
        secret = enable(user)
        code = code_for(secret)
        self.recover(client, code)
        client.post(reverse("account:logout"))
        assert self.recover(client, code).status_code == 200

    def test_totp_code_for_user_without_2fa_fails(self, client, user):
        assert self.recover(client, "123456").status_code == 200
        user.refresh_from_db()
        assert user.check_password(PASSWORD)

    def test_recovery_code_still_works_with_2fa_on(self, client, user):
        enable(user)
        codes = recovery.generate(user)
        assert self.recover(client, codes[0]).status_code == 302
        assert totp.is_enabled(user)

    def test_wrong_totp_is_throttled(self, client, user):
        enable(user)
        for _ in range(5):
            self.recover(client, "000000")
        assert self.recover(client, "000000").status_code == 429


@pytest.mark.django_db
class TestOperators:
    def test_reset_password_remove_2fa(self, user):
        enable(user)
        call_command(
            "reset_password",
            "maya",
            "--remove-2fa",
            stderr=io.StringIO(),
            stdout=io.StringIO(),
        )
        assert not TOTPDevice.objects.exists()

    def test_reset_password_keeps_2fa_by_default(self, user):
        enable(user)
        call_command(
            "reset_password", "maya", stderr=io.StringIO(), stdout=io.StringIO()
        )
        assert totp.is_enabled(user)

    def test_admin_action_is_superuser_only(self, client, user, other):
        enable(user)
        staff = User.objects.create_user("staff", password=PASSWORD, is_staff=True)
        from django.contrib.auth.models import Permission

        staff.user_permissions.set(
            Permission.objects.filter(codename__in=["view_user", "change_user"])
        )
        client.force_login(staff)
        url = reverse("admin:auth_user_changelist")
        data = {"action": "remove_totp", "_selected_action": [user.pk]}
        assert client.post(url, data).status_code in (200, 302)
        assert totp.is_enabled(user)

    def test_admin_action_removes_device_and_list_column(self, client, user):
        enable(user)
        boss = User.objects.create_superuser("boss", password=PASSWORD)
        client.force_login(boss)
        url = reverse("admin:auth_user_changelist")
        page = client.get(url)
        assert "column-two_factor" in page.content.decode()
        response = client.post(
            url, {"action": "remove_totp", "_selected_action": [user.pk]}
        )
        assert response.status_code == 302
        assert not TOTPDevice.objects.exists()

    def test_seed_demo_turns_on_2fa_for_lee(self, settings):
        settings.DEBUG = True
        out = io.StringIO()
        call_command("seed_demo", stdout=out)
        lee = User.objects.get(username="lee")
        assert totp.is_enabled(lee)
        assert not totp.is_enabled(User.objects.get(username="maya"))
        text = out.getvalue()
        assert "Authenticator key for lee:" in text
        assert "otpauth://totp/Relay:lee" in text

"""Production release: healthz, client IP, throttles, settings and checks."""

import os
import runpy
from pathlib import Path
from unittest import mock

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.checks import run_checks
from django.test import RequestFactory, override_settings
from django.urls import reverse

from account.views import SIGNUP_LIMIT
from chat.channels import consumers
from chat.models import Room
from chat.tests import make_communicator
from core.clientip import client_ip

User = get_user_model()
SETTINGS = Path(__file__).resolve().parent.parent / "realtime_chat" / "settings.py"
PASSWORD = "s3cure-Passw0rd!"


def load_settings(**env):
    """Run settings.py as a fresh module under the given environment."""
    clean = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("DJANGO_", "RELAY_", "REDIS_", "DATABASE_", "SQLITE_"))
    }
    clean.update({"DJANGO_SECRET_KEY": "x", "DJANGO_ALLOWED_HOSTS": "chat.test"})
    clean.update(env)
    with mock.patch.dict(os.environ, clean, clear=True):
        return runpy.run_path(str(SETTINGS))


@pytest.mark.django_db
class TestHealthz:
    def test_ok_without_login(self, client):
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json() == {
            "status": "ok",
            "version": "dev",
            "db": "ok",
            "redis": "disabled",
        }
        assert response["Cache-Control"] == "no-store"

    @override_settings(RELAY_VERSION="1.2.3")
    def test_reports_the_version(self, client):
        assert client.get("/healthz").json()["version"] == "1.2.3"

    def test_database_down_is_503_with_one_warning_line(self, client, caplog):
        with mock.patch("core.views.connection.cursor", side_effect=Exception("x")):
            response = client.get("/healthz")
        assert response.status_code == 503
        assert response.json()["db"] == "error"
        records = [r for r in caplog.records if r.name == "core.views"]
        assert len(records) == 1
        assert records[0].levelname == "WARNING"
        assert records[0].exc_info is None

    def test_result_is_reused_for_a_few_seconds(self, client):
        from core import views

        assert client.get("/healthz").status_code == 200
        with mock.patch("core.views.connection.cursor", side_effect=Exception("x")):
            assert client.get("/healthz").status_code == 200  # cached
            views._health["at"] -= views.HEALTH_CACHE_SECONDS + 1
            assert client.get("/healthz").status_code == 503

    @override_settings(REDIS_URL="redis://127.0.0.1:1/0")
    def test_redis_down_is_503(self, client):
        response = client.get("/healthz")
        assert response.status_code == 503
        assert response.json()["redis"] == "error"
        assert response.json()["db"] == "ok"


@pytest.mark.django_db
class TestVersionLabel:
    @override_settings(RELAY_VERSION="9.9.9")
    def test_settings_footer_shows_the_version(self, client):
        client.force_login(User.objects.create_user("maya", password="pw"))
        html = client.get(reverse("account:settings_profile")).content.decode()
        assert "Relay 9.9.9" in html


class TestClientIp:
    def request(self, **meta):
        return RequestFactory().get("/", **meta)

    def test_uses_the_peer_address_by_default(self):
        request = self.request(REMOTE_ADDR="10.0.0.2", HTTP_CF_CONNECTING_IP="1.2.3.4")
        assert client_ip(request) == "10.0.0.2"

    @override_settings(TRUST_CLOUDFLARE=True)
    def test_uses_cloudflare_header_from_a_trusted_peer(self):
        for peer in ("127.0.0.1", "172.18.0.1", "::1"):
            request = self.request(REMOTE_ADDR=peer, HTTP_CF_CONNECTING_IP="1.2.3.4")
            assert client_ip(request) == "1.2.3.4"

    @override_settings(TRUST_CLOUDFLARE=True)
    def test_header_from_another_peer_is_ignored(self):
        request = self.request(
            REMOTE_ADDR="203.0.113.9", HTTP_CF_CONNECTING_IP="1.2.3.4"
        )
        assert client_ip(request) == "203.0.113.9"

    @override_settings(TRUST_CLOUDFLARE=True, TRUSTED_PROXIES=["192.168.1.0/24"])
    def test_trusted_proxies_are_configurable(self):
        inside = self.request(
            REMOTE_ADDR="192.168.1.5", HTTP_CF_CONNECTING_IP="1.2.3.4"
        )
        outside = self.request(REMOTE_ADDR="127.0.0.1", HTTP_CF_CONNECTING_IP="1.2.3.4")
        assert client_ip(inside) == "1.2.3.4"
        assert client_ip(outside) == "127.0.0.1"

    @override_settings(TRUST_CLOUDFLARE=True)
    def test_malformed_header_falls_back(self):
        request = self.request(REMOTE_ADDR="127.0.0.1", HTTP_CF_CONNECTING_IP="nope")
        assert client_ip(request) == "127.0.0.1"

    @override_settings(TRUST_CLOUDFLARE=True)
    def test_never_trusts_x_forwarded_for(self):
        request = self.request(REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="6.6.6.6")
        assert client_ip(request) == "127.0.0.1"


@pytest.mark.django_db
class TestLoginThrottle:
    def post(self, client, username, password, **extra):
        return client.post(
            reverse("account:login"),
            {"username": username, "password": password},
            **extra,
        )

    def test_account_is_locked_after_five_failures(self, client):
        User.objects.create_user("maya", password=PASSWORD)
        for i in range(5):
            # a different address each time: only the account limit applies
            self.post(client, "maya", "wrong", REMOTE_ADDR=f"10.0.0.{i}")
        # the right password is refused too, with the same generic message
        response = self.post(client, "maya", PASSWORD, REMOTE_ADDR="10.0.1.1")
        assert response.status_code == 200
        assert "Please check your credentials." in response.content.decode()
        assert "_auth_user_id" not in client.session

    def test_spelling_variants_share_one_counter(self, client):
        User.objects.create_user("maya", password=PASSWORD)
        for name in ("Maya", "MAYA ", " maya", "maYa", "maya"):
            self.post(client, name, "wrong", REMOTE_ADDR="10.0.0.1")
        response = self.post(client, "maya", PASSWORD, REMOTE_ADDR="10.0.0.2")
        assert "_auth_user_id" not in client.session
        assert "Please check your credentials." in response.content.decode()

    def test_one_accounts_failures_do_not_block_others_on_the_address(self, client):
        User.objects.create_user("maya", password=PASSWORD)
        User.objects.create_user("arjun", password=PASSWORD)
        for _ in range(5):
            self.post(client, "maya", "wrong", REMOTE_ADDR="10.0.0.9")
        response = self.post(client, "arjun", PASSWORD, REMOTE_ADDR="10.0.0.9")
        assert response.status_code == 302

    def test_address_is_locked_after_twenty_failures(self, client):
        User.objects.create_user("maya", password=PASSWORD)
        for i in range(20):
            self.post(client, f"ghost{i}", "wrong", REMOTE_ADDR="10.0.0.9")
        response = self.post(client, "maya", PASSWORD, REMOTE_ADDR="10.0.0.9")
        assert "_auth_user_id" not in client.session
        assert "Please check your credentials." in response.content.decode()
        # another address is fine
        assert (
            self.post(client, "maya", PASSWORD, REMOTE_ADDR="10.0.0.10").status_code
            == 302
        )

    def test_successful_logins_do_not_count(self, client):
        User.objects.create_user("maya", password=PASSWORD)
        for _ in range(8):
            assert self.post(client, "maya", PASSWORD).status_code == 302
            client.post(reverse("account:logout"))

    def test_window_expires(self, client):
        from core import ratelimit

        key = "login:user:maya"
        for _ in range(5):
            ratelimit.record(key, 900, now=1000.0)
        assert ratelimit.exceeded(key, 5, 900, now=1899.0)
        assert not ratelimit.exceeded(key, 5, 900, now=1900.0)


@pytest.mark.django_db
class TestAdminLoginThrottle:
    """The admin has no sign-in of its own: /admin/login/ hands over to the
    site's (see account/admin.py), so the same limits apply."""

    def post(self, client, username, password, **extra):
        return client.post(
            reverse("account:login"),
            {"username": username, "password": password, "next": "/admin/"},
            **extra,
        )

    def test_correct_password_is_refused_after_the_limit(self, client):
        User.objects.create_superuser("boss", password=PASSWORD)
        for i in range(5):
            self.post(client, "boss", "wrong", REMOTE_ADDR=f"10.0.0.{i}")
        response = self.post(client, "boss", PASSWORD, REMOTE_ADDR="10.0.1.1")
        assert response.status_code == 200
        assert "_auth_user_id" not in client.session

    def test_failures_there_and_on_the_site_share_the_counter(self, client):
        User.objects.create_superuser("boss", password=PASSWORD)
        for _ in range(3):
            self.post(client, "boss", "wrong")
        for _ in range(2):
            client.post(
                reverse("account:login"), {"username": "boss", "password": "wrong"}
            )
        response = self.post(client, "boss", PASSWORD)
        assert "_auth_user_id" not in client.session
        assert response.status_code == 200

    def test_correct_password_still_signs_in_below_the_limit(self, client):
        User.objects.create_superuser("boss", password=PASSWORD)
        self.post(client, "boss", "wrong")
        assert self.post(client, "boss", PASSWORD).status_code == 302


@pytest.mark.django_db
class TestSignupThrottle:
    def post(self, client, n, **extra):
        return client.post(
            reverse("account:signup"),
            {
                "username": f"user{n}",
                "first_name": "A",
                "last_name": "B",
                "email": f"u{n}@example.com",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
            **extra,
        )

    def test_sixth_attempt_from_an_address_is_refused(self, client):
        assert SIGNUP_LIMIT == 5
        for n in range(SIGNUP_LIMIT):
            assert self.post(client, n, REMOTE_ADDR="10.0.0.5").status_code == 302
            client.post(reverse("account:logout"))
        response = self.post(client, SIGNUP_LIMIT, REMOTE_ADDR="10.0.0.5")
        assert response.status_code == 429
        assert "Too many attempts" in response.content.decode()
        assert not User.objects.filter(username=f"user{SIGNUP_LIMIT}").exists()

    def test_another_address_is_unaffected(self, client):
        for n in range(SIGNUP_LIMIT):
            self.post(client, n, REMOTE_ADDR="10.0.0.5")
            client.post(reverse("account:logout"))
        assert self.post(client, 99, REMOTE_ADDR="10.0.0.6").status_code == 302


@pytest.mark.django_db(transaction=True)
class TestSocketWriteThrottle:
    @pytest.fixture
    def maya(self, db):
        return User.objects.create_user("maya", password="pw")

    @pytest.fixture
    def room(self, maya):
        room = Room.objects.create(name="solo", type=Room.RoomTypes.PRIVATE)
        room.members.add(maya)
        return room

    async def test_flood_gets_429_then_the_socket_closes(self, maya, room):
        socket = make_communicator(room.id, maya)
        assert (await socket.connect())[0]
        for i in range(consumers.WRITE_LIMIT):
            await socket.send_json_to({"type": "save_message", "message": f"m{i}"})
            assert (await socket.receive_json_from())["type"] == "save_message"

        await socket.send_json_to({"type": "save_message", "message": "too many"})
        frame = await socket.receive_json_from()
        assert (frame["type"], frame["code"], frame["message"]) == (
            "error",
            429,
            "Slow down",
        )
        assert frame["for"] == "save_message"

        for _ in range(consumers.FLOOD_STRIKES):
            await socket.send_json_to({"type": "save_message", "message": "again"})
        closed = None
        while closed is None:
            output = await socket.receive_output(timeout=2)
            if output["type"] == "websocket.close":
                closed = output["code"]
        assert closed == consumers.CloseCode.RATE_LIMITED

    async def test_other_frames_are_not_throttled(self, maya, room):
        socket = make_communicator(room.id, maya)
        assert (await socket.connect())[0]
        for _ in range(consumers.WRITE_LIMIT + 5):
            await socket.send_json_to({"type": "typing"})
        await socket.send_json_to({"type": "save_message", "message": "ok"})
        frames = []
        while not frames or frames[-1]["type"] != "save_message":
            frames.append(await socket.receive_json_from())
        assert frames[-1]["message"] == "ok"
        assert not [f for f in frames if f["type"] == "error"]
        await socket.disconnect()


class TestProductionSettings:
    def test_defaults(self):
        s = load_settings()
        assert s["SECURE_HSTS_SECONDS"] == 3600
        assert s["SECURE_SSL_REDIRECT"] is True
        assert s["SECURE_REDIRECT_EXEMPT"] == [r"^healthz$"]
        assert s["SECURE_REFERRER_POLICY"] == "same-origin"
        assert s["SESSION_COOKIE_AGE"] == 14 * 24 * 3600
        assert s["ADMIN_PATH"] == "admin/"
        assert s["LOGGING"]["root"]["level"] == "WARNING"
        assert s["LOGGING"]["loggers"]["django.request"]["level"] == "ERROR"
        assert s["MIDDLEWARE"][1] == "whitenoise.middleware.WhiteNoiseMiddleware"

    def test_environment_overrides(self):
        s = load_settings(
            DJANGO_SECURE_HSTS_SECONDS="31536000",
            DJANGO_SECURE_SSL_REDIRECT="false",
            DJANGO_SESSION_COOKIE_AGE="3600",
            DJANGO_ADMIN_PATH="/office-7/",
            DJANGO_CSRF_TRUSTED_ORIGINS="https://chat.test",
            RELAY_VERSION="2.0.0",
            RELAY_TRUST_CLOUDFLARE="true",
        )
        assert s["SECURE_HSTS_SECONDS"] == 31536000
        assert s["SECURE_SSL_REDIRECT"] is False
        assert s["SESSION_COOKIE_AGE"] == 3600
        assert s["ADMIN_PATH"] == "office-7/"
        assert s["CSRF_TRUSTED_ORIGINS"] == ["https://chat.test"]
        assert s["RELAY_VERSION"] == "2.0.0"
        assert s["TRUST_CLOUDFLARE"] is True

    def test_debug_has_no_production_hardening(self):
        s = load_settings(DJANGO_DEBUG="true")
        assert "SECURE_SSL_REDIRECT" not in s
        assert "whitenoise" not in " ".join(s["MIDDLEWARE"])

    def test_postgres_connections_are_not_kept_open_by_default(self):
        url = "postgres://u:p@h/db"
        assert (
            load_settings(DATABASE_URL=url)["DATABASES"]["default"]["CONN_MAX_AGE"] == 0
        )
        s = load_settings(DATABASE_URL=url, DJANGO_CONN_MAX_AGE="60")
        assert s["DATABASES"]["default"]["CONN_MAX_AGE"] == 60

    def test_sqlite_uses_wal(self):
        db = load_settings()["DATABASES"]["default"]
        assert db["ENGINE"] == "django.db.backends.sqlite3"
        assert "journal_mode=WAL" in db["OPTIONS"]["init_command"]
        assert "synchronous=NORMAL" in db["OPTIONS"]["init_command"]

    def test_database_url_switches_to_postgres(self):
        db = load_settings(
            DATABASE_URL="postgres://relay:p%40ss@db.internal:5433/relaydb?sslmode=require"
        )["DATABASES"]["default"]
        assert db["ENGINE"] == "django.db.backends.postgresql"
        assert (db["NAME"], db["USER"], db["PASSWORD"]) == ("relaydb", "relay", "p@ss")
        assert (db["HOST"], db["PORT"]) == ("db.internal", "5433")
        assert db["OPTIONS"] == {"sslmode": "require"}
        assert "transaction_mode" not in db["OPTIONS"]

    def test_database_url_must_be_postgres(self):
        from django.core.exceptions import ImproperlyConfigured

        with pytest.raises(ImproperlyConfigured):
            load_settings(DATABASE_URL="mysql://x@y/z")

    def test_redis_socket_timeout_exceeds_the_blocking_pop(self):
        """Regression: redis-py 8 times a socket read out after 5 s, the same
        as channels_redis' blocking pop, so idle sockets hit TimeoutError."""
        s = load_settings(REDIS_URL="redis://redis:6379/0")
        [host] = s["CHANNEL_LAYERS"]["default"]["CONFIG"]["hosts"]
        assert host["address"] == "redis://redis:6379/0"
        assert host["socket_timeout"] == 10
        assert s["CACHES"]["default"]["OPTIONS"]["socket_timeout"] == 10

    def test_channel_layer_pool_allows_a_burst_of_async_sockets(self):
        """Regression (P13): redis-py's default pool of 100 raised "Too many
        connections" when ~150 async sockets closed at once."""
        s = load_settings(REDIS_URL="redis://redis:6379/0")
        [host] = s["CHANNEL_LAYERS"]["default"]["CONFIG"]["hosts"]
        assert host["max_connections"] == 1000


class TestContentSecurityPolicy:
    def test_header_is_set_in_production_settings(self):
        s = load_settings()
        assert "core.middleware.ContentSecurityPolicyMiddleware" in s["MIDDLEWARE"]
        policy = s["CONTENT_SECURITY_POLICY"]
        for part in (
            "default-src 'self'",
            "frame-ancestors 'none'",
            "form-action 'self'",
        ):
            assert part in policy
        assert "unsafe-inline" not in policy and "unsafe-eval" not in policy

    def test_policy_can_be_overridden(self):
        assert (
            load_settings(DJANGO_CSP="default-src 'none'")["CONTENT_SECURITY_POLICY"]
            == "default-src 'none'"
        )

    def test_middleware_adds_the_header(self, client):
        with override_settings(
            MIDDLEWARE=settings.MIDDLEWARE
            + ["core.middleware.ContentSecurityPolicyMiddleware"],
            CONTENT_SECURITY_POLICY="default-src 'self'",
        ):
            response = client.get("/healthz")
        assert response["Content-Security-Policy"] == "default-src 'self'"

    def test_no_debug_header_in_development(self):
        s = load_settings(DJANGO_DEBUG="true")
        assert "CONTENT_SECURITY_POLICY" not in s

    def test_templates_have_no_inline_scripts_or_styles(self):
        """The policy forbids them. (The DEBUG-only style guide is exempt.)"""
        import re

        root = Path(__file__).resolve().parent.parent
        offenders = []
        for path in root.glob("*/templates/**/*.html"):
            if path.name == "styleguide.html":
                continue
            text = path.read_text()
            if re.search(
                r"<script(?![^>]*\bsrc=)(?![^>]*json)[^>]*>", text, re.IGNORECASE
            ):
                offenders.append(f"{path.name}: inline script")
            if re.search(r"<style\b|\sstyle=|\son[a-z]+=\"", text, re.IGNORECASE):
                offenders.append(f"{path.name}: inline style or handler")
        assert not offenders


class TestSystemChecks:
    def ids(self):
        return {m.id for m in run_checks()}

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["*"])
    def test_wildcard_allowed_hosts_is_an_error(self):
        assert "relay.E001" in self.ids()

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["chat.test"])
    def test_warns_without_csrf_trusted_origins(self):
        with override_settings(CSRF_TRUSTED_ORIGINS=[]):
            assert "relay.W001" in self.ids()
        with override_settings(CSRF_TRUSTED_ORIGINS=["https://chat.test"]):
            assert "relay.W001" not in self.ids()

    @override_settings(DEBUG=False, TRUST_CLOUDFLARE=False)
    def test_deploy_check_warns_about_a_shared_client_address(self):
        ids = {m.id for m in run_checks(include_deployment_checks=True)}
        assert "relay.W002" in ids

    @override_settings(DEBUG=False, TRUST_CLOUDFLARE=True)
    def test_no_client_address_warning_when_cloudflare_is_trusted(self):
        ids = {m.id for m in run_checks(include_deployment_checks=True)}
        assert "relay.W002" not in ids

    @override_settings(DEBUG=True, ALLOWED_HOSTS=["*"])
    def test_debug_is_not_checked(self):
        assert not {i for i in self.ids() if i.startswith("relay.")}


@pytest.mark.skipif(
    not os.environ.get("RELAY_TEST_REDIS_URL"), reason="needs a Redis server"
)
class TestRedisChannelLayerIdle:
    async def test_idle_receive_does_not_time_out(self):
        """Regression: an idle `receive` (blocking pop of 5 s) raised
        redis TimeoutError with redis-py 8's default socket timeout."""
        import asyncio

        from channels_redis.core import RedisChannelLayer

        s = load_settings(REDIS_URL=os.environ["RELAY_TEST_REDIS_URL"])
        layer = RedisChannelLayer(**s["CHANNEL_LAYERS"]["default"]["CONFIG"])
        channel = await layer.new_channel()
        try:
            await asyncio.wait_for(layer.receive(channel), timeout=7)
        except asyncio.TimeoutError:
            pass  # no message arrived: fine, no redis TimeoutError either
        await layer.flush()

"""
Django settings for realtime_chat project.

Configuration is read from environment variables so the same code runs in
development, CI and production. See `.env.example` and `docs/setup.md`.
"""

import importlib.util
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [
        item.strip()
        for item in os.environ.get(name, default).split(",")
        if item.strip()
    ]


def env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def database_from_url(url):
    """Django DATABASES entry for a postgres:// URL (DATABASE_URL)."""
    from urllib.parse import parse_qsl, unquote, urlsplit

    parts = urlsplit(url)
    if parts.scheme not in {"postgres", "postgresql"}:
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured("DATABASE_URL must start with postgres://")
    config = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parts.path.lstrip("/")),
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": unquote(parts.hostname or ""),
        "PORT": str(parts.port or ""),
        "CONN_MAX_AGE": env_int("DJANGO_CONN_MAX_AGE", 0),
        "OPTIONS": dict(parse_qsl(parts.query)),
    }
    return config


def load_dotenv(path):
    """Load KEY=VALUE pairs from a .env file without overriding the environment."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


load_dotenv(BASE_DIR / ".env")

DEBUG = env_bool("DJANGO_DEBUG", default=False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DEBUG is off.")
    SECRET_KEY = "django-insecure-development-only-key"

# Key for hashing recovery codes (account/recovery.py). Optional: without it
# one is derived from SECRET_KEY, so rotating SECRET_KEY then invalidates
# every recovery code. Set it to keep codes valid across a rotation.
RECOVERY_CODE_KEY = os.environ.get("DJANGO_RECOVERY_CODE_KEY", "")

# Authenticator app (account/totp.py). TOTP_KEYS: Fernet keys, comma-separated;
# the first encrypts, all decrypt (rotation). Empty: one is derived from
# SECRET_KEY, so rotating SECRET_KEY then makes stored keys unreadable.
TOTP_KEYS = env_list("DJANGO_TOTP_KEY", "")
TOTP_ISSUER = os.environ.get("RELAY_TOTP_ISSUER", "Relay") or "Relay"

ALLOWED_HOSTS = env_list(
    "DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]" if DEBUG else ""
)
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")


# Application definition

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    "core.apps.CoreConfig",
    "chat.apps.ChatConfig",
    "account.apps.AccountConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

if not DEBUG and importlib.util.find_spec("whitenoise") is not None:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

# Django Debug Toolbar: development only, and only when it is installed.
# https://django-debug-toolbar.readthedocs.io/en/latest/installation.html
ENABLE_DEBUG_TOOLBAR = (
    DEBUG
    and env_bool("DJANGO_DEBUG_TOOLBAR", default=True)
    and importlib.util.find_spec("debug_toolbar") is not None
)
if ENABLE_DEBUG_TOOLBAR:
    INSTALLED_APPS.append("debug_toolbar")
    MIDDLEWARE.append("debug_toolbar.middleware.DebugToolbarMiddleware")
    INTERNAL_IPS = ["127.0.0.1", "::1"]

ROOT_URLCONF = "realtime_chat.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.ui",
                "core.context_processors.release",
            ],
        },
    },
]

WSGI_APPLICATION = "realtime_chat.wsgi.application"
ASGI_APPLICATION = "realtime_chat.asgi.application"


# Database

# SQLite by default (a file; SQLITE_PATH moves it). DATABASE_URL=postgres://...
# switches to PostgreSQL.

if os.environ.get("DATABASE_URL"):
    DATABASES = {"default": database_from_url(os.environ["DATABASE_URL"])}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("SQLITE_PATH", BASE_DIR / "db.sqlite3"),
            "OPTIONS": {
                # Wait up to 5 s for a write lock instead of failing at once
                # with "database is locked" when sockets and requests write
                # together.
                "timeout": 5,
                # IMMEDIATE transactions take the write lock up front, so a
                # read-then-write (update_or_create) waits instead of failing
                # when it can't upgrade its read lock.
                "transaction_mode": "IMMEDIATE",
                # WAL: readers don't block the writer and the other way
                # round; NORMAL sync is safe with WAL (a power cut can lose
                # the last commits, never corrupt the file).
                "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            },
        }
    }


# Password validation

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Django Channels
# https://channels.readthedocs.io/en/stable/topics/channel_layers.html

REDIS_URL = os.environ.get("REDIS_URL")
# redis-py 8 times a socket read out after 5 s by default, the same as the
# blocking pop channels_redis waits on, so idle sockets got TimeoutErrors.
# Keep the socket timeout above that wait.
REDIS_SOCKET_TIMEOUT = 10
# redis-py's pool raises "Too many connections" past 100 by default. Async
# consumers run their channel-layer calls concurrently, so a burst (e.g. many
# tabs closing at once) needs more; Redis itself allows 10,000 clients.
REDIS_MAX_CONNECTIONS = 1000
if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [
                    {
                        "address": REDIS_URL,
                        "socket_timeout": REDIS_SOCKET_TIMEOUT,
                        "max_connections": REDIS_MAX_CONNECTIONS,
                    }
                ]
            },
        },
    }
    # Shared cache, so per-user limits (e.g. reactions) hold across processes.
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "OPTIONS": {"socket_timeout": REDIS_SOCKET_TIMEOUT},
        },
    }
else:
    CHANNEL_LAYERS = {
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"},
    }


# Authentication

LOGIN_URL = "account:login"
LOGIN_REDIRECT_URL = "chat:chat"
LOGOUT_REDIRECT_URL = "account:login"

CSRF_FAILURE_VIEW = "core.views.csrf_failure"

SESSION_COOKIE_AGE = env_int("DJANGO_SESSION_COOKIE_AGE", 14 * 24 * 3600)

# Release label shown in Settings and /healthz; the image sets RELAY_VERSION.
RELAY_VERSION = os.environ.get("RELAY_VERSION", "dev")

# Behind Cloudflare, the visitor's address is in CF-Connecting-IP. Trust that
# header only when every request really comes through Cloudflare (the tunnel);
# anyone can send it otherwise. See core/clientip.py.
TRUST_CLOUDFLARE = env_bool("RELAY_TRUST_CLOUDFLARE", default=False)
# ...and only from these peers (addresses or CIDR ranges): the tunnel daemon
# on this host or the Docker network gateway. Any other peer's header is
# ignored.
TRUSTED_PROXIES = env_list("RELAY_TRUSTED_PROXIES", "127.0.0.1,::1,172.16.0.0/12")

# Admin at /<DJANGO_ADMIN_PATH>/ (default admin/); change it to keep the
# login page off the well-known address.
ADMIN_PATH = os.environ.get("DJANGO_ADMIN_PATH", "admin").strip("/") + "/"


# Security hardening outside development

if not DEBUG:
    SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", default=True)
    CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
    SECURE_CONTENT_TYPE_NOSNIFF = True
    # Hashed, compressed static file names (needs `collectstatic`, run at
    # image build); long-lived caching is then safe.
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        },
    }
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_REFERRER_POLICY = "same-origin"
    # HSTS can't be undone in browsers that saw it, so start short and raise
    # it (31536000 = one year) once HTTPS works everywhere (docs/deploy.md).
    SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS", 3600)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool(
        "DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", default=True
    )
    # Redirect http to https; the health check stays reachable over http.
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
    SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
    # Preload is a separate, permanent commitment; not made here.
    # Content Security Policy (core/middleware.py). Google Fonts are the only
    # outside host; there are no inline scripts or styles. Override the whole
    # policy with DJANGO_CSP.
    CONTENT_SECURITY_POLICY = os.environ.get(
        "DJANGO_CSP",
        "default-src 'self'; "
        "connect-src 'self' ws: wss:; "
        "img-src 'self' data:; "
        "style-src 'self' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    )
    MIDDLEWARE.append("core.middleware.ContentSecurityPolicyMiddleware")
    SILENCED_SYSTEM_CHECKS = ["security.W021"]

    LOGGING = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}
        },
        "handlers": {
            "console": {"class": "logging.StreamHandler", "formatter": "plain"}
        },
        "root": {"handlers": ["console"], "level": "WARNING"},
        "loggers": {
            "django.request": {"level": "ERROR"},
        },
    }

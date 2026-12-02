# Setup

## Requirements

- Python 3.12 or 3.13
- Optional: Redis 7, when running more than one server process
- Optional: Docker with Compose v2

## Local development

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # sets DJANGO_DEBUG=true for local work
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

`daphne` is the first entry in `INSTALLED_APPS`, so `runserver` starts the
ASGI server and serves both HTTP and WebSockets on http://localhost:8000.

## Docker

```sh
docker compose up --build
```

This starts the app with `DJANGO_DEBUG=true` and a Redis channel layer. The
SQLite database lives in the `sqlite-data` volume. On start the container runs
migrations, then seeds the [demo data](./demo-data.md) once (debug only).
`docker compose down -v` deletes the volume for a fresh start.

`docker-compose.yml` builds `Dockerfile.dev`: Python 3.12 slim with the
development requirements (`requirements-dev.txt`), the code copied in, and
`runserver` as the command. The production image is `Dockerfile`, which
installs only `requirements.txt` and runs Daphne. Use `docker-compose.prod.yml`
for production, as described in [deploy.md](./deploy.md).

## Environment variables

Settings read their values from the environment. A `.env` file in the project
root is loaded automatically; real environment variables take precedence.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DJANGO_DEBUG` | `false` | Debug mode. Turns on the debug toolbar when it is installed. |
| `DJANGO_SECRET_KEY` | dev key when debugging | Required when `DJANGO_DEBUG` is off. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` in debug, empty otherwise | Comma-separated host names. Also used to validate WebSocket origins. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | Comma-separated origins, e.g. `https://chat.example.com`. |
| `DJANGO_DEBUG_TOOLBAR` | `true` | Set to `false` to hide the toolbar while debugging. |
| `DJANGO_SECURE_COOKIES` | `true` | Secure session and CSRF cookies when not debugging. |
| `DJANGO_SECURE_SSL_REDIRECT` | `true` | When not debugging, redirect HTTP to HTTPS. `/healthz` is exempt. |
| `DJANGO_SECURE_HSTS_SECONDS` | `3600` | HSTS lifetime when not debugging. Raise it to `31536000` once HTTPS works everywhere (see [deploy.md](./deploy.md#raise-hsts-later)). |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | `true` | Whether the HSTS header covers subdomains. |
| `DJANGO_ADMIN_PATH` | `admin/` | URL prefix of the Django admin. Must end with `/`. |
| `DJANGO_SESSION_COOKIE_AGE` | `1209600` (14 days) | Session lifetime in seconds. |
| `DJANGO_RECOVERY_CODE_KEY` | unset | Key for hashing [recovery codes](./architecture.md#recovery-codes). Unset, the key is derived from `DJANGO_SECRET_KEY`, so rotating the secret key invalidates every code. Set it to a random value (`python3 -c "import secrets; print(secrets.token_urlsafe(50))"`) and keep it when you rotate `DJANGO_SECRET_KEY`. Setting or changing it invalidates the codes made under the old key. |
| `DJANGO_TOTP_KEY` | unset | Comma-separated Fernet keys that encrypt the [authenticator app](./architecture.md#authenticator-app) secrets. The first key encrypts and all keys decrypt, so you can rotate. Unset, one key is derived from `DJANGO_SECRET_KEY`, so rotating the secret key makes stored app secrets unreadable (those users sign in with recovery codes only). Generate a key with `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Keep an old key in the list while any stored secret still needs it. |
| `RELAY_TOTP_ISSUER` | `Relay` | The issuer name the authenticator app shows above the account name (the username). |
| `DJANGO_CONN_MAX_AGE` | `0` | Seconds a Postgres connection is kept open. `0` opens a new connection per request. Used only with `DATABASE_URL`; `60` is a common choice. |
| `DATABASE_URL` | unset | A `postgres://` (or `postgresql://`) URL. Switches the database from SQLite to Postgres. |
| `RELAY_VERSION` | `dev` | The release label shown in Settings and `/healthz`. The production image sets it. |
| `RELAY_TRUST_CLOUDFLARE` | `false` | Use the `CF-Connecting-IP` header as the client address, for rate limits, but only when the connecting peer is in `RELAY_TRUSTED_PROXIES`. Turn on behind Cloudflare. Without it, `check --deploy` warns (`relay.W002`). |
| `RELAY_TRUSTED_PROXIES` | `127.0.0.1,::1,172.16.0.0/12` | Comma-separated addresses or networks of the proxies (the tunnel daemon) whose `CF-Connecting-IP` header is believed. |
| `RELAY_HEALTH_HOST` | first `DJANGO_ALLOWED_HOSTS` entry | `Host` header that the container health check and `scripts/deploy.sh` send to `/healthz`. Must be in `DJANGO_ALLOWED_HOSTS`. |
| `DJANGO_CSP` | built-in policy | Full `Content-Security-Policy` header value. Replaces the built-in policy; set it to an empty value to turn the header off. See [Content Security Policy](#content-security-policy). |
| `REDIS_URL` | unset | Use the Redis channel layer and cache instead of the in-memory ones. |
| `DJANGO_SEED_DEMO` | `true` | Set to `false` to stop `seed_demo --if-debug` from loading [demo data](./demo-data.md). `seed_demo` also needs `DJANGO_DEBUG=true`: without it the command refuses to run. |
| `SQLITE_PATH` | `./db.sqlite3` | Location of the SQLite database file. |

The production variables that Compose reads from `.env` (`RELAY_IMAGE_OWNER`,
`REDIS_PASSWORD`, `POSTGRES_*`, `COMPOSE_PROFILES`, `BACKUP_DIR`,
`BACKUP_KEEP_DAYS`) are listed, with examples, in
[`.env.example`](../.env.example) and [deploy.md](./deploy.md#3-create-the-env-file).

## Production notes

- Set `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`.
- Run `python manage.py collectstatic`; files go to `staticfiles/`. When
  debug is off and `whitenoise` is installed, WhiteNoise serves them from the
  app, with hashed, compressed file names. The production image runs
  `collectstatic` at build time, so no separate static server is needed.
- Run the app with Daphne: `daphne -b 0.0.0.0 -p 8000 realtime_chat.asgi:application`.
  The production image does this as its command. For the full production
  setup (Cloudflare Tunnel, releases, backups), see [deploy.md](./deploy.md).
- Relay's system checks run with every `manage.py check`, and `check --deploy`
  includes them. They report an error when `ALLOWED_HOSTS` is `*` (`relay.E001`)
  or empty (`relay.E002`), and a warning when `DJANGO_CSRF_TRUSTED_ORIGINS` is
  empty (`relay.W001`). They are skipped in debug mode.
- Relay's system checks also include `relay.W002`, a warning in
  `check --deploy` when `RELAY_TRUST_CLOUDFLARE` is off.
- Logs go to standard output at `WARNING` and above; `django.request` logs
  at `ERROR`.
- Relay outside debug mode sends a `Content-Security-Policy` header (see
  [Content Security Policy](#content-security-policy)). The HTML templates use
  no inline scripts: the scripts that used to be inline are files under
  `static/`.
- Use `REDIS_URL` whenever more than one process serves WebSockets; the
  in-memory layer cannot pass messages between processes. Presence, typing
  and unread updates depend on it in the same way.
- Presence is stored in the database (`chat.Connection`), so all processes
  must share one database.
- The reaction rate limit (10 `react` frames per user in 5 seconds) is kept
  in the Django cache. When `REDIS_URL` is set, `settings.py` uses Redis for
  both the channel layer and the cache (`django.core.cache.backends.redis.RedisCache`),
  so every Daphne process shares one window per user. Without `REDIS_URL`,
  Django's default `LocMemCache` is used: it lives in each process's memory,
  which is fine for a single process (development, tests).
- The notification rate limits (see [Notifications](#notifications)) use the
  same cache, so they need Redis to be shared across processes in the same
  way.
- SQLite waits up to 5 seconds for a write lock and starts transactions in
  `IMMEDIATE` mode (`OPTIONS = {"timeout": 5, "transaction_mode":
  "IMMEDIATE"}` in `settings.py`), instead of failing with "database is
  locked" when sockets and requests write together. It also runs in WAL mode
  with `synchronous=NORMAL` (`init_command`), so readers and the writer don't
  block each other. A power cut can lose the last commits but can't corrupt
  the file. If marking a room read still hits a locked database, the server
  logs a warning and keeps the socket open; a reaction that hits one gets a
  `503` "Try again" error instead.
- Set `DATABASE_URL` to use PostgreSQL instead of SQLite. Only the database
  setting changes, and CI runs the test suite on both databases. See
  [deploy.md](./deploy.md#postgres-optional).
- Redis socket timeout is 10 seconds (the `REDIS_SOCKET_TIMEOUT` setting) for both the
  channel layer and the cache. redis-py 8 uses 5 seconds by default, the same
  as the blocking pop that `channels_redis` waits on, so an idle socket could
  get a `TimeoutError`. The timeout must stay above that wait.
- Sign-in, the admin sign-in and sign-up are rate limited. See
  [Rate limits](#rate-limits).
- Without `REDIS_URL`, each process keeps its own rate-limit counters, so the
  limits are per process, not per deployment. Set `REDIS_URL` for every limit to
  hold across processes.

## Notifications

Browser notifications need a secure context: HTTPS, or `localhost` /
`127.0.0.1` in development. Over plain HTTP on any other host, Settings →
Notifications shows "Needs HTTPS" and nothing is shown. They work only in
desktop browsers, and only while the chat page is open in a tab.

The limits (10 notifications per minute per recipient, 3 per minute per
sender, one per reaction every 5 minutes) are counted in the Django cache by
`core/ratelimit.py`. Set `REDIS_URL` when you run more than one process, so
every process shares the counts; with the per-process `LocMemCache` each
process counts on its own.

## Rate limits

Every limit uses the Django cache, so set `REDIS_URL` when you run more than
one process. Each limit is a sliding window; the details are in
[architecture.md](./architecture.md#rate-limits).

| Limit | Per | Result when exceeded |
| --- | --- | --- |
| Failed sign-ins: 5 in 15 minutes | Account (username, normalised: trimmed, lower case, spaces and underscores merged) | Sign-in refused with the usual "Please check your credentials." even for the right password |
| Failed sign-ins: 20 in 15 minutes | Client address | Same refusal, for every account from that address |
| Sign-up attempts: 10 in an hour | Client address | Form shows "Too many attempts. Please try again later." with HTTP `429` |
| Failed recovery-code resets: 5 in 15 minutes | Account (username, normalised as above) | Reset refused with HTTP `429` "Too many attempts. Please try again later." |
| Failed recovery-code resets: 20 in 15 minutes | Client address | Same refusal, for every account from that address |
| Write frames (`save_message`, `edit_message`, `delete_message`, `clear_room`): 20 in 10 seconds | User, across all sockets | Error frame `429` "Slow down". A socket that keeps sending is closed with `4429`; the page waits 10 seconds before it reconnects |

The admin sign-in (`DJANGO_ADMIN_PATH`) shares the sign-in counters, so a failure
on either page counts on both.

The client address is `REMOTE_ADDR`. The `CF-Connecting-IP` header replaces it
only when `RELAY_TRUST_CLOUDFLARE=true` **and** the connecting peer is in
`RELAY_TRUSTED_PROXIES` (default: loopback and `172.16.0.0/12`, the Docker bridge
range). `X-Forwarded-For` is never used.

## Content Security Policy

Outside debug mode the app sends:

```text
default-src 'self'; connect-src 'self' ws: wss:; img-src 'self' data:;
style-src 'self' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com;
frame-ancestors 'none'; base-uri 'self'; form-action 'self'
```

Google Fonts are the only outside host. Set `DJANGO_CSP` to replace the whole
policy, for example to add another host. An empty value sends no header.

## Upgrading

Run `python manage.py migrate` after pulling. Data migrations to know about:

| Migration | What it does |
| --- | --- |
| `account/0002_conform_usernames` | Renames usernames that break the [username rules](./screens.md#username-rules) to their closest valid form (`Lee.Chen` → `lee_chen`, `2fast` → `user_2fast`). Clashes get `_2`, `_3`…; valid names keep priority. Every rename is printed (`'Maya' -> 'maya_2'`), so tell those people their new username. It can't be undone; the old names exist only in that output |

`chat/0005_message_reply_to` adds `Message.reply_to` and its check
constraint. It changes no data, but on SQLite adding the constraint rebuilds
the message table once, so on a large database it takes a moment.

`chat/0006_reaction` creates the `chat_reaction` table for
[reactions](./data-model.md#chatreaction). It changes no data, but on SQLite
Django checks every foreign key in the database after the migration, which
takes about 1 second per 100,000 messages. Plan for that pause on a large
database.

`chat/0007_mention` creates the `chat_mention` table for
[mentions](./data-model.md#chatmention). `Message.mentions` is added to the
model state only, so the message table isn't rebuilt. It fills in nothing:
messages sent before the upgrade show no mentions and don't count towards
the "@" badge.

`chat/0008_membership_muted_at` adds `Membership.muted_at` (null: nobody is
muted after the upgrade). On SQLite it is a plain `ADD COLUMN`.
`account/0003_notification_preferences` adds the five `notify_*` fields to
`Preference`, all on, so existing users get every notification event; on
SQLite it rebuilds the small preference table.

`account/0004_recoverycode` creates the `account_recoverycode` table for
[recovery codes](./data-model.md#accountrecoverycode). It changes no data:
nobody has codes until they create a set. The Settings section "Password" is
now "Security" (`/account/settings/security/`); the old address redirects.
Set `DJANGO_RECOVERY_CODE_KEY` before you rotate `DJANGO_SECRET_KEY` (see the
[environment variables](#environment-variables)).

`account/0005_totpdevice` creates the `account_totpdevice` table for the
[authenticator app](./data-model.md#accounttotpdevice). It changes no data:
nobody has the second sign-in step until they turn it on. This release adds
three dependencies, so install `requirements.txt` again (or rebuild the image):
`pyotp`, `segno` and `cryptography`. Set `DJANGO_TOTP_KEY` before you rotate
`DJANGO_SECRET_KEY`, the same way as the recovery code key.

`chat/0009_message_action_kind` changes only the choices of `Message.kind`,
which now include `action` (`/me` messages). It changes no data and doesn't
rebuild the table on SQLite. Run it with the rest of the upgrade.

`chat/0010_room_color` adds `Room.color`, blank for every room, so groups keep
the palette accent until an admin picks a colour. It changes no data, but on
SQLite it rebuilds the small `chat_room` table once.

# Changelog

Changes are grouped by rework phase. Each phase lands as its own pull request
into `dev`, and a release takes `dev` into `master` (see
[docs/branching.md](./docs/branching.md)).

## Unreleased

## Phase C3: whispers

### Added
- Whispers: in a group, send a message that only you and the people you pick
  can see. Type `/whisper @name text` (`/whisper @a @b text` for several people),
  or press **Whisper** on someone's message to fill in `/whisper @name `. Put
  `/me` after the names to send an action, as in `/whisper @a /me waves`.
  Whispers are not for direct chats.
- Whisper mode: after a `/whisper` is delivered, a chip above the composer
  reads "Whispering to A, B" with a × button. Normal text goes to those people
  until you stop. Esc in an empty composer also stops.
- Replies to a whisper stay with the same people. The reply bar reads "Whisper
  reply to A, B".
- Whispers have a dashed box and a label line: "Whisper to A, B" for the
  sender, "Whisper to you, B" for a recipient. The room list previews a
  whisper as "Whisper: …", and search results show the label.
- Socket: `save_message` takes an optional `whisper_to` list of usernames. A
  refused whisper gets one of the fixed 400 errors in
  [websocket-protocol.md](./docs/websocket-protocol.md#whispers-whisper_to).
- JSON: every message carries `whisper_to` (`null` for normal messages, or a
  list of `{username, name}`). Room objects carry `last_whisper`, and search
  results carry `whisper_to`.
- Migration `chat/0011_message_whisper` adds `whisper` and `whisper_to` to
  `Message`, and the constraint `message_system_not_whisper`.
- Demo data: one whisper from `maya` to `arjun` in Design team.
- Notifications: the body of a whisper starts with "Whisper: ". Non-recipients
  get no notification.

### Changed
- Whispers never reach anyone outside the audience: no row, frame, unread or
  mention count, notification, typing, search hit, preview or receipt. Edits,
  deletes and reactions go to the audience only, and @mentions inside a whisper
  only match its recipients.
- Under a whisper, read receipts name the readers. "Seen by everyone" is not
  shown there.
- Typing isn't sent while you're in whisper mode, writing a whisper reply, or
  typing a line that starts with `/`.
- A `/word` that isn't a command is no longer sent as plain text. The
  composer keeps it and says "Unknown command /wisper. Start with // to send it
  as text." `//text` sends `/text`.
- A message that starts with `/whisper` but names nobody is refused on the
  server, so a mistyped command never shows its text to everyone.

### Fixed
- `/leave` in a group failed with HTTP 400 because it posted an empty
  multipart body. It now posts a URL-encoded form.

### Tests
- `chat/test_whispers.py` (73 tests): audience rules for every frame, inbox
  event, count, notification, mention, preview, search, history and receipt;
  the refusals; replies; the `/whisper` guard; and a re-added recipient.

## Phase C4: privacy

### Added
- Settings → Privacy with two switches, **Share read receipts** and **Show
  when I'm online** (migration `account/0006_privacy_preferences`). Both are
  reciprocal: hide yours and you don't see other people's.
- Read receipts: "Seen" under your newest message in a direct chat, and "Seen
  by N" / "Seen by everyone" in a group. New `seen` room frame, sent to the
  author's sockets only; "everyone" counts only members who can see the
  message and is never shown as "N of M".
- `GET /chat/rooms/<uuid>/receipt/` (`chat:room_receipt`) returns the current
  receipt, used after a delete and on reconnect.
- Demo users omar (hides receipts) and priya (hides online status).

### Changed
- Hidden online status removes you from other people's presence and shows you
  nobody online; changing it updates all your tabs through a fresh
  `presence_snapshot`.

## Sign-out closes the browser's other tabs

### Fixed
- Signing out in one tab now signs out that browser's other open tabs too.
  Before, their sockets stayed open with the old user and could still send
  messages. Each socket joins a group named by a hash of its session key;
  sign-out sends `session.revoked` there, so those tabs close with `4001`,
  reconnect, get `4401` and go to sign-in. Other browsers and devices stay
  signed in.

## Phase 13: async delivery

### Changed
- `ChatConsumer` and `InboxConsumer` are async. Database work runs in short
  sync calls; sending, group joins and every channel layer event handler no
  longer wait for the one thread Channels runs database work on, so a busy
  room doesn't delay other sockets' frames. Frame shapes, close codes, error
  texts and per-socket order are unchanged.
- A new message is saved in one call and its room frames go out before the
  second call works out everyone's counts and notifications.
- Edits and deletes send their room-list refreshes together instead of one
  blocking send per person.
- Typing frames no longer wait for the shared database thread: membership is
  kept in memory and re-checked every 5 seconds at most.
- Inbox group sends are bounded (20 at once across the process), and the
  channel layer's Redis pool allows 1,000 connections (`REDIS_MAX_CONNECTIONS`,
  redis-py's default is 100), so about 150 tabs closing at once no longer
  fail with "Too many connections". In such a burst a contact may still miss
  an offline `presence` frame now and then; the 30-second ping snapshot fixes
  it.
- Measured with 50 members, 2 tabs each and Redis: a new message reaches the
  other members' room sockets in about 16 ms instead of 70 ms (last room frame
  93 to 23 ms, last inbox frame 166 to about 125 ms); typing in another room
  while a big group sends @all arrives in about 18 ms instead of 149 ms.
  Queries per message are unchanged.

### Fixed
- A locked database right after a message was saved (marking the room read)
  closed the sender's socket and the message reached nobody live. It is now
  logged and the message is delivered.
- `mark_read` is monotonic: the sender's follow-up could move the read marker
  back past a later `read` frame.
- Closing a socket right after a save no longer cancels the background
  follow-up (inbox counts, notifications); the wait is bounded and logged on
  timeout, and a failed send no longer skips the follow-up.
- Background follow-up failures are logged instead of "Task exception was
  never retrieved".
- A member removed between a save and its follow-up no longer receives room
  activity or a mention notification.

## v1.3.0 (2026-12-03)

Adds a command palette with message search and slash commands, a keyboard
shortcuts sheet, group colours, a round of polish fixes and much faster
message delivery in big groups. No new settings for operators. Migrations:
`chat/0009_message_action_kind` and `chat/0010_room_color`, both without data
changes.

### Added
- Command palette (Phase 10e): ⌘K or Ctrl+K on the chat page searches your
  chats, people and the messages you can see. Slash commands in the composer:
  `/clear`, `/invite`, `/leave` and `/me`.
- Clear history can also delete your own messages for everyone.
- Keyboard shortcuts sheet on ? and in the account menu (Phase 11b).
- Group colours: admins pick one of eight colours for a group's avatar
  (Phase 11b).

### Changed
- A new message costs 8 database queries instead of about 305 in a 50-member
  group, and inbox sends go out together (Phase 11d).
- Polish (Phase 11c): contrast in the Slate and Paper palettes, a 44 px back
  button on phones, day dividers that relabel at midnight, a live "Added to"
  announcement, and fresh README screenshots.

### Fixed
- Unread and "@" badges now clear in your other tabs and devices when you read
  a chat (Phase 11c) or clear its history (Phase 11e).
- Counts that arrive out of order no longer bring back a badge you cleared
  (Phase 11d).

## Phase 11e: badges after clearing a chat

### Fixed
- Clearing a chat's history now clears its unread and "@" badges in your other
  tabs and devices too: when no messages were deleted for everyone, the
  clearer's inbox sockets now get a `room_refresh` as well, so they refetch
  the row. Nobody else is told.

## Phase 11d: faster fan-out

Faster fan-out: a new message costs far fewer database queries and inbox
sends run together. Start with
[Inbox socket](./docs/websocket-protocol.md#inbox-socket) and
[Scaling notes](./docs/architecture.md#scaling-notes).

### Added
- `room_read` inbox frame carries `read_at`, the time the room was marked read.
- Tests in `chat/test_fanout.py`.

### Changed
- Each member's unread and mention counts for a new message come from one
  query (`presence.room_counts_for_users`), and go in their `inbox.message`
  event as `counts`. Inbox sockets no longer query per message. Frame shapes
  are unchanged.
- The room list skips counts from a `room_activity` for a message sent at or
  before the last `read_at` of that room, or older than the last message whose
  counts it applied, since counts can arrive out of order.
- Inbox sends for a message go out together (`realtime.send_to_inboxes`), and
  notification rate limits are checked in two batched rounds
  (`core/ratelimit.py: hit_many`).
- `room_summaries_for_users` is bounded by the room's newest messages, with a
  set-based fallback.
- Measured with 50 members, 5,000 messages, 2 tabs each and real Redis: DB
  queries per message 305 to 8; send to last frame 460 to 230 ms (plain) and
  724 to 264 ms (@all, 49 recipients); rate-limit cache calls 198 to 4;
  `room_summaries_for_users` 860 to 67 ms. The first room frame now arrives
  about 60 ms later (131 vs 71 ms). Async inbox and room delivery is a
  follow-up.

## Phase 11b: shortcuts sheet and group colours

Adds a keyboard shortcuts sheet and a colour for each group's avatar. Start
with [Keyboard shortcuts](./docs/screens.md#keyboard-shortcuts) and
[Group details](./docs/screens.md#group-details).

### Added
- Keyboard shortcuts sheet: press ? on the chat page (outside a text box), or
  pick Keyboard shortcuts in the account menu. It lists every shortcut the app
  has. Escape or × closes it.
- Group colours: admins pick one of eight colours, or the default, for a
  group's avatar in the Details panel. The change shows live for everyone, in
  the sidebar, the chat header, the command palette and the muted list.
- `Room.color` (migration `chat/0010_room_color`, no data change), a `color`
  key in room JSON and frames, and the `color` action of the group endpoint.

## Phase 11c: polish backlog

Smaller fixes from the polish list: other tabs clear a chat's badges when you
read it, the chat page announces when you're added to a chat, and a few
contrast, touch and scroll fixes. Start with
[Inbox socket](./docs/websocket-protocol.md#inbox-socket).

### Added
- `room_read` inbox frame. When you read a chat (page load with `?room=`, or
  the room socket's `read` frame) and messages from others had arrived, your
  other tabs and devices clear its unread and "@" badges and close its
  notifications. Nothing is sent when nothing was newly read.
- `room_added` carries `added_by`, the display name of who started the chat or
  added you (`null` on your own frame). The chat page announces it in a
  visually hidden `#rooms-status` region.
- `room_refresh` carries `deleted` (the message id) on a single-message delete,
  so open Relay tabs close that message's notification.
- Tests in `chat/test_polish.py`.

### Changed
- A correct second-step code (sign-in, turning the authenticator app on or
  off) clears that account's 2FA failure count. The per-address count stays.
- Paper accent is `#cf2e33` (white badge text 5.13:1). Paper room-list previews
  and times are at 0.9 opacity.
- The phone chat header's back button is 44 × 44 px.
- A reaction that changes a message's height keeps you pinned to the bottom
  only when you're right at the bottom, not just near it.
- README screenshots are refreshed; the settings shot shows Settings → Security.

### Fixed
- Slate's `--on-accent` is `#0b1424`. White text on the blue accent was 3.84:1
  on the 10 px badges; dark text is 4.8:1.
- Day dividers keep their date, so after midnight "Today" becomes "Yesterday"
  instead of a second "Today" appearing below it.

## Phase 10e: command palette and slash commands

Adds one search over your chats, people and messages, and slash commands in
the composer. Start with [The command palette](./docs/screens.md#command-palette-and-search)
and [Slash commands](./docs/screens.md#slash-commands).

### Added
- Command palette: press Ctrl K or ⌘K on the chat page (or use the search
  button below 1024px wide) to search three sections: Chats, People and
  Messages. Picking a person with no chat yet starts one. Picking a message
  opens its chat and scrolls to it.
- Message search at `GET /chat/search/?q=` (JSON). It searches only rooms you
  are in and messages you can still see. It returns the 20 newest matches and
  is limited to 20 requests per 10 seconds per user.
- Slash commands in the composer: `/clear`, `/me text`, and `/invite @name`
  and `/leave` (groups only). A `/word` that isn't a command is sent as text.
- `/me` action messages. They show as "* Name text" in italics, work like text
  messages (mentions, reactions, edit, delete, unread and notifications), and
  can't be replies. The inbox preview reads "* Name text".
- "Also delete my messages for everyone" in the Clear history dialog. It
  deletes your own messages in the room, including ones you already cleared
  from your view.
- `clear_room` takes an optional boolean `delete_mine`, and the server sends
  a `messages_deleted` frame when a clear deletes messages.
- `Message.kind` value `action` (`chat/0009_message_action_kind`, a choices-only
  change: no data is touched).
- `save_message` accepts an optional `kind` (`text` or `action`).
- Room list rows carry `last_kind` and `last_name`, so the preview of an
  action can show its author.
- Demo data: a `/me` line from Maya in Ops, and an older Design team message
  more than 120 messages back, so search finds something paging hasn't loaded.
- Tests in `chat/test_palette.py`.

### Changed
- The Clear history dialog says what it does: "This hides the messages in
  <room> for you only. Everyone else still sees them." The button reads
  "Delete and clear" (solid red) when the delete option is ticked.
- Unread counts, previews, presence, reactions and reply targets count `/me`
  messages as conversation, the same as text messages. System events still
  don't count.

### Fixed
- Clear history now reaches all your tabs. Before, only the tab that sent the
  clear was told, so other tabs of the same account kept showing the messages.
- Clear history no longer loads every message in the room. It hides them with
  one query on the visibility table.
- The docs said clearing history removed your mentions. It doesn't: the
  mention rows stay, and they stop counting for you because the messages are
  hidden from you.

## v1.2.0 (2026-12-01)

Adds an optional authenticator app (two-step sign-in) on top of the recovery
codes from v1.1.0. New setting for operators: `DJANGO_TOTP_KEY` (see
[deploy.md](./docs/deploy.md)); without it, keys are encrypted with a key
derived from `SECRET_KEY`.

### Added
- Authenticator app (Phase 12b): turn it on in Settings → Security. Signing in
  then asks for a 6-digit code from the app after the password; a recovery code
  also works. Operators can remove it with
  `manage.py reset_password <username> --remove-2fa` or the admin action.

### Changed
- Admin sign-in goes through the site sign-in, with the same two steps.
- The recover page accepts recovery codes only, not authenticator codes.
- A signed-out page's sockets now close with `4401` and the page goes to
  sign-in, instead of retrying forever.

### Fixed
- After a password change, the inbox no longer makes an extra reconnect round.

## Phase 12b: authenticator app

Adds an optional second sign-in step with a 6-digit code from an authenticator
app. It is off for everyone, admins included, until the user turns it on in
Settings → Security. Start with
[Two-step sign-in](./docs/screens.md#two-step-sign-in).

### Added
- Authenticator app (TOTP), opt-in, in Settings → Security. Setup shows a QR
  code and the key; the first code from the app turns it on. Turning it on or
  off needs the current password. Recovery codes still work as the second step.
- Two-step sign-in at `/account/login/verify/`: a correct password alone doesn't
  sign in when the app is on. The pending step ends after 5 minutes.
- `TOTPDevice` model (`account/0005_totpdevice`). Keys are encrypted with Fernet;
  set them with `DJANGO_TOTP_KEY` (rotation with several keys) and the issuer
  name with `RELAY_TOTP_ISSUER`.
- `manage.py reset_password <username> --remove-2fa`, the admin action "Remove
  authenticator app" (superusers only) and a "2FA" column in the user list.
- Demo data: `lee` has the app on. `seed_demo` prints the key and URI once.
- Dependencies: `pyotp`, `segno` and `cryptography`.

### Changed
- Admin sign-in goes through the site sign-in, so it has the same two steps.
- The recover page accepts recovery codes only. An authenticator code is refused.
- A socket from a signed-out session is accepted and then closed with `4401`
  (before, it was refused before accepting, which the browser saw as a bare
  `1006`). The inbox page goes to sign-in on `4401`.
- Settings → Security has a fourth card, "Authenticator app".

### Fixed
- After a `4001` close, room and inbox sockets retry after 300 ms, and once more
  after 600 ms only when that retry is refused (`1006`). Before, the inbox made
  an extra reconnect round.

### Removed
- The admin's own sign-in form (`ThrottledAdminLoginForm`). The admin sign-in
  page is the site's sign-in page.

## v1.1.0 (2026-11-30)

Adds account recovery with recovery codes and fixes the release pipeline. The
v1.0.0 release run was cancelled after a test hung for six hours, so no v1.0.0
image was published; v1.1.0 is the first release image.

### Added
- Recovery codes (Phase 12a): turn them on in Settings → Security and use one
  on the sign-in page under "Forgot password?" to set a new password, without
  email. Operators can also reset a password with `manage.py reset_password`.

### Fixed
- Tests: every WebSocket test connection is closed after its test (root
  `conftest.py`). A few tests left rejected connections open, and about one run
  in eight then stalled the next socket test.
- CI: a hung test now fails after 120 seconds with a stack dump
  (`pytest-timeout`), and every job has a time limit (20 minutes for checks,
  30 for the release).
- Release workflow: when a GitHub Release for the tag already exists (made by
  hand), the workflow updates its title and notes instead of failing.

## Phase 12a: recovery codes

Forgot your password? Recovery codes let you set a new one yourself, without an
operator. Turn them on in Settings → Security, keep the ten codes somewhere
safe, and use one on the sign-in page under "Forgot password?". Password reset
by email is not part of this phase. Start with
[screens.md](./docs/screens.md#recover-account).

### Added
- Recovery codes, opt-in, in Settings → Security (`/account/settings/security/`).
  A set is ten one-time codes such as `k3m9x-7q2fh`. Only a keyed hash
  (HMAC-SHA256) is stored, and a set is shown once. Creating, regenerating or
  turning off codes needs the current password.
- `/account/recover/` (`account:recover`): reset a password with a username, a
  code and a new password. The code is used up, every other session is signed
  out, and the browser is signed in. Failures give one message, "That username
  and code don't match.", and 5 failures per username or 20 per address in 15
  minutes give HTTP `429`.
- "Forgot password?" link on the sign-in page.
- "Set up recovery codes" banner on the other Settings pages while the account
  has no codes. Dismissing it applies to this browser only.
- Settings → Security card "Sign out other devices" (`/account/settings/security/sign-out-others/`).
- Signing out of other sessions: changing a password, a recovery reset, "Sign
  out other devices", a password change in the admin, or deactivating a user
  deletes the other sessions and closes their sockets with `4001`. The page
  reconnects at once, and a revoked session gets `4401`.
- `python manage.py reset_password <username> [--revoke-codes]`: sets a random
  temporary password, printed once, and signs the user out everywhere.
- Admin: recovery codes are a read-only list, and superusers can run the
  "Revoke codes" action. Setting a password in the admin signs that user out of
  other sessions.
- `seed_demo` gives `maya` a set of codes and prints them once.
- `DJANGO_RECOVERY_CODE_KEY` (optional) keys the code hashes. Without it, the
  key comes from `DJANGO_SECRET_KEY`.
- Migration `account/0004_recoverycode` (`account_recoverycode` table, no data).

### Changed
- Settings section "Password" is now "Security", at `/account/settings/security/`.
  The old address `/account/settings/password/` redirects there with `301`. A
  POST to it still changes the password.
- Changing your password now also closes your other devices' open sockets
  (`4001`) and deletes their session rows. This browser stays signed in.
- The room and inbox sockets join a per-user group, and close with `4001`
  (`SESSION_CHANGED`) when the user's sessions are revoked. The client reconnects
  at once.
- Sign-up attempts are limited to 5 per hour per address (was 10), as planned
  in phase 11a.

### Fixed
- None.

### Removed
- `account/templates/account/settings/password.html`, replaced by `security.html`.

## v1.0.0 (2026-11-29)

The first release of Relay, a real-time chat app you can run on your own
server. It includes everything up to Phase 11a below.

### Highlights
- Direct chats and groups with admins, live updates, presence, typing and
  unread counts.
- Replies, reactions, `@mentions`, editing, deleting and clearing history.
- Mute and desktop notifications.
- Settings: profile, appearance (palettes, light/dark, density),
  notifications and password.
- Production ready: Docker image on GHCR, health check, rate limits, HTTPS
  headers and CSP, SQLite (WAL) or Postgres, backups, and a deploy guide
  ([deploy.md](./docs/deploy.md)).

### Not yet
- Password reset (planned with recovery codes or an authenticator app).

## Phase 11a: production release

Relay can run on a server of your own: a production Docker image and compose
file, a health check, release tags, backups and a step-by-step guide for a home
server behind a Cloudflare Tunnel. Start with [deploy.md](./docs/deploy.md).
Password reset by email is not in this phase. It comes later, with recovery
codes or an authenticator app as options.

### Added
- [`docs/deploy.md`](./docs/deploy.md): the guide. Covers the tunnel hostname,
  the env file, first install, releases, deploy, rollback, backups and restore,
  Postgres, raising HSTS, the migration rule and troubleshooting.
- `GET /healthz` (`core:healthz`): JSON `{"status", "version", "db", "redis"}`,
  `200` when healthy and `503` otherwise. No login and no secrets. It is exempt
  from the HTTPS redirect.
- Release label: `RELAY_VERSION` (set by the image) shows in the Settings menu
  and in `/healthz`. It reads `dev` outside the image.
- Rate limits: sign-in, 5 failures in 15 minutes per account (the username is
  normalised first) and 20 per client address; the admin sign-in shares the same
  counters. Refusals give the same message as a wrong password. Sign-up, 10
  attempts an hour per client address (HTTP `429`). Socket writes
  (`save_message`, `edit_message`, `delete_message`, `clear_room`), 20 in 10
  seconds per user. A refused write gets a `429` error frame, "Slow down", and a
  socket that keeps flooding closes with `4429`; the page waits 10 seconds
  before it reconnects. Details in
  [architecture.md](./docs/architecture.md#rate-limits).
- `core/clientip.py`: the client address comes from `REMOTE_ADDR`, or from
  `CF-Connecting-IP` when `RELAY_TRUST_CLOUDFLARE=true` and the peer is in
  `RELAY_TRUSTED_PROXIES` (default loopback and `172.16.0.0/12`). `X-Forwarded-For`
  is never used.
- `RELAY_TRUSTED_PROXIES` and `RELAY_HEALTH_HOST` (the `Host` header for the
  health check). `DJANGO_CSP` replaces the built-in Content-Security-Policy.
- Content-Security-Policy outside debug: scripts, styles, fonts, images and
  connections are limited to the site, plus Google Fonts and WebSockets. The
  templates' inline scripts moved to static files.
- `/healthz` answers are cached for 5 seconds per process.
- Containers in `docker-compose.prod.yml` run read-only, with all capabilities
  dropped and `no-new-privileges`. Redis reads its password from a config file
  in memory, not from the command line.
- `scripts/deploy.sh` runs `manage.py check --deploy` in the new image before it
  switches anything; errors stop the deploy.
- Production settings. Read from the environment: `DJANGO_SECURE_HSTS_SECONDS`
  (default 3600), `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS`,
  `DJANGO_SECURE_SSL_REDIRECT` (default on), `DJANGO_ADMIN_PATH` (default
  `admin/`) and `DJANGO_SESSION_COOKIE_AGE`. Fixed: `SECURE_REFERRER_POLICY`
  is `same-origin`. Logs go to standard output.
- System checks (`core/checks.py`): `relay.E001` for `*` in `ALLOWED_HOSTS`,
  `relay.E002` for an empty `ALLOWED_HOSTS`, `relay.W001` for empty
  `CSRF_TRUSTED_ORIGINS`, and `relay.W002` (in `check --deploy`) when
  `RELAY_TRUST_CLOUDFLARE` is off.
- Postgres: set `DATABASE_URL=postgres://…` to use it instead of SQLite.
  `DJANGO_CONN_MAX_AGE` sets how long connections are kept (default 0: a new
  connection per request).
- `Dockerfile`: the production image. Multi-stage, runs as a non-root user,
  serves static files with WhiteNoise (`collectstatic` runs at build), has a
  `HEALTHCHECK` on `/healthz`, and takes `ARG RELAY_VERSION`.
- `Dockerfile.dev`: the development image that `docker-compose.yml` builds.
- `docker-compose.prod.yml`: the `app` container (published only on
  `127.0.0.1:8000` for the tunnel), a one-shot `migrate`, `redis` with a
  password and append-only file, and an optional `postgres` service (profile
  `postgres`). `.env.example` lists every variable.
- `scripts/deploy.sh <version>`: pulls the image, runs migrations, starts the
  stack and waits for `/healthz`. `scripts/backup.sh`: SQLite online backup or
  `pg_dump`, with pruning. `scripts/healthcheck.py`: the container health check.
- `release.yml`: on `vX.Y.Z` tags, runs the checks, pushes
  `ghcr.io/<owner>/relay:X.Y.Z` (and `:latest` for a final release), and creates
  the GitHub Release from the matching CHANGELOG section.
- CI: a `test_postgres` job (the suite on PostgreSQL 17), an `e2e_smoke` job
  (one Playwright test: sign in, send, and a second user receives it), a
  `docker_smoke` job (builds the production image and runs it read-only, as a
  non-root user, and checks `/healthz`), a `pip_audit` job, and a Redis service
  for the channel-layer regression test. `.github/workflows/audit.yml` runs
  `pip-audit` on both requirement files every week.
- `core/test_production.py` and `conftest.py` (clears the cache around each
  test).

### Changed
- Agent models (each agent file has a `model:` line): Opus for `idea-planner`,
  `security-auditor` and the orchestrator; Haiku for `docs-writer`; Sonnet for
  every other agent, including the builders `backend-dev`, `frontend-dev` and
  `devops-dev`. Before, every agent used the model of the session that called it.
- `CLAUDE.md`: two new rules. **Keep replies short** (tables and key results,
  detail only when asked). **Save tokens** (one fresh orchestrator session per
  phase; reviewers chosen to fit the change; re-checks cover only what was
  fixed; agents run on the model in their file).
- SQLite: `timeout` is 5 seconds (was 20), and the connection runs in WAL mode
  with `synchronous=NORMAL`. Existing database files switch to WAL on first use.
- Redis: the channel layer and the cache use a 10-second socket timeout
  (`REDIS_SOCKET_TIMEOUT`). Without `REDIS_URL`, rate limits and the health
  check's cache are per process.
- `seed_demo` refuses to run when `DJANGO_DEBUG` is off (`--if-debug` exits
  quietly instead).
- Outside debug mode: HTTPS redirect, HSTS (1 hour by default, set with
  `DJANGO_SECURE_HSTS_SECONDS`) and `SECURE_REFERRER_POLICY`. Static files are
  hashed and compressed by WhiteNoise.
- The Django admin is at `DJANGO_ADMIN_PATH` (default `admin/`).
- `docker-compose.yml` builds `Dockerfile.dev`, not the production image.
- Pinned runtime dependencies (`Django~=5.2.19`, `channels~=4.3.2`,
  `daphne~=4.2.3`, `channels-redis~=4.3.0`, `redis~=8.2.0`, `whitenoise~=6.12.0`,
  `psycopg[binary]~=3.3.9`). Dev tools: `black>=26,<27`, `pytest>=9,<10`,
  `pip-audit`.
- The Settings menu shows the release.

### Fixed
- With `REDIS_URL` set, an idle room socket could fail with a Redis
  `TimeoutError` after about 5 seconds. redis-py 8 times reads out at 5 seconds
  by default, the same as the channel layer's blocking pop. The socket timeout
  is now 10 seconds, with a regression test.
- Sign-in and sign-up had no limit on password guesses or account creation.
  They are now rate limited (see Added).
- A flood of write frames on one socket, or across several sockets, had no
  limit. Write frames are now limited per user.

### Removed
- None.

## Phase 10d: notifications and mute

Mute a chat to quiet it, and get desktop browser notifications while Relay
is in a background tab. Mute is quiet, not silent: a muted chat keeps its
"@" for mentions and replies, and those still notify. Notifications need a
desktop browser, HTTPS outside localhost and Relay's chat page open in a
tab; phones show "Not supported in this browser". See the known limits in
[screens.md](./docs/screens.md#known-limits).

### Added
- `Membership.muted_at` (null: not muted), migration
  `chat/0008_membership_muted_at`. Leaving or being removed resets it.
  Memberships are in the Django admin.
- `Preference` notification fields, all on by default: `notify_direct`,
  `notify_mentions`, `notify_replies`, `notify_reactions`,
  `notify_show_text`; migration `account/0003_notification_preferences`.
- `POST /chat/rooms/<uuid>/mute/` (`chat:mute`) with `muted=1|0`: members
  only (404 otherwise), JSON or a redirect back (or to a same-site `next`).
- A "Mute notifications" / "Unmute notifications" toggle in Details under
  "This chat". In groups, while muted, a hint says you'll still be notified
  about mentions and replies.
- Muted rows in the room list: dimmed (`.room-link--muted`), a bell-off
  icon and "Muted." for screen readers, the unread count hidden and the "@"
  chip kept. The tab title counts unread in unmuted chats plus "@" in muted
  ones. Room objects carry `"muted"`; rows carry `data-muted`.
- Settings → Notifications (`account:notifications`): this device's on/off
  switch (unsupported, needs HTTPS, blocked, on, off, needs JavaScript),
  the five event settings, saved one checkbox at a time with `field` (or all
  at once without JavaScript), and the muted chats with "Unmute selected"
  (`account:unmute`, at most 500 ids, others' ids ignored).
- `chat/notifications.py` and the inbox `notify` frame (`kind`, `room`,
  `message` as a UUID string, `tag`, `title`, `body`, `url`, `nid`,
  `silent`): direct messages, mentions, replies you can still see, and
  reactions to your messages, never your own and never for edits. Bodies
  are a 100-character excerpt, or a fixed phrase with Show message text
  off.
- Rate limits: 10 notifications a minute per recipient (the rest dropped),
  3 a minute from one sender (past that sent `silent`), and one per
  reactor, message and emoji every 5 minutes.
- The inbox `rooms_muted` frame: one frame to your own tabs however many
  chats you muted or unmuted.
- `core/ratelimit.py`, a sliding-window rate limit in the Django cache,
  now used by reactions too.
- `core/js/tabs.js` on every signed-in page: tabs share visibility over the
  `relay-visibility` BroadcastChannel, so no notification shows while a
  Relay tab is visible, one hidden tab is elected to alert, and opened rooms
  and deleted messages close notifications in every tab.
- `chat/js/notifications.js` and `account/js/settings-notifications.js`.
- Demo data: `maya` has Ops muted (her title is "(7)"), `arjun` has his
  chat with Lee muted, and `lee` has Show message text off.

### Changed
- The Details panel builds only its room's summary instead of every row.
- New messages load the room's memberships with their users once, inside
  the save transaction, for both visibility and notifications.

### Fixed
- Saving Appearance rewrote the whole preference row, so a save in another
  tab could be undone. Appearance and notification saves now write only the
  fields they change.

## Phase 10c: mentions

Mention a member with `@username`. The name is highlighted in the message,
the composer suggests people as you type, and group chats with unread
mentions of you or replies to you show an "@" next to the unread count.
Notifications and muting chats come next, in their own phase (10d); this
phase has no notification list, and no `@everyone` or `@here`.

### Added
- `chat.Mention`: one member named in one text message (`message`, `user`),
  with the constraint `unique_mention`, and `Message.mentions`, a
  many-to-many to `User` through it. Migration `chat/0007_mention` adds the
  field to the model state only, so SQLite doesn't rebuild the message
  table. Mentions are in the Django admin.
- `chat/mentions.py`: finds mentions in message text and keeps the `Mention`
  rows in step. A mention is `@` and the exact username (any case, compared
  with `casefold()`) of a current member other than the author, not right
  after a letter, digit or underscore and not running on into a longer
  handle; the longest username wins at one `@`; at most 200 `@` signs are
  looked at. Anything else stays plain text and nobody is told.
- Every message object has a `mentions` list (`user`, `name`) in the order
  the text names them; deleted and system messages have `"mentions": []`.
- Room objects (the page, summaries, `room_added`) have `mentions`: unread
  messages that mention you or reply to one of your messages you can still
  see. Always 0 for direct chats.
- Inbox `room_activity` frames have `mentions` (your count for the room) and
  `for_you` (`"mention"`, `"reply"` or `null`).
- Highlighted mentions in messages, stronger for mentions of you, and a
  subtle "for you" edge and tint on group messages that mention or reply to
  you (`.mention`, `.mention--me`, `.msg--for-you`).
- Mention autocomplete in the composer: `@` opens a list of up to 8 members,
  searched by username or name (any word, any part of a hyphenated word,
  any script). ↑ and ↓ move, Enter or Tab inserts `@username `, Escape
  closes it first, before dialogs, the reply and the Details panel. A polite
  status tells screen readers how many people match, and the composer hint
  changes while the list is open.
- An outlined "@" chip on group rows in the room list, before the unread
  count ("Mentions and replies: N. Unread: M" for screen readers). On the
  tablet rail it shows alone. Room rows carry `data-room-type` and
  `data-mentions`.
- Demo mentions in Design team, Ops and Book club (seven in the script, six
  stored: Priya's cleared history drops one) and a reply to Maya, so `maya`
  sees "@" on Design team and Ops and `priya` on Book club.

### Changed
- Unread and mention counts stop at 100 per chat. Badges show "99+", and the
  tab title shows "(99+)" once the total reaches 100 or any chat is capped.
- Unread and mention counts for the room list come from one grouped query,
  with each room's last read time as a subquery, instead of one condition
  per room.
- An inbox socket no longer loads the room for each new message: the event
  says whether it's a group, and the socket reads its read state first and
  counts at most 100 rows (up to three small queries).
- History pages take three queries: messages, reactions and mentions.
- Edits recompute mentions; `message_updated` carries the new list, and a
  deleted message has `"mentions": []`.
- Mentions in messages you cleared stay stored (so the author's view never
  reveals who cleared) but never count or show as "for you".
- Demo counts for `maya`: Design team 5 unread (2 "@"), Ops 6 (1 "@"); the
  tab title reads "(12) Chats · Relay".

### Fixed
- An edit racing a delete of the same message (from another tab) could
  write the text back onto the deleted message; it now changes nothing.

## Phase 10b: reactions

React to a text message with one of six emoji. The message shows a chip per
emoji with its count; clicking a chip adds or removes your reaction, and
changes appear live for everyone who can see the message.

### Added
- `chat.Reaction`: one person's emoji on one text message (`message`,
  `user`, `emoji`, `created_at`), with the fixed set `ReactionEmoji`
  (`thumbs_up`, `heart`, `laugh`, `wow`, `sad`, `party`). Constraints
  `unique_reaction` (one of each emoji per person) and
  `reaction_emoji_valid`. Migration `chat/0006_reaction`. Reactions are in
  the Django admin.
- `react` socket frame (`id`, `emoji`, `on`). It is idempotent: a no-op
  changes nothing and sends the current state to the sender's socket only.
  A refused frame gets the fixed error "You can't react to that message"
  (`400`); more than 10 `react` frames per user in 5 seconds get "Slow down"
  (`429`); a busy database gets "Try again" (`503`). All carry
  `"for": "react"`.
- `reactions_updated` frame with the message's whole `reactions` list, sent
  after each change to current members who can still see the message.
- Every message object has a `reactions` list (emoji, count and the people
  who reacted, in reaction order). Deleted, system and new messages, and
  inbox `room_activity` frames, carry `"reactions": []`.
- `chat/reactions.py`: checks and saves reactions, the per-user rate limit
  (kept in the Django cache) and who gets `reactions_updated`.
- Reaction chips under the text, highlighted when they're yours, with a
  tooltip of who reacted on hover and keyboard focus. On touch screens a
  selected row shows the names on a line under the chips.
- **React** in the action bar opens a picker with the six emoji (← and →
  move, Enter picks, Escape closes and returns to React). Picking one you
  already have removes it.
- Screen readers hear your own changes once the server confirms them
  ("Reacted with Thumbs up", "Removed Thumbs up", or "Couldn’t react with
  Thumbs up"); other people's reactions are silent.
- Eleven demo reactions on four messages in Design team, Maya ↔ Arjun and
  Book club (the Book club ones are on the message Priya cleared, so she
  never sees them). `REACTIONS` in `core/demo_data.py`.

### Changed
- The action bar is grouped React · Reply | Edit · Delete, with a separator
  before your own message's Edit and Delete. It wraps on phones.
- History pages take two queries: one for the messages, one for all their
  reactions.
- `message_updated` carries the message's reactions; a deleted message has
  `"reactions": []`.
- Deleting a message removes its reactions in the same transaction.
- On touch screens only the selected row shows its action bar, and hover
  tints no longer stick after a tap.
- Escape closes an open reaction picker or a keyboard-focused chip tooltip
  before the reply and the Details panel; a hover-only tooltip doesn't hold
  Escape back.

### Fixed
- `TestReplyMigration` left the test database at `chat/0005`; it now
  migrates back to the latest schema.

## Phase 10a: replies

Reply to a specific message. The reply shows a live quote of the original,
and clicking the quote jumps to it. This is the first phase whose builders
(`backend-dev`, `frontend-dev`) ran as Claude Code sub sessions, each in its
own container on its own branch.

### Added
- `Message.reply_to`: a nullable foreign key to the message being answered
  (`on_delete=SET_NULL`, `message.replies`), with one check constraint,
  `message_reply_valid` (only text messages reply, never to themselves).
  Migration `chat/0005_message_reply_to`.
- `save_message` takes an optional `reply_to` (the original's id). The
  original must be in the same room, a text message, not deleted and
  visible to the sender; otherwise the server answers with the fixed error
  "You can't reply to that message" and saves nothing.
- Every message object has a `reply_to` key: `null`, `{"id", "available":
  false}` for people who can't see the original, or the original's author
  and an excerpt (up to 200 characters on one line), or `"deleted": true`.
  Quotes are built for each viewer, so the original's author and text never
  reach someone who can't see it. Inbox `room_activity` frames carry
  `"reply_to": null`.
- `error` frames carry `for`, the type of the client frame they answer, when
  there is one.
- Reply in a new action bar on every text message, and a "Replying to"
  bar joined to the composer, with a matching placeholder and hint. Esc or ×
  cancels; Escape closes a dialog or menu first, then the reply, then the
  Details panel.
- Quotes above replies: the original's author and text, "Message deleted",
  or "Original message unavailable". They follow edits and deletes of the
  original live.
- Jump to the original: scroll, focus and a brief accent tint (a still tint
  with reduced motion). Older messages load 100 at a time, up to 10 pages,
  then "That message is too far back."
- Six demo replies (Design team, Ops, Book club and Maya ↔ Arjun), including
  one quoting a deleted message and one Priya sees as unavailable. `SCRIPT`
  lines take an optional fifth item: the text of the line they reply to.

### Changed
- Keyboard: the transcript is one Tab stop (roving tabindex). ↑ and ↓ move
  between messages, Home and End go to the first and last loaded, and Tab
  from a message reaches its quote and actions. The scroll area itself is no
  longer a Tab stop.
- On touch screens, tapping any text message (not only your own) shows its
  actions, on a line below the text.
- Action buttons are named for their message ("Reply to Maya Rao", "Edit
  your message") and described by its time.
- A reply always starts a new group of messages, even from the same sender.
- Loading older history adds the new rows above the old ones instead of
  redrawing the whole transcript, keeping focus and any open edit.
- History pages load only the columns they show (no password hashes) and
  stay at one query per page with replies.
- Builders check their git identity before every commit; a commit under the
  wrong author is re-authored by the orchestrator when merging, never
  force-pushed.

### Fixed
- The message action bar is reachable by keyboard: it was hidden with
  `display: none`, so Tab skipped Edit and Delete.
- `GET /chat/rooms/<uuid>/messages/?before=` refuses a message you can't see
  (400 "Unknown message"), since hidden message ids now reach the page as
  `reply_to.id`.
- Escape in an inline message edit no longer closes the Details panel.
- Clearing your history while older messages are loading no longer brings
  them back.

## Agent sessions

### Changed
- Builders (`backend-dev`, `frontend-dev`, `devops-dev`) run as Claude Code
  sub sessions: own container, `send_message` to the orchestrator and each
  other, and they push their own branch. Reviewers, `idea-planner`,
  `database-designer` and `docs-writer` stay sub agents. See
  docs/agents.md and CLAUDE.md.
- Agents and the orchestrator take the git author from the project's
  existing commits instead of a value written in the files.

## Phase 9c: live-room fixes

Fixes to the live room list from Phase 9b, plus one privacy fix. This is the
first phase built by the agent team: `backend-dev`, `frontend-dev` and
`docs-writer` worked in parallel on their own branches against a shared
contract, and `security-auditor`, `performance-profiler`, `ui-ux-designer`,
`code-reviewer` and `user-tester` reviewed the result.

### Added
- `GET /chat/rooms/summaries/` (`chat:summaries`): every room-list row as
  JSON, most recent first. The list resyncs with it each time the inbox
  socket reconnects, so frames missed while offline are caught up.
- Inbox frame `room_refresh`: after an edit or delete, the room-list rows of
  people who can see the message refetch their preview.
- The gone pane names the chat ("You’re no longer in <name>" / "<name> was
  deleted"), keeps a muted header with "Not a member" or "Deleted", focuses
  the heading and sets the tab title.
- Room-list times update at local midnight and when you return to the tab.
- On phones, notices with no room open show at the top of the room list.

### Changed
- `room_changed` is one partial room object (`id`, `title`, `initials`,
  `member_count`, `member_usernames`) for every member, and is also sent to
  the remaining members when people are added, removed or leave.
- `room_added` summaries are built with a fixed number of queries however
  many people get them (adding 40 people to a 10,000-message room: 4.7 s to
  0.24 s).
- `/chat/?room=<id>` for a room you can't open redirects to `/chat/` with
  "That chat isn’t available. You may have been removed, or it was deleted."
  instead of a 404. Other endpoints keep their 404s.
- Group room events (group events, revokes, `room_updated`, `room.deleted`)
  are sent only after the change commits, in order.
- When the open room disappears from the list, the page reconnects its room
  socket and the close code (`4403` or `4404`) picks the copy; with no answer
  in 3 seconds it shows the "no longer in" copy.
- New room-list rows grow into place and flash the accent colour; with
  reduced motion only a short tint shows.
- Initials use only letters and digits ("@lee" gives "LE", "!!!" gives "?"),
  the same in Python and JavaScript.
- Leaving a group from the Details panel shows "You left <group>.".
- The tablet rail keeps each room's name, preview and unread count, and the
  New chat label, for screen readers.
- SQLite waits up to 20 seconds for a write lock.

### Fixed
- Edits, deletes and group events no longer reach sockets of people who
  can't see the message: people who cleared their history, joined later, or
  were just removed (`visible_to` on room events). `room_updated` goes only to
  current members.
- A room socket joins the room group before checking membership, so a
  removal at connect time can't leave it receiving events. A refused socket
  ignores frames and queued events.
- You can no longer edit or delete your own message after clearing it from
  your history.
- One failed inbox send no longer breaks the request; failures are logged.
- A room deleted while you were offline no longer says you were removed.
- Room rows built live show times and previews exactly like server rows,
  never bring back a room you were removed from, and keep "Find a chat"
  filtering.
- The preview of the open room follows deletes, edits and cleared history.
- A locked SQLite database while marking a room read no longer closes the
  socket.
- Removed between the chat page's two queries no longer raises an error.

## Claude Code agents

### Added
- Reviewer subagents in `.claude/agents/`: `ui-ux-designer`,
  `code-reviewer`, `user-tester` and `idea-planner`. They report and never
  edit project files.
- Three more reviewers: `security-auditor`, `performance-profiler` and
  `database-designer`.
- Four builder subagents: `backend-dev`, `frontend-dev`, `devops-dev` and
  `docs-writer` (Markdown docs only).
  They commit on their own branches and work in parallel on one phase
  through a shared contract; the lead session merges their work into one
  pull request. See docs/agents.md.
- `CLAUDE.md`: the orchestrator playbook for the main session (standing
  rules, git identity, running a phase with the team).

## Phase 9b: live rooms

### Added
- The room list updates live over the inbox socket: new direct chats and
  groups slide in at the top, renamed groups update, and rooms you're removed
  from, leave or that are deleted disappear (inbox frames `room_added`,
  `room_changed`, `room_removed`; see docs/websocket-protocol.md).
- `GET /chat/rooms/<uuid>/summary/`: one room-list row as JSON, used when the
  page sees activity in a room it doesn't list yet.
- A "You're no longer in this chat" / "This chat was deleted" pane replaces an
  open room when you lose access, with a Back to chats button.

### Removed
- The "New conversation · Refresh" prompt; new rooms now appear by themselves.

## Phase 9a: group admins

### Added
- **Details panel** (ⓘ in the room header): group name and creator, members
  with Admin badges and online dots, Add people, per-member menus, Clear
  history, Leave group and Delete group, with confirmations. Third column on
  desktop and tablet, full screen on phones.
- **Admins**: the creator is the first admin; groups can have several. Admins
  rename, remove members, make or remove admins and delete the group; any
  member can add people. The only admin can't step down until someone else is
  admin; when the last admin leaves, the earliest member becomes admin; the
  last member leaving deletes the group.
- **Group events** as one-line system messages on the spine ("Maya added
  Lee"); not unread, not previews, not editable.
- Live updates: `room_updated` frames refresh the header, sidebar and panel;
  removed members and deleted groups close open sockets with a notice.
- `Membership` model (adopting the existing members table), `Room.created_by`,
  `Message.kind`; migration `chat/0004_group_admins` gives existing groups an
  admin (earliest member).
- Demo data: group creators, admins and group events.

### Changed
- Clear history moved from the room header into the Details panel.
- Socket membership is checked on every frame, not only on connect.

### Fixed
- Escape closes the innermost open menu or dialog before the Details panel.
- Group action errors are looked up by code from a fixed message table
  instead of returning exception text (CodeQL: information exposure through
  an exception).

## Account UX and username rules

### Added
- Username rules: 3–30 lowercase letters, numbers and `_`, starting with a
  letter, no `_` at the end or twice in a row. The signup field formats as you
  type (capitals to lowercase, spaces to `_`) and explains any broken rule.
- Migration `account/0002_conform_usernames` renames older accounts to the
  rules and prints every rename.
- Account menu: the whole footer row in the chat sidebar (avatar, name,
  @username and a chevron) opens Settings and Sign out.
- Settings sections with their own URLs: Profile (with read-only @username),
  Appearance and Password.

### Changed
- Sign-in ignores letter case and spaces in the username.
- The Theme button is gone from the chat sidebar; signed-in users change the
  theme in Settings → Appearance. Signed-out pages keep their Theme menu.

## Demo data

### Added
- `manage.py seed_demo`: nine demo users (one inactive, one with no chats),
  three groups and four direct chats with 153 messages over ten days, unread
  messages, an edited and a deleted message, cleared history and varied saved
  themes. Seeds once, `--reset` rebuilds, and it refuses to run when debug is
  off.
- Docker seeds the demo data on start in debug mode (`DJANGO_SEED_DEMO`
  turns it off).
- `docs/demo-data.md`: sign-in details, what each account and room is for,
  and things to try.

## Phase 6: documentation

### Added
- `docs/architecture.md`: components diagram, apps and modules, request and
  message flow, presence, security model, front-end layout, scaling notes.
- `CONTRIBUTING.md`: branches, one PR per change, commit style, checks, and
  which docs to update for each kind of change.
- `docs/README.md`: documentation index.
- Screenshots in `docs/images/` (home, create account, chat in light and
  dark, New chat, settings, phone list and room) and a rewritten README with a
  feature list.
- A test that keeps the chat page's query count flat as rooms grow, backing
  the claim in the architecture guide.

### Fixed
- `readme/config_static_files.md`: broken `settings.py` link, examples now use
  this project's files, and a section on how static files are organised here.

## Fixes after phase 5

- Touch screens no longer show Edit and Delete on every one of your messages;
  tap a message to show its actions.

## Phase 5d: presence, typing and unread

### Added
- **Presence**: an inbox socket per page records your connection; people who
  share a room with you see a green dot on your avatar and "Online" in the
  header, and groups show how many members are online. Survives multiple
  processes and crashed processes (90-second window, 30-second ping).
- **Typing indicator**: "Maya Rao is typing…" in the room header, throttled
  on both client and server.
- **Unread counts**: per-room badges, bold unread rooms and the total in the
  browser tab title. Opening a room, reading new messages while the tab is
  visible, or sending a message marks it read.
- Live updates for other rooms: preview, time, order and unread badge.
- `ReadState` and `Connection` models; `read` and `typing` room frames;
  `/inbox/` socket with `presence_snapshot`, `presence` and `room_activity`.

## Phase 5c: message actions and history

### Added
- Edit and delete your own messages: hover or focus actions, inline editing
  (Enter saves, Esc cancels), ↑ in an empty composer to edit your last
  message, a confirmation before deleting. Updates reach everyone live as
  `message_updated` frames; messages show "(edited)" or "Message deleted".
- Infinite scroll: the room opens with the latest 50 messages and loads 50
  more when you scroll to the top, keeping your place.
- `/chat/rooms/<uuid>/messages/` JSON history endpoint.
- `Message.edited_at`, `Message.deleted_at` and a `(room, created_at)` index.

### Changed
- Deleting a message erases its text in the database.
- Room previews skip deleted messages.

## Phase 5b: settings

### Added
- Settings page at `/account/settings/` with Profile (name, email), Appearance
  and Password sections, linked from your name in the chat sidebar.
- `Preference` model: palette, mode and density saved to the account. Pages
  render the saved theme for signed-in users and the theme picker saves each
  change, so the choice follows you across devices.
- The palette picked during signup is saved as the first preference.
- `docs/data-model.md`.

### Changed
- The Show/Hide password control moved into the shared stylesheet so it works
  on light surfaces as well as on the sign-in screens.

## Phase 5a: start chats

### Added
- **New chat** dialog: search people by name or username and open a direct
  chat (reusing an existing one), or name a group and add people as chips.
- `/chat/people/` JSON search, and POST endpoints to start direct chats and
  create groups, with validation (no chats with yourself, group name up to 50
  characters, 1 to 49 other members, active users only).
- Flash notices on the chat screen.

### Fixed
- An empty room no longer shows a bare spine above "No messages yet".

## Phase 4: chat screen

### Added
- Chat screen on the design system: chrome sidebar with your chats, a
  transcript pane and a floating composer. Responsive: full list from 1024px,
  icon rail from 600px, one pane at a time with a back arrow on phones.
- Room list sorted by latest activity with last-message preview and time, and
  "Find a chat" filtering.
- Transcript grouping: one line per message, avatar and name only when the
  sender changes or after a 5-minute gap, day separators, local times, kept
  line breaks.
- Connection status (Connecting…, Live, Reconnecting…), automatic reconnect
  with backoff and a Reload prompt afterwards.
- Composer that grows with the text; Enter sends, Shift+Enter adds a line.
- Clear history now asks for confirmation.
- `name` and `initials` in `save_message` frames.

### Changed
- History shows the latest 200 messages.
- Bootstrap, Bootstrap Icons and the background pattern image are removed
  from the chat page; no page uses Bootstrap any more.
- The room-title template tag is replaced by `chat/presenters.py`.

## Phase 3: home, sign in and create account

### Added
- Public home page at `/` with a sample transcript and a feature spine.
  Signed-in visitors go straight to their chats.
- New sign-in and create-account screens on the design system: a transcript
  panel that ends with a pulsing "now" node for you, inline field errors,
  Show/Hide password, and a Theme menu.
- Create account groups its fields into Account, Name, Password and Theme
  steps on a spine; each node fills in as its step is completed. Choosing a
  palette there applies and saves it on the device.
- `docs/screens.md`: every screen and URL.

### Changed
- The chat moved from `/` to `/chat/`.
- Form inputs carry `autocomplete` values and `aria-invalid` /
  `aria-describedby` for errors. Password help lists the password rules.
- Usernames are validated with Django's username rules; field lengths match
  the user model.
- Bootstrap is no longer used on the account screens. The old account base
  template and stylesheets are removed.

## Phase 2: design system

### Added
- `core` app with the Signal design system: design tokens, base styles and
  components (buttons, fields, notices, avatars, badges, segmented controls,
  transcript spine, composer, app shell).
- Six palettes (Graphite + Coral by default, Midnight + Saffron, Slate +
  Electric, Plum + Rose, Moss + Tangerine, Paper + Red), light, dark or system
  mode, and compact or comfortable density. Choices apply instantly and are
  saved on the device.
- Shared `core/base.html` with a skip link and no theme flash on load.
- Site error pages for 400, 403, CSRF failures, 404 and 500.
- `/styleguide/` component gallery when debugging.
- `docs/design-system.md`.

Existing login, signup and chat screens keep their current look until the
next phases move them onto this base.

## Phase 1: security and bug fixes

### Security
- WebSocket connections now require a signed-in user who is a member of the
  room. Previously anyone, including anonymous visitors, could read and post
  to any room.
- Messages and user names are rendered as text in the browser, closing a
  stored XSS hole. The room title tag no longer marks user names as safe HTML.
- The chat page returns 404 for rooms the user is not a member of instead of
  showing their title and members.
- Logout only accepts POST, so links or images on other sites cannot sign
  users out.
- The login `next` parameter is followed only for same-site URLs.

### Fixed
- Malformed JSON, missing fields and unknown message types no longer crash the
  socket; the sender gets an `error` frame instead of a broadcast.
- Empty and over-long (more than 4000 characters) messages are rejected.
- Clearing a room only notifies the requesting user.
- `wss://` is used on HTTPS pages.
- The chat script no longer fails when the current room is missing from the
  list, or when moment.js cannot load (replaced with `Intl.DateTimeFormat`).
- Room search is case-insensitive and filters as you type; Enter sends a
  message.
- Malformed room ids in the URL return 404 instead of a server error.
- Private rooms without a second member fall back to the room name.
- Signup uses validated form data, saves first and last names, signs the new
  user in and treats usernames case-insensitively when checking for
  duplicates.
- Login authenticates once and shows the same error for unknown users and
  wrong passwords.

## Phase 0: foundation

- Django 5.2 LTS, Channels 4 and Daphne; the project starts on Python 3.12+.
- Settings from environment variables or `.env`; Redis channel layer via
  `REDIS_URL`.
- Chat migrations committed.
- Docker image on Python 3.12; migrations run at start-up.
- pytest suite and CI on Python 3.12 and 3.13.
- README rewritten; setup and testing guides added.

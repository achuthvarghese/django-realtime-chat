# Architecture

Relay is one Django project served by Daphne (ASGI). Ordinary page requests
go through Django views; live features go through two Channels WebSocket
consumers. All state lives in the database; the channel layer only carries
messages between processes.

```mermaid
flowchart LR
    subgraph Browser
        P[Pages<br/>home, auth, chat, settings]
        RS[Room socket<br/>chat.js]
        IS[Inbox socket<br/>inbox.js]
    end

    subgraph Daphne["Daphne (ASGI)"]
        V[Django views<br/>core, account, chat]
        CC[ChatConsumer<br/>/chat/&lt;room&gt;]
        IC[InboxConsumer<br/>/inbox/]
    end

    DB[(Database<br/>users, rooms, messages,<br/>read state, connections,<br/>preferences)]
    CL{{Channel layer<br/>in-memory or Redis}}

    P -- HTTP --> V
    RS -- WebSocket --> CC
    IS -- WebSocket --> IC
    V --> DB
    CC --> DB
    IC --> DB
    CC <--> CL
    IC <--> CL
```

## Apps

| App | Responsibility | Key files |
| --- | --- | --- |
| `core` | Design system, base template, theme options, home page, error pages, style guide, the shared rate limit, the health check, deployment checks | `theme.py`, `context_processors.py`, `ratelimit.py`, `clientip.py`, `checks.py`, `views.py` (`healthz`), `static/core/`, `templates/core/` |
| `account` | Sign in (with the optional authenticator-app second step), create account, sign out, settings, saved appearance, recovery codes, revoking sessions | `forms.py`, `views.py`, `models.py` (`Preference`, `RecoveryCode`, `TOTPDevice`), `recovery.py`, `totp.py`, `sessions.py`, `signals.py`, `throttle.py`, `admin.py`, `management/commands/reset_password.py` |
| `chat` | Rooms, messages, replies, reactions, mentions, whispers, chat screen, starting chats, history, presence, unread | `models.py`, `views.py`, `services.py`, `presenters.py`, `presence.py`, `channels/consumers.py` |
| `realtime_chat` | Settings, URL and WebSocket routing, ASGI/WSGI entry points | `settings.py`, `urls.py`, `asgi.py` |

Inside `chat`, each module has one job:

| Module | Job |
| --- | --- |
| `services.py` | Create rooms (people search, direct chats, groups) and mute them: `set_muted`, `muted_rooms`, `unmute_rooms`. Message search (`search_messages`, `search_excerpt`) and clearing history, with **Also delete my messages** (`delete_own_messages`, `clear_room_for`). Whispers: `resolve_whisper` picks the recipients or refuses (see [Whispers](#whispers)) |
| `groups.py` | Group rules: add, remove, rename, admins, leave, delete; writes group events |
| `live_rooms.py` | After a commit, tell each affected person's inbox sockets that a room was added, changed, removed or needs a refresh, or (to the person alone) that they muted or unmuted rooms (`rooms_muted`). `room_changed` is one frame for every member; `room_added` summaries for any number of people are built with a fixed number of queries. A failed send is skipped and logged once per action (frame type, room id, failed user ids, count), so it never breaks the request |
| `realtime.py` | Channel layer group names and helpers for sending to room and inbox sockets from views. The `*_after_commit` helpers queue room events until the transaction commits, keep their order, send nothing on rollback, and log failed sends |
| `reactions.py` | Reactions: check and save a `react` frame (`set_reaction`), the per-user rate limit (`rate_limited`), and who gets `reactions_updated` (current members who can still see the message) |
| `mentions.py` | Mentions: find the members a text names (`find_mentions`), make a message's `Mention` rows match (`sync_mentions`) and remove them on delete (`clear_mentions`); rows record the text, and every "for you" reader filters by `visible_for` |
| `notifications.py` | Browser notifications (a whisper's body starts "Whisper: "): who is notified about a new message (`for_new_message`) or an added reaction (`for_reaction`), the title and body (100-character excerpt, or a fixed phrase with **Show message text** off), the rate limits, and sending `inbox.notify` to each recipient's inbox after commit. See [Notifications](#notifications) |
| `presenters.py` | Turn rooms and messages into plain data for templates, JSON and sockets, including every message's `reactions` and `mentions` lists and each room's `muted` flag. Whispers: `whisper_to` on each message (`whisper_people`, one query per page), `last_whisper` on room rows |
| `presence.py` | Online status (`Connection`), and unread and mention counts (`ReadState`), and `mark_read`, which tells your other tabs (`room_read`) when it newly read messages |
| `receipts.py` | Read receipts: `receipt_for` (the receipt under your newest message), `seen_frames` and `notify_seen` (the `seen` frame to one author). Both privacy switches are reciprocal (`account/privacy.py`). `mark_read` with `notify=True` costs about 10 queries on a first read of a room, whatever the member count. A whisper's "everyone" is its audience, since only `visible_for` readers count |
| `views.py` | HTTP: chat page, people search, message search (`search`), start chats, history pages, Details panel, group actions, mute |
| `channels/consumers.py` | WebSockets: `ChatConsumer` (one room) and `InboxConsumer` (everything else) |

## Request flow

### Opening a room

1. `GET /chat/?room=<uuid>` checks membership, marks the room
   read and renders the page with the latest 50 messages and the room list
   (previews, unread counts) embedded as JSON. A room you can't open
   redirects to `/chat/` with the same notice whether it's unknown, deleted
   or you're not a member.
2. `chat.js` draws the transcript from that JSON, then opens the room socket.
   `inbox.js` opens the inbox socket.
3. Scrolling to the top fetches `GET /chat/rooms/<uuid>/messages/?before=…`.

### Sending a message

```mermaid
sequenceDiagram
    participant A as Maya's room socket
    participant CC as ChatConsumer
    participant DB as Database
    participant CL as Channel layer
    participant B as Arjun's room socket
    participant IB as Arjun's inbox socket

    A->>CC: {"type": "save_message", "message": "hi"}
    CC->>DB: call A: membership, rate limit, create Message, visible to all members
    CC->>CL: group_send chat_room_<id>
    CL-->>A: save_message
    CL-->>B: save_message
    CC->>DB: call B: mark Maya's ReadState, every member's counts, notifications
    CC->>CL: group_send inbox_user_<id> for each member, all together
    CL-->>IB: room_activity (with Arjun's unread and mention counts, worked out by CC)
```

The room frames go out between the two database calls, so they never wait
for the counts (see [Async consumers](#async-consumers)).

Edits and deletes follow the same path and broadcast `message_updated`,
then send `room_refresh` to the inboxes of the same people.

### Replies

A `save_message` frame with `reply_to` is a reply. `ChatConsumer.reply_target`
looks the original up inside the same transaction as the insert: it must be
in this room, a text or action message, not deleted and visible to the sender. Any other
value raises `CantReply`, and the sender gets the one fixed error "You can't
reply to that message". If the original is removed from the database between
the check and the commit, the foreign key fails, the reply isn't saved and the
sender gets the same error.

`send_message_frame` sends a reply, and later edits or deletes of it, in up
to two group sends: one query finds which recipients can see the original,
those get the full quote, and the rest get only `{"id", "available": false}`.
The inbox `room_activity` frame always carries `"reply_to": null`.

History pages (`views.history_page`, used by the chat page and
`GET /chat/rooms/<uuid>/messages/`) take three queries per page however many
messages are replies or have reactions or mentions. The first loads the messages: the
original and its author are joined in with
`select_related("user", "reply_to__user")`, `.only(...)` limits the columns
to what `message_data` reads (no password hashes or other user fields), and
an `Exists` on the original's `visible_for` rows (same room only) is
annotated as `reply_visible`. `message_data` treats a missing annotation as
"can't see", so nothing leaks by default. The second,
`presenters.reactions_for_messages`, loads every reaction on the page's text
messages as plain tuples (message id, emoji, username, first and last name)
and groups them in Python; it is skipped when the page has no text messages
that aren't deleted. The third, `presenters.mentions_for_messages`, loads
every mention on the page with the person's username and name, and puts each
message's list in the order the text names them. Typing events go only to the
room group. See
[websocket-protocol.md](./websocket-protocol.md) for every frame.

### Whispers

A whisper is a group message that only its sender and the chosen recipients
can see. The page sends the names in `whisper_to` with `save_message` (see
[websocket-protocol.md](./websocket-protocol.md#whispers-whisper_to)). The
server decides the rest inside the save transaction of
`ChatConsumer.handle_save_message`:

1. `services.resolve_whisper` turns the frame into a list of recipients, or
   `None` for a normal message. It accepts only current members other than the
   sender, refuses direct chats and a whisper to everyone else in the group, and
   makes a reply to a whisper go to the same people, whatever the client sent.
   A text that still starts with `/whisper` and has no names is refused, so a
   mistyped command never goes out as plain text. A refusal raises
   `WhisperError`, and the sender gets the fixed message and nothing else.
2. The audience is the sender plus the recipients. The message gets
   `whisper = true`, `whisper_to` (the recipients) and `visible_for` (the
   audience). From here on the save works from the audience only: the room
   frames, mention candidates, counts, notifications and inbox events are
   built from it, never from every member.
3. The `whisper_to` in each frame is the list the server has just chosen.
   Later reads use the `whisper_to` relation. Clearing history removes
   `visible_for` rows but leaves `whisper_to` alone, so the label keeps its
   names and doesn't reveal who cleared the history. Someone who leaves keeps
   their name in the label too.

Who gets what:

| Surface | Who gets it |
| --- | --- |
| Room frames (`save_message`, `message_updated`, `reactions_updated`, `messages_deleted`) | The audience (`visible_to`) |
| `seen` | The author only, as for any message. For a whisper, `everyone` means the audience |
| Inbox frames (`room_activity`, `inbox.message`, `room_refresh`, counts) | The audience |
| Notifications | The audience, with "Whisper: " before the text |
| Mentions | Candidates are the audience only (on save and edit). An `@name` of anyone else stays plain text and gets no `Mention` row |
| History, search and room list | `visible_for` only. A room row's `last_whisper` makes the preview read "Whisper: " |

Late joiners never see a whisper. Recipients are fixed when the message is
sent. Admins of the group get no extra access. Typing isn't checked on the
server: the page sends no `typing` frame while it is writing a whisper, and
that is the only protection.

Two things to know about the rest of the system:

- Django's `/admin` shows whisper text and its recipients to staff on the
  message change page. Staff get no other route to a whisper: the admin
  doesn't change who can see it in the app.
- Someone removed from the group and added again gets back every message
  they could see before, whispers included, and gets replies to them. This
  is the same as for any message, because leaving doesn't remove their
  `visible_for` rows.

### Reactions

A `react` frame goes to `ChatConsumer.handle_react`, which first checks the
rate limit and then calls `chat/reactions.py: set_reaction`:

1. The frame's `id`, `emoji` and `on` are checked before any query. Anything
   wrong raises `CantReact`, and the sender gets the one fixed error "You
   can't react to that message".
2. Reads alone settle refusals and no-ops: the message must be in this room,
   a text or action message, not deleted and visible to the sender, and if the
   reaction is already as asked, the sender's socket gets the current state
   and nothing is written.
3. Otherwise the check runs again inside one `IMMEDIATE` transaction, which
   holds the write lock, so a delete can't slip in between and leave a
   reaction on a deleted message. The row is added or removed, and the
   `reactions_updated` frame is queued with `broadcast_frame_after_commit`
   to current members who can still see the message.

Deleting a message removes its reactions in the same transaction, and the
deleted message's `message_updated` carries `"reactions": []`.

The rate limit (`rate_limited`) uses `core/ratelimit.py` and keeps each
user's recent `react` times in the Django cache under `react:<user id>`: at most 10 frames in 5 seconds,
shared by all of the user's sockets, so reconnecting or opening more tabs
doesn't reset it. A locked database answers `503` instead of closing the
socket.

### Mentions

A new message's mentions are found and saved in the same transaction as the
message: `chat/mentions.py: find_mentions` matches the text against the
room's current members other than the sender (see
[the data model](./data-model.md#chatmention) for the rules), and
`sync_mentions` writes the `Mention` rows. The parser folds the text once,
groups candidates by username length so each `@` costs one lookup per
distinct length, and looks at no more than 200 `@` signs, so a crafted 4,000
character message stays cheap.

An edit runs the same match against current members other than the author,
inside a transaction that only updates the message while it isn't deleted,
then adds and removes rows to match; `message_updated` carries the new list.
A delete removes the rows with the reactions. **Clear history**
(`handle_clear_room`) hides the messages for you in one transaction and leaves
the mention rows alone, so the author's view doesn't change. Your "@" count
drops because the messages are no longer in your `visible_for`. With
**Also delete my messages**, the same transaction also deletes your own
messages in the room for everyone, with their reactions and mention rows (see
[websocket-protocol.md](./websocket-protocol.md#clear_room-to-all-of-the-requesting-users-sockets-in-the-room)).

In a whisper the candidates are its audience only (the sender and the
recipients), on save and on edit. An `@name` of anyone else stays plain text.

Counts live in `chat/presence.py`:

- `unread_and_mentions(user, room_ids)` gives each room's unread count and
  how many of those are for you, in one grouped query for any number of
  rooms. Each room's `last_read_at` is a correlated subquery, and "for you"
  is two uncorrelated `IN` subqueries: messages that mention you, and replies
  to your own messages that you can still see. Groups only; direct chats are
  always 0. `rooms_for` (the page and `GET /chat/rooms/summaries/`) uses it.
- `room_counts_for_users(room_id, user_pks, group)` gives every listed
  person's counts for one room in one query. `ChatConsumer.inbox_events`
  uses it once per new message, so each `inbox.message` event carries its
  member's `counts`, and inbox sockets run no query for them. Each person's
  count is a correlated `COUNT` over at most `COUNT_CAP` rows.
- `room_counts(user, room_id, group)` counts one person's unread and mentions
  for one room. An inbox socket uses it only for an `inbox.message` event
  without `counts` (three small queries). It reads the user's `ReadState`
  first, so both counts use the `(room, created_at)` index range, and doesn't
  load the room: the event says whether it's a group.
- `presenters.room_summaries_for_users` (for `room_added`) finds each
  person's last visible message among the room's newest `COUNT_CAP`
  messages, with a per-person fallback, and takes the counts from
  `room_counts_for_users`.
- All counts stop at 100 (`COUNT_CAP`) per room, so a chat with years of
  unread history costs no more than a busy day; the page shows "99+".

The `inbox.message` event carries the room type, the author's id, the
mentioned ids and, for a reply, the original's author if they can still see
it. Each inbox socket uses them to set `for_you` and drops them: the client
frame has only `unread`, `mentions`, `for_you` and the message. The event
also carries `counts`, the member's `[unread, mentions]` from the sender.

Inbox sends for one message (the `room_activity` events, and `notify`
frames) run together through `realtime.send_to_inboxes`: one hop into the
event loop, with the sends concurrent. A failed send is logged and skipped.

### Message search

`GET /chat/search/?q=` (`chat/views.py: search`) is the search behind the
command palette. It trims the query and keeps at most 100 characters. Under
2 characters it returns `{"results": []}` without using the rate limit.
`services.search_messages` then runs one query, joined to the rooms you are in
now, that keeps only messages in your `visible_for` that aren't deleted and
are text or action messages, and matches `content__icontains`. It orders by
newest first and takes 20 rows, with the author and room loaded in the same
query and their members in a second one. `search_excerpt` cuts a one-line
excerpt of up to 120 characters around the first match. The view returns plain
text and the page inserts it as text.

The search counts as `search:<user id>` in the rate limit (20 per 10 seconds).
There is no index on the text, so a search reads every message the user can
see. The matching is the database's `LIKE`: on SQLite it folds case for ASCII
letters only (see [Known limits](./screens.md#known-limits)).

### Notifications

The server decides who is notified and what it says; the page decides only
whether this tab shows it.

1. `handle_save_message` loads the room's `Membership` rows with their users
   (one query, inside the save transaction). In the second database call,
   after the room frames, `notifications.new_message_events` runs
   `for_new_message` (its events are sent after the inbox updates, so a
   socket gets `room_activity` first). `for_new_message` picks the candidates: the other member of a direct chat
   unless they muted it, or in a group the mentioned members and the
   replied-to author who can still see the original (muted groups included).
   It drops the author, loads the candidates' `Preference` rows in one query
   (none when there are no candidates), applies the `notify_*` settings and
   builds the payloads. Edits never call it.
2. `chat/reactions.py: set_reaction`, when a reaction is added, calls
   `notify_reaction` with the room and the audience it already worked out.
   `for_reaction` checks that the author isn't the reactor, is in the
   audience, hasn't muted the chat and has `notify_reactions` on (two
   queries).
3. `send` checks the rate limits with `core/ratelimit.py` in two batched
   rounds (`hit_many`: the sender cap for everyone, then the overall cap for
   the ones under it), then builds `{"type": "inbox.notify", "data": <frame>}`
   for each recipient (`events_for`); the consumer sends them to the inbox
   groups all together with `realtime.asend_to_inboxes` (`send` does both
   steps for sync callers). `InboxConsumer.inbox_notify` forwards `data`
   as the `notify` frame (see [websocket-protocol.md](./websocket-protocol.md#notifications-in-the-browser)).
   A failed build or send is logged and skipped.

`core/ratelimit.py: hit(key, limit, window)` is a sliding window kept in the
Django cache: it returns `True` and records the event when fewer than
`limit` events happened in the last `window` seconds. A refused event isn't
recorded. Read and write aren't atomic, so racing callers can slip a few
over. `hit_many(requests)` does the same for many `(key, limit, window)`
requests in one `get_many` and one `set_many` per window length, and returns
a list of booleans. Keys: `react:<user>` (10 per 5 s), `notify:<recipient>:<sender>` (3 per
60 s), `notify:<recipient>` (10 per 60 s), `notify-react:<reactor>:<message>:<emoji>`
(1 per 300 s). The other limits are in [Rate limits](#rate-limits).

In the browser:

- `core/js/tabs.js` (every signed-in page, `window.relayTabs`) tracks which
  Relay tabs are visible over the `relay-visibility` BroadcastChannel. Tabs
  post only when their visibility changes (`visible`, `hidden`, `gone` on
  `pagehide`); a new tab says `hello` and visible tabs answer. A tab that
  hid in the last 2 seconds still counts as visible. It elects one hidden
  tab to show each notification (a Web Lock, or 150 ms of claims without
  one), relays `read` (a room was opened) and `deleted` (a message was
  deleted) messages between tabs, and holds the support check: no
  `Notification`, a mobile browser, or a constructor that threw before
  (`localStorage` `relay.notify.unsupported`) means not supported.
- `chat/js/inbox.js` dispatches each `notify` frame as a `relay:notify`
  event, and each `rooms_muted` frame as `relay:rooms-muted` (for the
  Details toggle) after updating the rows.
- `chat/js/notifications.js` (chat page) shows a `relay:notify` event when
  the browser supports it, the page is a secure context, permission is
  granted, `relay.notify.device` is `on`, the tab is hidden, no other tab is
  visible and this tab wins the election. It keeps the shown notifications
  by tag and closes a room's when the room is opened or the tab becomes
  visible (and tells other tabs with `read`), and a message's when
  `chat.js` reports it deleted (`relay:message-deleted`, passed on as
  `deleted`). A click focuses the window and opens the room.
- `account/js/settings-notifications.js` runs Settings → Notifications: the
  device switch (asks permission only on Turn on), single-field saves and
  Unmute selected in place.

### Presence

Each inbox socket stores a `Connection` row and pings every 30 seconds. A user
is online while one of their connections was seen in the last 90 seconds.
When a user's first connection opens or last one closes, everyone who shares
a room with them gets a `presence` frame. Because this lives in the database,
it works across several Daphne processes, and connections from a crashed
process simply expire.

## Rate limits

All limits use `core/ratelimit.py` and the Django cache. `hit(key, limit,
window)` counts and refuses in one call. Sign-in uses two steps instead:
`exceeded(key, limit, window)` checks without counting, and `record(key,
window)` counts one event. Only failed sign-ins are recorded, so successful
ones never count against the user. `hit_many` checks a batch of keys in two
cache calls (the notification limits use it, see [Notifications](#notifications)).

| Limit | Key | Code |
| --- | --- | --- |
| Failed sign-ins, 5 per 15 minutes per account | `login:user:<normalised username>` | `account/throttle.py` (used by `UserLoginForm`; the admin sign-in redirects to the site sign-in) |
| Failed sign-ins, 20 per 15 minutes per client address | `login:ip:<client address>` | `account/throttle.py` |
| Sign-up attempts, 5 per hour | `signup:<client address>` (every POST counts) | `account/views.py: user_signup` |
| Failed recovery-code resets, 5 per 15 minutes per username | `recover:user:<normalised username>` | `account/views.py: recover` (`account/throttle.py`, scope `recover`) |
| Failed recovery-code resets, 20 per 15 minutes per client address | `recover:ip:<client address>` | `account/views.py: recover` |
| Failed second-step codes, and failed codes when turning the authenticator app on or off, 5 per 15 minutes per username | `2fa:user:<username>` | `account/views.py: login_verify, totp_confirm, totp_disable` (`account/throttle.py`, scope `2fa`) |
| The same, 20 per 15 minutes per client address | `2fa:ip:<client address>` | the same views |
| Write frames, 20 per 10 seconds | `ws:write:<user id>` (all of the user's sockets) | `chat/channels/consumers.py: allow_write` |
| Message search, 20 per 10 seconds (queries of 2 or more characters) | `search:<user id>` | `chat/views.py: search` |

A refused search gets HTTP `429` with `{"error": "Slow down"}`. A refused write
frame gets a `429` error frame. A socket that sends 20 refused
write frames without an accepted one in between is closed with `4429`. A
refused sign-in shows the same message as a wrong password, and a refused
sign-up gets HTTP `429` with the form. A wrong current password on the
Recovery codes form counts as a failed sign-in.

A refused recovery-code reset gets HTTP `429` and "Too many attempts. Please
try again later." The recovery counters are separate from the sign-in ones.
The form checks the password rules first, so those errors never count. The
limit is checked next, and only then is the code looked at. Each wrong code
counts as one failure.

Sign-in counts failures only. The username is normalised first (trimmed, lower
case, runs of spaces or underscores merged into one underscore), so spelling
variants share one counter. The admin sign-in goes through the site sign-in, so it uses the same counters.

The client address comes from `core/clientip.py: client_ip`. Behind the
Cloudflare Tunnel the peer address is the tunnel, so the visitor's address is
in `CF-Connecting-IP`. That header is believed only when `RELAY_TRUST_CLOUDFLARE`
is on **and** the connecting peer is in `RELAY_TRUSTED_PROXIES` (default
loopback and `172.16.0.0/12`). Anyone else can send the header. A malformed
value falls back to the peer address. `X-Forwarded-For` is never read.

**Redis timeout.** With `REDIS_URL` set, the channel layer and the cache both
use `socket_timeout` 10 seconds (`REDIS_SOCKET_TIMEOUT`). The channel layer
waits up to 5 seconds on each blocking pop, and redis-py 8 times out a read at
5 seconds by default. An idle socket could then fail with `TimeoutError`. Keep
the socket timeout above the blocking pop when you change either.

**Redis pool size.** The channel layer's connection pool allows 1,000
connections (`REDIS_MAX_CONNECTIONS`); redis-py's default of 100 raised "Too
many connections" when about 150 async sockets closed at once. In that burst a
contact can occasionally miss one `presence` offline frame; the inbox `ping`
snapshot (every 30 seconds) corrects it.

## Recovery codes

`account/recovery.py` holds the logic; the data is described in
[data-model.md](./data-model.md#accountrecoverycode).

- `generate(user)` replaces the user's set with 10 new codes and returns them
  in plain text. The plain codes are never stored, so they can't be shown
  again later. The user row is locked (`select_for_update`) and the old rows
  are deleted and the new ones inserted in one transaction, so two requests
  can't leave a mix of sets.
- `verify_and_consume(username, code)` looks up the hash with one query and
  claims the code with a conditional update (`used_at IS NULL`). Two requests
  with the same code: one claims it, the other gets nothing. It returns `None`
  for an unknown or inactive user, a wrong code, a used code or no codes. The
  hash is always computed, so the timing doesn't reveal which case it was.
- The key is `RECOVERY_CODE_KEY` (`DJANGO_RECOVERY_CODE_KEY`) when set, and
  otherwise a SHA-256 digest of `SECRET_KEY`. Rotating `SECRET_KEY` without
  setting the key invalidates every code. See [setup.md](./setup.md#environment-variables).
- Codes are compared after lowercasing and removing spaces and dashes.

## Authenticator app

The optional second step of sign-in is a TOTP app (RFC 6238: 6 digits, 30-second
steps, SHA-1). `account/totp.py` holds the logic; the data is described in
[data-model.md](./data-model.md#accounttotpdevice). Users turn it on in
[Settings → Security](./screens.md#settings--security).

- **Password first.** When the password is right and 2FA is on, the view does
  not sign the user in. It stores `request.session["2fa_pending"]` (user id,
  the password hash, the time and the safe `next` URL) after `cycle_key()`,
  then redirects to `/account/login/verify/`.
- **Only step two signs in.** Until the code is checked, the session is
  anonymous, so no page or socket ever sees a half-signed-in user.
- **Pending state ends** when it is used, cancelled, after 5 minutes, or when
  the password changes. The stored password hash no longer matches after a
  change or reset, so the pending state is dropped.
- **What step two accepts.** A six-digit code is checked as an authenticator
  code. Anything else is checked as a recovery code, which is used up. A
  recovery code is never six digits, so the two can't be confused.
- **Recover is recovery-only.** `/account/recover/` accepts recovery codes only.
  An authenticator code there would be a single factor for a password reset.
  An operator removes a lost device with `reset_password --remove-2fa`.
- **Replay.** A code's time step is claimed once (`last_used_step`, one
  conditional update). Codes from the previous and next step are accepted, so
  clock drift is tolerated.
- **Keys.** The base32 key is encrypted with Fernet. The keys come from
  `DJANGO_TOTP_KEY` (comma-separated, the first encrypts) or, when unset, are
  derived from `SECRET_KEY`. Undecryptable keys are logged and treated as no
  device: sign-in then takes recovery codes only. See
  [setup.md](./setup.md#environment-variables).
- **Setup.** Setup starts with the current password. The QR code is built on
  the server as inline SVG (no request to another site), and the page that
  shows it is sent with `Cache-Control: no-store`. Turning it on needs a code
  from the app. If the user has no recovery codes, a set is made then.
  Turning it on or off signs out the other devices.
- **Limits.** Second-step codes, and codes checked when turning the app on or
  off, share the `2fa` counters (see [Rate limits](#rate-limits)). A correct code clears the account's `2fa:user:` count (`throttle.clear_account`); the per-address count stays, so guessing across accounts is still capped.
- **Admin.** The admin sign-in goes through the same two steps
  (`account/admin.py: admin_login` redirects to the site sign-in). Superusers can
  remove a user's app with the "Remove authenticator app" action, and the user
  list has a "2FA" column.

## Signing out other sessions

`account/sessions.py: revoke_sessions(user, keep_session_key=None)` does two
things: it deletes the user's other database sessions, and it sends
`session.revoked` to the group `user_<pk>`, which closes every socket of the
user with `4001` (see [websocket-protocol.md](./websocket-protocol.md#session-changes-4001)).
Failures are logged, not raised, because the password is already saved.

- The session table has no user column, so `revoke_sessions` scans every
  unexpired session and decodes it. That is fine at self-hosted scale;
  revisit it if a deployment has very many live sessions.
- Views that keep the current browser signed in (Change password, "Sign out
  other devices", the recovery reset, turning the authenticator app on or off) pass the current session key as
  `keep_session_key`. Before that, they rotate the key
  (`update_session_auth_hash` or `request.session.cycle_key()`), so a copy of
  the old cookie stops working.
- Sign out (`user_logout`) doesn't revoke other sessions: it calls
  `sessions.close_session_sockets(key)` with the signed-out session's key, so
  only that browser's other tabs close (`session_<hash>` group) and go to
  sign-in.
- `account/signals.py` runs the same revoke on any `User` save that changes
  the password or turns off `is_active`. That covers the admin, a shell and
  `changepassword`. Code that saves on purpose inside a view wraps the save in
  `sessions.handling_revocation()` and calls `revoke_sessions` itself.
- A save with `update_fields=["password"]` alone is treated as Django's
  automatic hash upgrade at sign-in and is ignored by the hook. Code that saves
  only the password on purpose must call `revoke_sessions` itself, as the
  `reset_password` command and the recovery reset do.
- Both socket types join `user_<pk>` before they are accepted, and leave it
  on disconnect. Nothing else in the protocol changes.
- New recovery codes wait in the session only for the redirect after they are
  created (the Post/Redirect/Get pattern), for at most 5 minutes. The next
  Security page shows them once and removes them; any other Settings page
  drops them unseen. The page is sent with `Cache-Control: no-store`.

## Health check

`GET /healthz` (`core/views.py: healthz`, no trailing slash) answers for the
container, the tunnel and monitoring. It needs no login and returns no secrets:

```json
{"status": "ok", "version": "1.2.3", "db": "ok", "redis": "ok"}
```

- The answer is cached for 5 seconds per process (`HEALTH_CACHE_SECONDS`), so
  polling can't load the database or Redis. A failed check shows within 5 seconds.
- `version` is `RELAY_VERSION` (`dev` outside the image).
- `db` is `ok` or `error` after `SELECT 1`.
- `redis` is `disabled` when `REDIS_URL` is unset, otherwise `ok` or `error`
  after a `PING` with a 2-second timeout.
- `status` is `ok` unless `db` or `redis` is `error`. The response is `200`
  when `status` is `ok` and `503` otherwise. It is sent with `Cache-Control:
  no-store`.

The path is exempt from the HTTPS redirect (`SECURE_REDIRECT_EXEMPT`), so it
answers over plain HTTP on the server. Django still checks the `Host` header
against `ALLOWED_HOSTS`. The Docker `HEALTHCHECK` and `scripts/deploy.sh` send
`RELAY_HEALTH_HOST` when it is set, otherwise the first allowed host. See [deploy.md](./deploy.md#healthz-returns-400-or-the-wrong-host).

## Deployment checks and HTTPS

Outside debug mode, `settings.py` turns on HTTPS hardening: secure session and
CSRF cookies, `SECURE_PROXY_SSL_HEADER` (`X-Forwarded-Proto: https`), HSTS from
`DJANGO_SECURE_HSTS_SECONDS`, HTTP to HTTPS redirect from
`DJANGO_SECURE_SSL_REDIRECT`, `same-origin` referrers, `nosniff` and a
Content-Security-Policy (`core/middleware.py`; replace it with `DJANGO_CSP`).
The policy allows Google Fonts and nothing else outside the site. The templates
have no inline scripts; their scripts are static files.

Relay's system checks (`core/checks.py`) report `*` or an empty `ALLOWED_HOSTS`
as errors, and an empty `CSRF_TRUSTED_ORIGINS` as a warning. `check --deploy`
also warns (`relay.W002`) when `RELAY_TRUST_CLOUDFLARE` is off, because every
visitor then shares one address for the address-based limits. The admin lives at
`DJANGO_ADMIN_PATH`. Logs go to stdout. The full list of variables is in
[setup.md](./setup.md#environment-variables).

## Security model

| Concern | Where it's handled |
| --- | --- |
| Signed-in only | `login_required` on views; consumers close with `4401` for anonymous users |
| Sessions after a password change | Every other session is deleted and the user's sockets close with `4001`; see [Signing out other sessions](#signing-out-other-sessions) |
| Recovery codes | Only a keyed hash is stored (HMAC-SHA256), codes are one-time and a reset signs out every other session. See [Recovery codes](#recovery-codes) |
| Authenticator app | The key is stored encrypted (Fernet). A code works once per step, and the second step doesn't sign in until the code is checked. Recover accepts recovery codes only. See [Authenticator app](#authenticator-app) |
| Brute force and flooding | Sign-in (5 per account, 20 per address), sign-up (5 per hour per address) and socket writes (20 per 10 seconds per user) are rate limited; see [Rate limits](#rate-limits). Refusals use the same messages as ordinary errors |
| Client address | `REMOTE_ADDR`, or `CF-Connecting-IP` only when `RELAY_TRUST_CLOUDFLARE` is on and the peer is in `RELAY_TRUSTED_PROXIES`. `X-Forwarded-For` is never trusted |
| Browser scripts and styles | A Content-Security-Policy header limits scripts, styles, fonts and connections to the site (plus Google Fonts and WebSockets) |
| Transport | Outside debug: HTTPS redirect, HSTS, secure cookies; see [Deployment checks and HTTPS](#deployment-checks-and-https) |
| Room membership | Views look rooms up through `request.user.rooms`; `ChatConsumer` checks membership on connect **and on every frame**, and removal or deletion closes open sockets (`4403`/`4404`). On connect it joins the room group before checking, so a removal can't slip between the two |
| Message visibility | Room events about messages carry the ids of the people allowed to see them (`visible_to`); each socket drops the frame unless its user is listed. People who cleared their history, joined later or were just removed don't get the text. See [websocket-protocol.md](./websocket-protocol.md#who-gets-room-frames) |
| Group permissions | `chat/groups.py` checks admin rights server-side for rename, remove, admin changes and delete; the panel only hides controls |
| Reply quotes | A quote's author and text go only to people who can see the original. Everyone else gets only its id with `"available": false`, on the page, in history and in every frame; inbox frames carry no quote. A refused reply gets one fixed error whatever the reason, and `?before=` in history accepts only messages you can see, since hidden ids now reach the client as `reply_to.id` |
| Mentions | Mention lists, "@" counts and `for_you` reach only people who can see the message: counts and history filter on `visible_for`, and frames use the same `visible_to` lists as the message. Edits match against current members other than the author, not against who can still see the message, so the author can't tell who cleared their history. Clearing your history keeps mention rows; they stop counting for you, since the messages are hidden. A reply counts as "for you" only while you can see your original. The server-only ids in `inbox.message` events never reach the client |
| Notifications | Built on the server per recipient, only for current members who can see the message (`visible_for`, and the reply author only while they can see the original). With **Show message text** off the frame has no message text. Titles and bodies are plain text, and the page shows them with the `Notification` API (never as HTML) and builds the click link from the room id, not the frame's `url`. Mute and unmute change only your own `Membership` (404 for rooms you're not in; Unmute selected ignores other ids and looks at 500 at most) and tell only your own tabs. Redirects after a mute accept only a same-site `next` |
| Reactions | Reactions and the names of who reacted go only to people who can see the message: on the page, in history and in `reactions_updated` (current members in the message's `visible_for`). A refused `react` gets one fixed error whatever the reason, and each user may send at most 10 `react` frames in 5 seconds |
| Message ownership | Edit and delete only match the sender's own, undeleted, non-system messages. **Also delete my messages** only deletes your own undeleted text and action messages in that room |
| Message search | `GET /chat/search/` returns only messages in rooms you are in now and in your `visible_for`, never deleted or system messages. Its `excerpt` and `name` are plain text. The query is rate limited, and a short query never reaches the database |
| Whispers | Every frame, inbox event, count, notification, mention candidate, preview, search hit, history page and receipt uses the audience (`visible_for`, and the recipient list the server fixed at send), so a non-recipient gets no row, count or notification about a whisper. Checks live in `services.resolve_whisper` and `handle_save_message`. Django `/admin` still shows whisper content to staff. Typing suppression is client-only. See [Whispers](#whispers) |
| Cross-site WebSockets | `AllowedHostsOriginValidator` checks the `Origin` header against `ALLOWED_HOSTS` |
| XSS | Templates autoescape; scripts build messages with text nodes, never `innerHTML`; initial data uses `json_script` |
| CSRF | Django's middleware; theme saves send the token from `<meta name="csrf-token">` |
| Open redirects | The login `next` parameter must be same-site |
| Secrets | Read from the environment; a secret key is required when debug is off |

## Front end

No build step. Each screen has one stylesheet and at most two scripts, all
plain CSS and JavaScript:

| Layer | Files |
| --- | --- |
| Tokens and components | `core/static/core/css/tokens.css`, `relay.css` |
| Theme | `core/static/core/js/theme.js` plus an inline script in `core/base.html` that applies the theme before first paint |
| Screens | `core/css/home.css`, `account/css/auth.css`, `account/css/settings.css`, `chat/css/chat.css` |
| Behaviour | `core/js/tabs.js` (every signed-in page), `account/js/auth.js`, `account/js/settings-notifications.js`, `chat/js/chat.js`, `chat/js/inbox.js`, `chat/js/details.js`, `chat/js/notifications.js`, `chat/js/new-chat.js`, `chat/js/palette.js` (the command palette, chat page only) |

The only external resource is Google Fonts (Sora, Manrope, JetBrains Mono),
each with a system-font fallback. See [design-system.md](./design-system.md).

## Async consumers

Channels runs every synchronous consumer, and every `database_sync_to_async`
call, on one shared thread (`thread_sensitive=True`, the default). With sync
consumers a slow handler in one room made every other socket wait, even for
frames that need no database. Since Phase 13 `ChatConsumer` and
`InboxConsumer` are `AsyncWebsocketConsumer`s split in two layers:

- **Async layer** (`connect`, `receive`, `flush`, the event handlers such as
  `chat_response`, `membership_revoked`, `room_deleted`, `session_revoked` and
  all `inbox_*`): only sends and group joins. No database, no
  `async_to_sync`. `InboxConsumer.inbox_message` no longer has a fallback
  that counted unread messages itself: the one producer always sends
  `counts`.
- **Sync core** (`ChatConsumer.handle_frame` and the `handle_*` methods,
  `InboxConsumer.open`, `close_and_list`, `ping`): the old handler bodies,
  called through `database_sync_to_async`. They send nothing. A core call
  returns an *outbox*, a list of `("json", frame)`, `("room", event)`,
  `("inboxes", [(user pk, event), ...])`, `("close", code)` and
  `("then", function)` items that `flush` sends in order.

How a frame runs:

1. `receive` parses the JSON (bad JSON is answered without the database).
2. One sync call checks membership on every frame, applies the write rate
   limit and runs the handler. Errors, `clear_room`, edits and deletes need
   nothing more; `transaction.atomic` blocks and the `on_commit` sends queued
   inside them stay within that one call and never span an `await`.
3. `save_message` makes two calls. Call A saves the message and returns the
   room frames and a `then` item. `flush` sends the room frames, then starts
   call B in the background: mark the room read for the sender (guarded: a
   locked database is logged, not fatal), work out every member's counts and
   build the notifications. Its inbox events are sent with
   `realtime.asend_to_inboxes`, the `room_activity` events first and then the
   notifications. A failure in B is logged and skipped; the message is
   already saved and shown. Running B in the background lets the sender's own
   echo through at once. A socket's calls B run in the order queued (each
   waits for the one before with `asyncio.wait`, so cancelling one never
   cancels another). A done-callback retrieves every call B's outcome, so a
   failure or cancellation is logged (ids only) and never "never retrieved".
   `flush` schedules the `then` items even if an earlier send failed or the
   task is cancelled. `disconnect` waits for the last call B with
   `asyncio.wait`, which neither cancels it when `disconnect` is cancelled nor
   on timeout, for at most `FOLLOWUP_GRACE` (10 s, logged) before it leaves
   the groups. Call B first re-reads the room's current memberships (one
   query) and drops members removed since the save, so nobody gets room
   activity or a mention notification after `room_removed`.
   `presence.mark_read` is monotonic: a late call with an older time never
   moves `last_read_at` back past a later `read` frame.
4a. `typing` frames skip the shared database thread. The consumer remembers
   that the user is a member (set at connect, cleared by the
   `membership.revoked` and `room.deleted` events) and re-checks the
   database only when that is older than `TYPING_MEMBER_TTL` (5 s); the
   one-per-second limit is in memory. Every other frame still checks
   membership in the database each time.
4. The inbox socket connects with one call (record the connection, list the
   contacts and who is online), and disconnects with one; the presence frames
   to the contacts go out together.

`ChatConsumer.connect` keeps join-then-check: it joins the user group and the
room group, and only then checks membership (one sync call); a removal or a
session revoke in between reaches the socket as an event right after
`accept`. Refusals use the same codes as before (`4401`, `4403`, `4404`).

`thread_sensitive` stays `True`: the database connection belongs to that
thread (SQLite and the `IMMEDIATE` transaction mode in particular), so
database work stays serialised on it by design. The gain is that nothing else
queues behind it. One more thing had to go: `AsyncConsumer.dispatch` calls
`aclose_old_connections()` before every frame and event, itself a call on the
shared thread. `PureDispatchMixin` skips it; `database_sync_to_async` already
closes stale connections around each call.

For sync code (views, services) that sends, `realtime.send_to_inboxes` and
`send_to_room` still use `async_to_sync` and must never run on the event loop
thread; async code uses `asend_to_inboxes` and `asend_to_room`.
`asend_to_inboxes` keeps at most `INBOX_SEND_CONCURRENCY` (20) group sends in
flight across the whole process (one `asyncio.Semaphore` per event loop,
shared by every call), so a burst such as 150 sockets disconnecting
and fanning presence out stays inside the channels_redis connection pool
instead of failing with "Too many connections"; no frame is dropped.

## Scaling notes

- Use Redis (`REDIS_URL`) for the channel layer as soon as more than one
  process serves WebSockets.
- All processes must share one database; SQLite suits a single host, so use
  PostgreSQL beyond that (only `DATABASES` needs changing).
- History is paged and room lists are built with a fixed number of queries,
  so page cost does not grow with message count. Unread and mention counts
  use one grouped query per page load. Each new message needs one query for
  every member's counts (`room_counts_for_users`), and each inbox socket runs
  none; every count is capped at 100 rows.
- Both consumers are async (see [Async consumers](#async-consumers)), so a
  busy room no longer delays other sockets' frames: sending needs no turn on
  the one thread Channels runs database work on. A new message's room frames
  go out before its counts are worked out. Measurements: see the Phase 13
  pull request.
- The `react` rate limit lives in the Django cache. With `REDIS_URL` set the
  cache is Redis, shared by every process, so each user has one window;
  without it the cache is in-memory per process (see
  [setup.md](./setup.md#production-notes)). The notification limits, the
  sign-in and sign-up limits and the socket write limit use the same cache and
  need Redis in the same way.
- Redis socket timeout is 10 seconds for the channel layer and the cache (see
  [Rate limits](#rate-limits)).
- The production stack in [deploy.md](./deploy.md) runs one `app` container
  with Redis beside it. `docker-compose.prod.yml` does not set up several app
  containers; running more would need changes to the published port and the
  database, and is not tested.

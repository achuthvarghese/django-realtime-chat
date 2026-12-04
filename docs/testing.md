# Testing

The suite uses pytest with pytest-django and pytest-asyncio.

```sh
pip install -r requirements-dev.txt
pytest
```

Tests run with `realtime_chat.settings_test`, which fills in a test secret key,
turns debug off, turns off the HTTPS redirect, forces the in-memory channel
layer, skips WhiteNoise and uses a fast password hasher. No `.env` or Redis is
needed. `conftest.py` clears the Django cache before and after every test,
since the rate limits live there, and closes any WebSocket communicator a test
left open, so a forgotten socket can't stall the next test. `pytest-timeout`
fails a test that runs longer than 120 seconds and prints every thread's stack
(set in `pyproject.toml`).

Two switches run the same suite against other services:

| Variable | Effect |
| --- | --- |
| `DATABASE_URL=postgres://…` | Runs every test on PostgreSQL. SQLite-only tests (`TestBusyDatabase`) skip |
| `RELAY_TEST_REDIS_URL=redis://…` | Runs the Redis channel-layer test. The test settings drop `REDIS_URL`, so this variable is separate |

```sh
DATABASE_URL=postgres://relay:relay-test@localhost:5432/relay pytest
RELAY_TEST_REDIS_URL=redis://localhost:6379/0 pytest
```

## Layout

| File | Covers |
| --- | --- |
| `account/tests.py` | Login, signup, logout, `next` redirects, validation, the auth screens, settings sections, saved appearance, username rules and the rename migration, case-insensitive sign-in, account menu |
| `core/tests.py` | Theme options, palette keys in sync across Python/CSS/JS, base template, error pages, home page, demo data seeding (including the seeded reactions, mentions and "@" counts, and the seeded mutes and notification settings with Maya's tab title sum of 7) |
| `account/test_signout_sockets.py` | Signing out closes that browser session's other inbox and room sockets with `4001` (a reconnect with the old cookie gets `4401`); another browser of the same person stays connected |
| `account/test_recovery.py` | Recovery codes: generating and consuming codes (format, one-time use, normalising, the set replacing the old one), the reset page (success, the generic failure, rate limits, password errors not counting), the Security page (create, regenerate, turn off, wrong password, no-store, the old address), signing out other sessions and sockets (sessions deleted, the current one kept, both socket types close with `4001`), `reset_password`, the admin (password change signs out, read-only list, superuser-only revoke) and `seed_demo` printing codes; a signed-out inbox socket is accepted, then closed with `4401` |
| `account/test_totp.py` | The authenticator app: the key is encrypted at rest, setup (QR and key, restarting replaces the key, cannot restart when on, expiry, cleanup), codes (drift window, one use per step, spaces ignored, key rotation, an undecryptable key), turning it on and off (password, app or recovery code, throttle, other devices signed out, replayed codes), two-step sign-in (password alone doesn't sign in, pending expiry, a password reset ends it, cancel needs POST, recovery code at step two, throttle, `next`), the admin sign-in redirect, the Security page (no caching, query count), the recover page accepting recovery codes only, `reset_password --remove-2fa` and the admin action |
| `core/test_production.py` | The health check, the version label, client addresses, the sign-in, sign-up and socket write limits, production settings, the deployment checks and the Redis timeout, listed below |
| `chat/test_palette.py` | Message search, `/me` action messages, delete for everyone with Clear history, and the `/chat/?room=&message=` jump parameter, listed below |
| `chat/test_mute.py` | Mute and Settings → Notifications, listed below |
| `chat/test_notifications.py` | Browser notifications, listed below |
| `chat/test_whispers.py` | Whispers (phase C3): sending and its refusals, replies, frames, inbox, reading, clearing, query counts, the `/whisper` guard, and re-added members, listed below |
| `chat/test_polish.py` | Phase 11c: `room_read` and `mark_read` (`TestRoomRead`, `TestRoomReadFrame`), `added_by` on `room_added` (`TestAddedBy`), and a correct 2FA code clearing the account's failures (`TestTwoFactorCountersClear`) |
| `chat/test_async_delivery.py` | Phase 13 async consumers: room frames arrive before a slow counts call, a busy database thread doesn't delay another room's frames, a removal or session revoke while connecting is refused or closed, order of after-commit frames (`clear_room`, saves, `room_activity` before `notify`), a locked database after the save keeps the socket and the message, a failed second call is logged, inbox presence reaching every contact, and (fix round) follow-up lifecycle: disconnect right after a save still delivers inbox updates, a cancelled disconnect doesn't cancel the follow-up, the grace period, unretrieved `BaseException`s, a failed send still schedules the follow-up, a member removed before the follow-up gets nothing, monotonic `mark_read`, typing not delayed by another socket's database work (and refused after removal), and the inbox send concurrency bound, shared across concurrent calls. Timing uses `threading.Event` gates, not sleeps or ratios |
| `chat/test_fanout.py` | Faster fan-out: per-member counts in one query, the inbox event's `counts`, batched inbox sends and rate limits, and the bounded room summaries, listed below |
| `chat/tests.py` | Chat view access, room list order and previews, history limit, initials, WebSocket auth, membership, message handling, broadcast shape, people search, direct and group creation, history paging, edit and delete, unread counts, presence, typing, the inbox socket, the chat page query budget, group rules and actions, removal over sockets, the group admin migration, room summaries, live room-list frames (added, renamed, removed, left, deleted), the live-room fixes, replies, reactions and mentions listed below |

`core/test_production.py` (deployment and limits):

| Class | Covers |
| --- | --- |
| `TestHealthz` | `/healthz` works without login and gives the version; `503` when the database or Redis is down, with one warning line; the answer is reused for 5 seconds |
| `TestVersionLabel` | The Settings footer shows the release |
| `TestClientIp` | `REMOTE_ADDR` by default; `CF-Connecting-IP` only when `RELAY_TRUST_CLOUDFLARE` is on and the peer is in `RELAY_TRUSTED_PROXIES`; a header from any other peer is ignored; the trusted list is configurable; a malformed header falls back; `X-Forwarded-For` is never used |
| `TestLoginThrottle` | Five failures lock an account for 15 minutes, with the usual message; spelling variants of a name share one counter; 20 failures lock an address; other accounts on the address are unaffected; successful sign-ins don't count; the window expires |
| `TestAdminLoginThrottle` | The admin sign-in is refused after the limit, even with the right password, and shares the site's failure counters |
| `TestSignupThrottle` | The sixth attempt from one address in an hour is refused with `429`; another address is unaffected |
| `TestSocketWriteThrottle` | A flood gets `429` "Slow down" and then the socket closes with `4429`; other frames aren't throttled |
| `TestProductionSettings` | Defaults and environment overrides for HSTS, the HTTPS redirect, cookies and the session age; debug has no hardening; SQLite uses WAL; `DATABASE_URL` switches to Postgres and must be a postgres URL; Postgres connections aren't kept open by default (`DJANGO_CONN_MAX_AGE=0`); the Redis socket timeout is above the blocking pop; the channel layer pool allows 1,000 connections |
| `TestContentSecurityPolicy` | The header is set outside debug and can be replaced with `DJANGO_CSP`; the middleware adds it; templates have no inline scripts or styles |
| `TestSystemChecks` | `relay.E001` for `*` in `ALLOWED_HOSTS`; `relay.W001` for empty `CSRF_TRUSTED_ORIGINS`; `relay.W002` in `check --deploy` when `RELAY_TRUST_CLOUDFLARE` is off; nothing in debug |
| `TestRedisChannelLayerIdle` | An idle `receive` doesn't time out (regression for the 5-second blocking pop). Skipped unless `RELAY_TEST_REDIS_URL` is set |

New in `chat/tests.py` for the live-room fixes:

| Class | Covers |
| --- | --- |
| `TestRoomSummariesForUsers`, `TestRoomSummariesForUsersRich` | Grouped `room_added` summaries equal `room_summary` for every viewer, with history, read state, cleared and deleted messages, system messages and direct chats; same-time messages; query count doesn't grow with history |
| `TestLiveRoomQueries` | Query counts don't grow with members for create group, add members and rename (`CaptureQueriesContext`) |
| `TestRoomChangedFrame` | One partial `room_changed` frame for every member; none for direct chats |
| `TestRoomChangedOnMembership` | `room_changed` on add (existing members only), remove and leave; none when the last member leaves |
| `TestLiveRoomFailures`, `TestLiveRoomLogging` | A failed inbox send is logged and skipped, the view still succeeds, nothing is sent on rollback; one warning per action, tracebacks for build failures |
| `TestRoomSummariesEndpoint` | `GET /chat/rooms/summaries/`: login, order, empty list, POST refused, query count doesn't grow with rooms |
| `TestUpdateVisibility` | Edits and deletes only reach people who can see the message; new messages reach every member; you can't edit your own message after clearing it; a removed member doesn't get the removal group event |
| `TestPingRefreshesContacts` | A `ping` returns a snapshot that includes new room-mates |
| `TestRefusedSocketFrames`, `TestStaleRoomSocket` | A refused room socket ignores frames; a socket whose membership ended without the revoke reaching it gets no message text or room updates; a removal between joining the group and the membership check is caught |
| `TestRoomEventsAfterCommit` | Group room events go out after commit, in order, never on rollback; failures logged; `room_updated` only to current members |
| `TestRoomRefresh` | `room_refresh` inbox frames after edits and deletes (with the `deleted` id on a delete), only to people who can see the message |
| `TestChatPageRace` | Removed between the chat page's two queries: redirect with the notice |
| `TestBusyDatabase` | SQLite waits for locks; a locked database while marking read doesn't close the socket |
| `TestLeaveNotice` | "You left <group>." is queued on the JSON and redirect leave paths, and no other JSON action queues a notice |

New in `chat/tests.py` for replies:

| Class | Covers |
| --- | --- |
| `TestReplyMigration` | `chat/0005_message_reply_to` applies and reverses |
| `TestReplyConstraints`, `TestReplyReviewFixes.test_one_reply_constraint` | System messages can't reply, a message can't reply to itself, one `message_reply_valid` constraint; removing the original from the database makes the reply plain (`SET_NULL`) |
| `TestReplyPresenter` | The `reply_to` shapes: null, visible, deleted original, unavailable (and unavailable by default without the annotation), no quote on a deleted reply |
| `TestReplyHistory` | History and the initial page carry per-viewer quotes; query count doesn't grow with replies (`CaptureQueriesContext`) |
| `TestReplySockets` | A reply is saved and quoted; plain messages have `"reply_to": null`; other-room, system, deleted, hidden, malformed, unknown, non-string and empty-string targets are refused with the fixed error and nothing is saved; a target removed mid-save is refused; new replies and reply edits are split by who can see the original (a member who joined later gets `available: false` and never the excerpt); edits keep the target; inbox `room_activity` has `"reply_to": null` |
| `TestReplyReviewFixes` | `?before=` must be a message you can see; a cross-room `reply_to` never quotes; history loads only the user fields it shows |
| `TestReplyReviewSockets` | Error frames carry `for` with the client frame type, and no `for` for an unknown type; `message_updated` for an original keeps its shape |
| `TestReplyDemoData`, `TestReplyDemoDeleted` | Seeded replies are in groups and a direct chat, same room, after their original; Priya sees the Book club quote as unavailable; the Ops reply quotes the deleted message |

New in `chat/tests.py` for reactions (an autouse fixture clears the cache
before and after each test, since rate-limit windows are keyed by user id):

| Class | Covers |
| --- | --- |
| `TestReactionModel` | `unique_reaction` (one of each emoji per person) and `reaction_emoji_valid`; reactions go with the message and stay when the reactor leaves; the emoji table |
| `TestReactionPayload` | The `reactions` list: emoji in the fixed order, people by reaction time; none on deleted, system and new messages; the grouped query matches building from model objects; a no-op writes nothing; history and the initial page carry reactions; history takes one extra query however many reactions (`CaptureQueriesContext`) |
| `TestReactionSockets` | On and off reach everyone and are idempotent (a no-op answers only the sender); other-room, hidden, deleted, system, unknown and malformed ids, unknown emoji (including the emoji character instead of its key), a non-boolean `on` and missing keys all get the one fixed error and save nothing; `429` after 10 frames in 5 seconds, shared by a user's sockets and reconnects but not by other users; a locked database gets `503` and keeps the socket; `reactions_updated` skips people who cleared the message, joined later or were removed; edits carry reactions and deletes clear them; new messages and inbox `room_activity` carry `"reactions": []` and reacting sends nothing to the inbox |
| `TestReactRateLimitWindow` | The 5-second window slides and is kept per user |

New in `chat/tests.py` for mentions:

| Class | Covers |
| --- | --- |
| `TestFindMentions` | The parser table: start and middle of text, case, punctuation after the name (`@lee,`, `@lee.`, `@lee...`), email-like and after a letter, digit or underscore, longer words and handles (`@mayabee`, `@lee.chenx`), the longer username winning (`@lee.chen`), usernames with `+` and `-`, `@@maya`, unknown names, each person once in order; only candidates match |
| `TestFindMentionsFolding` | Case folding that changes length (`İlker`, `straße`); crafted 4,000-character texts stay under 20 ms; only the first 200 `@` signs are scanned |
| `TestMentionsOnSave` | Saving stores mentions and sends them in order; yourself, unknown names, non-members and emails stay plain; a removed member isn't mentioned; superuser-style usernames; direct chats store mentions |
| `TestMentionsOnEditDelete` | Edits add and remove mentions; edit mentions don't reveal who cleared their history; an unchanged edit keeps them; deleting removes them; removing the row cascades |
| `TestMentionsInHistory` | History and the initial page carry `mentions`; none on deleted messages; history takes three queries per page however many mentions (`CaptureQueriesContext`); the page's `room-member-list` is sorted by name |
| `TestMentionCounts` | Mentions and replies to you count, a reply that mentions you counts once; your own and hidden messages don't; direct chats are always 0; reading clears the count; the summaries endpoint and `room_summaries_for_users` agree; no extra query, and query counts stay flat for `rooms_for` and `room_summaries_for_users` |
| `TestMentionCountsRound2` | Unread and mention counts stop at 100 everywhere; the grouped counts match `room_counts` room by room in a mixed scenario; a reply counts only while you can see your original |
| `TestMentionInboxFrames` | `room_activity` `for_you` and `mentions` per recipient (`"mention"`, `"reply"`, `null` for the sender); direct chats are never for you; `inbox_message` takes three queries and never reads the room when the event has no `counts` (see `TestInboxEventCarriesCounts`) |
| `TestMentionSocketsRound2` | A reply to an original you cleared isn't for you; **Clear history** keeps mention rows (the author's view doesn't change) but they stop counting for you; an edit racing a delete changes nothing |
| `TestMentionMigration` | `chat/0007_mention` applies and reverses |

`chat/test_palette.py` (command palette, search, `/me` and clearing):

| Class | Covers |
| --- | --- |
| `TestSearch` | `GET /chat/search/`: login and GET only; under 2 characters gives no results; the result shape; group titles and `is_group`; `/me` messages found; case-insensitive; only rooms you're in; cleared, deleted, system and pre-join messages hidden; `%` and `_` are literal; 20 results, newest first, ties by id; queries over 100 characters are cut; excerpts are short and around the match, with whitespace collapsed; 20 requests per 10 seconds, and short queries don't use the limit; query count stays flat |
| `TestActionMessages` | `save_message` with `kind: "action"` is saved and broadcast; `text`, a missing kind, and invalid kinds (refused); an action can't be a reply, but a text message can reply to one; edit, delete, react, mentions, unread and mention counts work; history carries `kind`; the notification body is "* Name text" and text bodies are unchanged |
| `TestActionConstraint` | The database refuses an action message as a reply |
| `TestClearAndDeleteMine` | **Also delete my messages**: only your own messages, including ones you cleared; reactions and mentions on them are removed; each person's sockets get only the ids they could see; a plain clear keeps everyone's messages; `delete_mine` must be a boolean; only current members are told; the clear reaches all your tabs; room lists refresh (a clear that deletes nothing refreshes only the clearer's lists, so badges clear in every tab); a cleared chat's summary has no unread; ids are sent in chunks of 500; the query count is flat; nothing to delete sends no `messages_deleted` |
| `TestJumpParam` | `?message=` is passed on only when it is a valid UUID; a room without a message parameter, and a room you can't open (still redirected), behave as before |

`chat/test_mute.py` (mute per chat):

| Class | Covers |
| --- | --- |
| `TestMuteMigration` | `chat/0008_membership_muted_at` and `account/0003_notification_preferences` apply and reverse |
| `TestDefaults` | Memberships start unmuted; `Preference.for_user` gives every notification setting on for users without a row; leaving resets mute |
| `TestMutedInSummaries` | `muted` is only the viewer's own; `unread` stays the real count; no extra query in `rooms_for`; `room_summaries_for_users` matches and stays flat; the summary endpoints carry `muted` |
| `TestMuteEndpoint` | `chat:mute`: login and POST only, 404 for non-members, JSON mute and unmute, muting again keeps `muted_at`, a bad value, the no-JS redirect, only a safe `next`, and the frame goes to the actor only |
| `TestDetailsMuteForm` | The Details "This chat" toggle; Details builds only this room's summary |
| `TestNotificationSettings` | The URLs; the page lists the settings and muted chats newest first, the empty state, not other people's mutes; the no-JS save (unchecked is off), the JSON save, `field` saving one setting (on and off), an unknown `field`; Appearance kept, no lost update between sections, saves use `update_fields`, the first save creates the row; login required |
| `TestUnmuteSelected` | `account:unmute` unmutes only your own selected chats and ignores other ids, the 500 cap, the no-JS redirect and the "nothing selected" notice; one `rooms_muted` frame to your own inbox for every changed room, none when nothing changed |
| `TestRoomsMutedFrame` | The inbox socket forwards `rooms_muted` to the actor and nobody else |

`chat/test_notifications.py` (browser notifications; the cache is cleared
around each test, since the rate limits live there):

| Class | Covers |
| --- | --- |
| `TestDirect` | The other member is notified with the text; never the author; a muted direct chat never notifies; Direct messages off; the Mentions setting doesn't matter; Show message text off |
| `TestGroup` | A plain message notifies nobody; mentions and replies with their titles; a mention wins over a reply; Mentions off still notifies a reply; each setting off; muted groups still notify mentions and replies; own replies and self-mentions don't notify; removed members get nothing; generic bodies; the settings query runs only when there are candidates |
| `TestReplyVisibility` | A reply notifies the original's author only while they can see it: not after clearing history, joining later or being removed |
| `TestExcerpt` | Short text kept; cut at 100 code points with "…"; a long message's body |
| `TestReactions` | The author is notified (and the group title); not for your own reaction, an author who left or can't see the message, a muted chat or the setting off; Show message text off |
| `TestReactionHook`, `TestReactionQueries` | Adding a reaction notifies, removing doesn't; `set_reaction` passes the room and audience, and the query count with them |
| `TestReactionToggleLoop` | Toggling one emoji notifies once in 5 minutes, and another person's direct message still gets through |
| `TestRateLimit` | The 11th in a minute is dropped; one sender can't use up the budget; a per-sender refusal doesn't count overall; the window is a minute; a failed send is logged and skipped |
| `TestSocketPath` | End to end over the sockets: a message notifies and an edit adding a mention doesn't |
| `TestSaveMessageQueryBudget` | `handle_save_message` takes no extra query per recipient, flat with members |

`chat/tests.py: TestReactionSockets` now expects the `notify` frames
(`direct`, then `reaction`) on the inbox socket.

`chat/test_fanout.py` (faster fan-out):

| Class | Covers |
| --- | --- |
| `TestRoomCountsForUsers` | `room_counts_for_users` matches `room_counts` for each person; counts stop at the cap; direct chats have no mentions; one query however many people or messages |
| `TestRoomSummariesForUsers` | `room_summaries_for_users` matches `room_summary` for each viewer, with cleared history |
| `TestInboxEventCarriesCounts` | The inbox handler runs no queries when the event has `counts` |
| `TestSendToInboxes` | One event-loop hop, order kept, a failed send is logged and skipped |
| `TestHitMany` | Same answers as `hit` one key at a time; one `get_many` and one `set_many` |
| `TestNotificationRateLimitsBatched` | 49 recipients cost four cache calls |
| `TestModesKeepOrder` | A recipient listed twice counts in order |

`chat/test_receipts.py` (read receipts and hidden online status) and
`account/test_privacy.py` (Settings → Privacy page and predicates):

| Class | Covers |
| --- | --- |
| `TestReceiptFor`, `TestSeenFrames` | Who counts as a reader, `everyone`, reciprocity, deleted and system messages, late joiners and cleared history |
| `TestLateJoinerHiding` | A late joiner who hides receipts doesn't change `everyone`; a hidden reader costs one query |
| `TestReceiptEndpoint` | `chat:room_receipt`: member, non-member (404), login, GET only, hidden viewer gets null, re-targets after deleting the newest message |
| `TestChatPageReceipt`, `TestQueryCounts`, `TestSeenOverSockets` | Page context, flat query counts at `MAX_GROUP_MEMBERS`, `seen` frames to the author only |
| `TestHiddenOnline`, `TestHiddenOnlineSockets` | Presence hiding rules and the `inbox.snapshot` on a visibility change |

`TestReplyMigration` now migrates back to the latest schema when it's done,
so later tests see every table.

The `?room=` redirect tests (non-member, malformed id, unknown, removed,
deleted, other endpoints keep their 404s) sit with the chat view tests.

`chat/test_whispers.py` (whispers: every test about a leak proves that a
non-recipient in the same group gets no frame, count, notification or row):

| Class | Covers |
| --- | --- |
| `TestSending` | Recipients reach the sender and the recipients only; the saved audience and the `whisper_to` snapshot; names deduplicated and your own ignored; an action whisper; `null` and `[]` are normal messages; direct chats, unknown, non-member, former-member and everyone-else names refused with the fixed errors (only to the sender); a removed member can't whisper; system messages can't be whispers; deleting a recipient's account shrinks the label |
| `TestReplies` | A reply to a whisper is a whisper to the same people, whatever `whisper_to` says (a different list is refused); a non-recipient can't reply; a whisper can reply to a normal message; a reply when the others have left is refused; a non-recipient never gets the quote, which reads unavailable |
| `TestRoomFrames` | Edits, deletes and reactions reach the audience only; a non-recipient can't edit or delete; edit mentions use the audience only |
| `TestInbox` | `room_activity`, unread and mention counts, notifications, reply and reaction notifications, and `room_refresh` only for the audience |
| `TestReading` | History and search hide whispers from non-recipients; the label survives a clear and someone leaving; room previews and summaries follow the audience; receipts count only the audience; a non-recipient's read sends no `seen` frame; clearing keeps the recipient snapshot; **Also delete my messages** names only the audience |
| `TestClearing` | Clearing history and "delete for everyone" still work on whispers |
| `TestQueries` | History and search, and room summaries, take the same number of queries for a full room as for an empty one |
| `TestWhisperCommandGuard` | Text that starts with `/whisper` and has no names is refused (including `/whisper@name` and after zero-width characters); other text is a normal message; `/whisper` text with names is a whisper |
| `TestRejoinAndForeignAudience` | A re-added recipient regains the whisper and its replies; a normal reply with a foreign `whisper_to` creates nothing |

WebSocket tests use `channels.testing.WebsocketCommunicator` against the full
ASGI application, so routing and origin validation are exercised too. Mark
them `@pytest.mark.django_db(transaction=True)` because the consumer reads the
database from another thread.

## Lint

```sh
black .
isort .
```

## Browser smoke test

`e2e/smoke.py` signs in as one demo user, sends a message and checks that a
second demo user receives it live. It needs Playwright and a running server
with demo data, and pytest doesn't collect it:

```sh
pip install -r requirements-dev.txt -r e2e/requirements.txt
playwright install chromium
DJANGO_DEBUG=true REDIS_URL=redis://localhost:6379/0 python manage.py seed_demo
DJANGO_DEBUG=true REDIS_URL=redis://localhost:6379/0 python manage.py runserver 127.0.0.1:8000 --noreload
BASE_URL=http://127.0.0.1:8000 python e2e/smoke.py
```

On failure the script saves `e2e-failure-*.png` in the working directory
(git-ignored). The `e2e_smoke` job runs the same steps against Redis.

## Continuous integration

`.github/workflows/python_code_checks.yml` runs on pushes to `master` and
`dev`, on pull requests, and when `release.yml` calls it before an image is
built:

- **check_format_and_imports** (required on `master`): `black --check` and
  `isort --check`. The linters are black 26.x and isort 5.13 to 8.x.
- **test**: on Python 3.12 and 3.13, with a Redis service (sets
  `RELAY_TEST_REDIS_URL`). It checks for missing migrations, runs
  `manage.py check --settings=realtime_chat.settings_test`, then `pytest`.
- **test_postgres**: the same migrations check and suite on PostgreSQL 17,
  with `DATABASE_URL` set. Runs on Python 3.12.
- **pip_audit**: `pip-audit` on `requirements.txt`. The job reports only when a
  release tag is being built, so a new advisory can't block a release.
- **docker_smoke**: builds the production `Dockerfile` and runs it read-only,
  with all capabilities dropped and as a non-root user. It checks `/healthz`
  (version `ci`), a static file, the login page, the image's own health check,
  that the process isn't root, and that the root filesystem is read-only.
- **e2e_smoke**: the [browser smoke test](#browser-smoke-test) against
  `runserver` with Redis and demo data. On failure it uploads the screenshot
  and `server.log`.

`.github/workflows/audit.yml` runs `pip-audit` on both requirement files every
Monday, so new advisories show up without a push. A failing run is the
notification.

`.github/workflows/release.yml` runs on `vX.Y.Z` tags: it runs the checks,
builds and pushes the image to GitHub Container Registry, and creates the
GitHub Release from the CHANGELOG section. See [deploy.md](./deploy.md#5-release-a-version).
